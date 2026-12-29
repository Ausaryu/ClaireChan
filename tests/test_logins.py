""" The accounts each machine is signed in to, and its terminals, which follow the account in use. """
# Imports
import asyncio
import json
from pathlib import Path

import msgspec
import pytest
from fastapi.testclient import TestClient
from hub_clients import receive_until, runner

from clairechan.conversations import logins
from clairechan.conversations.accounts import Account, Pool
from clairechan.conversations.logins import Login, Slot
from clairechan.conversations.rotation import Rotation
from clairechan.engines.codex_process import account_list
from clairechan.hub.store import Store
from clairechan.runner.client import Runner


# Classes
class Swap:
	""" A claude-swap that holds `emails`, the terminals being signed in as the first. """

	def __init__(self, *emails: str) -> None:
		self.emails, self.active, self.switched, self.fails = emails, 1, list[int](), False

	def __call__(self, *arguments: str) -> bytes | None:
		if arguments[0] == "switch":
			if self.fails:
				return None
			self.active = int(arguments[1])
			self.switched.append(self.active)
			return b"{}"
		return json.dumps({"schemaVersion": 1, "accounts": [
			{"number": at, "email": email, "organizationUuid": "org", "active": at == self.active, "usage": {}}
			for at, email in enumerate(self.emails, 1)
		]}).encode()

	def garbled(self, *_arguments: str) -> bytes:
		return b'{"schemaVersion": 9, "accounts": "?"}'


# Functions
def signed_in(folder: Path, email: str) -> Path:
	folder.mkdir(parents=True, exist_ok=True)
	(folder / ".claude.json").write_text(json.dumps({"oauthAccount": {"emailAddress": email, "organizationUuid": "org"}}))
	return folder


def test_the_terminals_follow_each_move_of_the_account_in_use_and_keep_what_the_user_picks_in_between(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	swap = Swap("pro@x.org", "max@x.org")
	monkeypatch.setattr(logins, "swap", swap)

	async def scenario() -> None:
		accounts = [Account(name, signed_in(tmp_path / name, f"{name}@x.org")) for name in ("pro", "max", "third")]
		runner = Runner("server", "", Pool(accounts))
		pool, follow = runner.pool, runner.terminals.follow
		pool.prefer("max", picked=True)
		assert await follow(runner)  # What the terminals can go to is told, off as they are
		assert swap.switched == []
		pool.rotation = Rotation(terminals=True)
		assert await follow(runner)
		assert swap.switched == [2]
		assert account_list(pool).terminals == {"pro@x.org": False, "max@x.org": True}

		swap.active = 1
		assert not await follow(runner)
		assert swap.switched == [2]
		pool.prefer("third", picked=True)  # Not in claude-swap
		await follow(runner)
		swap.fails = True
		pool.prefer("max", picked=True)
		await follow(runner)
		assert swap.switched == [2]
		assert account_list(pool).terminals == {"pro@x.org": True, "max@x.org": False}

	asyncio.run(scenario())


def test_the_machines_own_login_is_no_other_account_when_one_of_the_file_is_signed_in_as_it(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(logins, "CONFIG", signed_in(tmp_path / "me", "pro@x.org") / ".claude")
	accounts = [Account("default"), *(Account(name, signed_in(tmp_path / name, f"{name}@x.org")) for name in ("max", "pro"))]
	pool = Pool(accounts)
	pool.prefer("default", picked=True)
	pool.rotate()
	assert pool.seat.account == "pro"
	assert Pool(accounts[:2]).rotating() == (["default", "max"], {})


def test_a_login_that_nothing_tells_is_empty_and_claude_swaps_answers_are_read_whatever_they_hold(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	assert logins.login_of(Account("away", tmp_path / "away")) == Login()
	(tmp_path / ".claude.json").write_text('{"oauthAccount": null}')
	assert logins.login_of(Account("out", tmp_path)) == Login()
	assert logins.login_of(Account("token", token=tmp_path / "token")) == Login()
	assert logins.slots() == []
	swap = Swap("pro@x.org")
	monkeypatch.setattr(logins, "swap", swap)
	assert logins.slots() == [Slot(1, "pro@x.org", "org", active=True)]
	monkeypatch.setattr(logins, "swap", swap.garbled)
	assert logins.slots() == []


def test_a_machine_is_offered_the_accounts_of_the_others_even_away_until_they_are_forgotten(store: Store, client: TestClient) -> None:
	def told(names: dict[str, str], terminals: dict[str, bool] | None = None) -> dict[str, object]:
		return {"kind": "accounts", "names": list(names), "logins": names, "terminals": terminals or {}}

	phone, laptop, server = store.pair("phone", "client"), store.pair("laptop", "runner"), store.pair("server", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as page:
		with runner(client, laptop) as on_laptop:
			on_laptop.send_json(told({"Max": "max@x.org"}, {"max@x.org": True, "jo.b+c@x.org": False}))
			assert receive_until(page, "accounts")["missing"] == {
				"laptop": [{"engine": "claude", "name": "jo.b-c", "email": "jo.b+c@x.org"}],
			}
		assert "missing" not in receive_until(page, "accounts")
		with runner(client, server) as on_server:
			on_server.send_json(told({"Pro": "jo.b+c@x.org"}))
			wanted = {"engine": "claude", "name": "Max", "email": "max@x.org"}
			assert receive_until(page, "accounts")["missing"] == {"server": [wanted]}
			page.send_json({"kind": "sign_in", "runner": "server", "engine": "claude", "name": "Max", "email": "max@x.org"})
			assert receive_until(on_server, "sign_in")["email"] == "max@x.org"
			page.send_json({"kind": "name_machine", "machine": "laptop", "name": ""})
			assert "missing" not in receive_until(page, "accounts")
			assert list(msgspec.json.decode(store.path.with_name("logins.json").read_bytes())) == ["server"]

