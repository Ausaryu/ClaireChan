""" The accounts the runners' new conversations may go to, and the one the user picked for them, which the hub keeps. """
# Imports
import time
from pathlib import Path
from typing import TYPE_CHECKING

import msgspec

from clairechan.claude_code import is_claude
from clairechan.conversations.logins import name_of
from clairechan.conversations.rotation import Rotation
from clairechan.hub import from_client, to_client
from clairechan.hub.accounts_listed import Elsewhere
from clairechan.hub.store import Conversation
from clairechan.hub_protocol import to_hub, to_runner

if TYPE_CHECKING:
	from clairechan.hub.server import Hub


# Functions
def preferred_file(hub: Hub) -> Path:
	return hub.store.path.with_name("preferred_account.txt")


def read_preferred(hub: Hub) -> str:
	path = preferred_file(hub)
	return path.read_text(encoding="utf-8").strip() if path.exists() else ""


def rotation_file(hub: Hub) -> Path:
	return hub.store.path.with_name("rotation.json")


def read_rotation(hub: Hub) -> Rotation:
	path = rotation_file(hub)
	return msgspec.json.decode(path.read_bytes(), type=Rotation) if path.exists() else Rotation()


def logins_file(hub: Hub) -> Path:
	return hub.store.path.with_name("logins.json")


def read_logins(hub: Hub) -> dict[str, list[Elsewhere]]:
	""" The accounts each machine was signed in to as it last told them, the ones only its terminals have last. """
	path = logins_file(hub)
	return msgspec.json.decode(path.read_bytes(), type=dict[str, list[Elsewhere]]) if path.exists() else {}


def keep_logins(hub: Hub, runner: str, message: to_hub.Accounts) -> None:
	signed_in = [
		Elsewhere("codex" if name in message.models else "claude", name, email) for name, email in message.logins.items()
	]
	known = {login.email for login in signed_in if login.engine == "claude"}
	signed_in += [
		Elsewhere("claude", name_of(email), email)
		for email in message.terminals if email not in known
	]
	if (before := read_logins(hub)).get(runner) != signed_in:
		logins_file(hub).write_bytes(msgspec.json.encode(before | {runner: signed_in}))


def missing(hub: Hub) -> dict[str, list[Elsewhere]]:
	""" The accounts each connected machine is not signed in to, though another one or its own terminals are. """
	known, absent = read_logins(hub), dict[str, list[Elsewhere]]()
	for runner, data in hub.accounts.items():
		here = {("codex" if name in data.models else "claude", email) for name, email in data.logins.items()}
		others = [login for name, logins in known.items() if name != runner for login in logins]
		for login in [*others, *known.get(runner, [])]:
			if (login.engine, login.email) not in here:
				here.add((login.engine, login.email))
				absent.setdefault(runner, []).append(login)
	return absent


async def name_machine(hub: Hub, machine: str, name: str) -> None:
	""" Names a machine. One that is away and loses its name is forgotten, with its accounts. """
	if not name.strip() and machine not in hub.runners and machine in (known := read_logins(hub)):
		logins_file(hub).write_bytes(msgspec.json.encode({runner: logins for runner, logins in known.items() if runner != machine}))
		await hub.broadcast(listed(hub))
	await hub.name_machine(machine, name)


def told(hub: Hub) -> Rotation | None:
	return None if hub.rotation == Rotation() else hub.rotation


def listed(hub: Hub) -> to_client.Accounts:
	""" The accounts of the connected runners, each once, with the one the user picked. """
	catalogs = {runner: data for runner, data in hub.accounts.items() if data.models}
	return to_client.Accounts(
		names=sorted({name for data in hub.accounts.values() for name in data.names}), preferred=hub.preferred,
		by_runner={runner: data.names for runner, data in hub.accounts.items()},
		models={runner: data.models for runner, data in catalogs.items()},
		versions={runner: data.versions for runner, data in hub.accounts.items() if data.versions},
		labels={name: data.labels[name] for data in hub.accounts.values() for name in data.names if name in data.labels},
		in_use={runner: data.in_use for runner, data in hub.accounts.items() if data.in_use}, rotation=told(hub),
		codex_in_use={runner: data.codex_in_use for runner, data in hub.accounts.items() if data.codex_in_use},
		logins={runner: data.logins for runner, data in hub.accounts.items() if data.logins},
		terminals={runner: data.terminals for runner, data in hub.accounts.items() if data.terminals}, missing=missing(hub),
	)


def switch(hub: Hub, conversation: Conversation, message: from_client.Model) -> tuple[str, str]:
	""" Puts a conversation on the account picked, holds it on the one it has or lets go of it, for its caller to save.
	Returns the account picked, empty when its machine does not have it, and the model, empty when the account does not run it. """
	if message.release:
		conversation.account_picked = False
	offered, account = hub.accounts.get(conversation.runner), message.account
	if not offered or account not in offered.names:
		return "", message.model

	codex = account in offered.models
	if codex != (conversation.account in offered.models):
		hub.switched ^= {conversation.id}
	conversation.account, conversation.account_picked = account, True
	return account, "" if codex == is_claude(message.model) else message.model


def is_codex(hub: Hub, conversation: Conversation) -> bool:
	""" Whether the conversation is on a ChatGPT account of its machine. """
	offered = hub.accounts.get(conversation.runner)
	return bool(offered and conversation.account in offered.models)


def on_session(hub: Hub, conversation: Conversation, event: to_hub.Session) -> None:
	""" Keeps the session a conversation runs and its account, for the caller to save.
	An account picked during a turn stands until the turn ends, and a pick ends once a session tells another account. """
	conversation.session = event.session
	if event.account != conversation.account and not (conversation.account and conversation.id in hub.after_turn):
		conversation.account, conversation.account_picked = event.account, False


def changes_provider(hub: Hub, conversation: Conversation, runner: str) -> bool:
	""" Whether the prompt about to be sent goes to another provider than the last one: its account or its model was picked. """
	offered = hub.accounts.get(runner)
	if conversation.id in hub.switched:
		hub.switched.remove(conversation.id)
		return True
	return bool(offered and conversation.model and (conversation.account in offered.models) == is_claude(conversation.model))


async def on_accounts(hub: Hub, runner: str, message: to_hub.Accounts) -> None:
	""" Keeps the accounts a runner told as it connected, and has it start its new conversations on the one picked. """
	hub.accounts[runner] = message
	await hub.glance.alerts.on_accounts(runner, message)
	keep_logins(hub, runner, message)
	if hub.preferred or told(hub):
		await hub.send_runner(runner, to_runner.Prefer(account=hub.preferred, rotation=told(hub)))
	await hub.broadcast(listed(hub))


async def on_message(hub: Hub, message: from_client.Prefer | from_client.Rotate) -> None:
	match message:
		case from_client.Prefer(account=account):
			await prefer(hub, account)
		case from_client.Rotate(rotation=rotation):
			await rotate(hub, rotation)


async def prefer(hub: Hub, account: str) -> None:
	""" Keeps the account the user picked for new conversations, and tells every runner and client. """
	hub.preferred, hub.glance.alerts.picked_at = account, time.monotonic()
	preferred_file(hub).write_text(account, encoding="utf-8")
	for runner in list(hub.runners):
		await hub.send_runner(runner, to_runner.Prefer(account=account, picked=True, rotation=told(hub)))
	await hub.broadcast(listed(hub))


async def rotate(hub: Hub, rotation: Rotation) -> None:
	""" Keeps when and how the runners change accounts by themselves, and tells every runner and client. """
	hub.rotation = rotation
	rotation_file(hub).write_bytes(msgspec.json.encode(rotation))
	for runner in list(hub.runners):
		await hub.send_runner(runner, to_runner.Prefer(account=hub.preferred, rotation=told(hub)))
	await hub.broadcast(listed(hub))

