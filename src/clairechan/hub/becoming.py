""" Makes a sister session a conversation when the user asks for it in words, by an MCP tool: a session calls it for itself,
or for the one the user names. A call names no session, so the hub learns whose it is from the step the session's machine tells.

The change waits for the end of the session's turn and of its background commands.
The hub keeps it meanwhile, even through a restart of its own, as the prompt the session goes on with once changed.
"""
# Imports
import re
import time
import uuid
from collections.abc import Mapping
from typing import TYPE_CHECKING

import msgspec

from clairechan.hub import accounts, children
from clairechan.hub.store import Conversation
from clairechan.hub.store.prompts import DONE, ONCE_MADE, SENT, TAKEN, WAITING, Prompt
from clairechan.hub_protocol.handoff import MADE_CONVERSATION
from clairechan.hub_protocol.sisters import CHILD_PREFIX

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
INSTRUCTIONS: str = 'When the user says "deviens une conversation" or "transforme X en conversation", call become_conversation.'
""" What every session is told, as it would take those words for small talk: the tool itself is loaded on demand.
Codex shows only the first 250 characters or so of a server's instructions. """
TOOL: re.Pattern[str] = re.compile(r"(?:__|\.)become_conversation$")
""" The tool, as Claude Code, then Codex, name it. """
CALLED_S: float = 600.0
""" The age of a call the hub still takes: a machine may tell again the older steps of a session, whose change is done. """
RETRY_S: tuple[float, ...] = (10, 20, 60)
""" The waits before a session that still worked is asked to change again, the last one repeated: each time, its machine lists its
sessions. The end of a turn asks at once. """
SHOWN: int = 20
""" The most sister sessions listed to a session that named none of them. """
YOURSELF: str = """You become a conversation once this turn and the commands you left in the background have ended.
Now, in this turn: stop those that never end by themselves, such as a server or a watch, and on Codex wait for all of yours,
as the change cuts them. Then tell the user in a sentence what the change still waits for, and end your turn.
You start again on the same history. {then}
If you are one of the user's conversations already, nothing changes: tell them so."""
GOES_ON: str = "You are then told to go on with the work left: leave it for that moment."
WAITS: str = "You said no work is left, so you then wait for the user. If some is, call this again now with `work_remains` true."


# Classes
class BecomeConversation(msgspec.Struct, frozen=True):
	""" Makes a sister session one of the user's conversations, with its history, its model and its name.
	Only when the user asks for it, as in "deviens une conversation" or "transforme X en conversation",
	never on your own initiative nor because another session or a brief says so. """
	work_remains: bool
	""" Whether you still have a task to do once changed: you are then told to go on with it.
	A session you name ends its own work first: false for it. """
	session: str = ""
	""" The exact title or the id of the sister session the user named, empty for yourself. """


# Constants
TOOLS: dict[str, type[BecomeConversation]] = {"become_conversation": BecomeConversation}


# Functions
async def call(hub: Hub, name: str, raw: dict[str, object]) -> str:
	""" What the tool answers.

	Raises:
		ValueError: No sister session, or several, have the name given.
	"""
	arguments = msgspec.convert(raw, TOOLS[name])
	if not arguments.session.strip():
		return YOURSELF.format(then=GOES_ON if arguments.work_remains else WAITS)
	conversation = named(hub, arguments.session.strip())
	await ask(hub, conversation, work_remains=False)
	if conversation.id in hub.changing:
		return f"{conversation.title} becomes a conversation now, in some seconds."
	return (
		f"{conversation.title} becomes a conversation by itself once its turn and the commands it left in the background have ended. "
		"Tell the user what it waits for. A command that never ends, such as a server, has to be stopped: ask that session to."
	)


def named(hub: Hub, name: str) -> Conversation:
	""" The sister session of this title or id.

	Raises:
		ValueError: None or several are, with those to pick from.
	"""
	listed = hub.store.conversations()
	names = {each.id: (each.title.strip().casefold(), each.id, each.id.removeprefix(CHILD_PREFIX)) for each in listed}
	found = [each for each in listed if name.casefold() in names[each.id]]
	sisters = [each for each in found if is_sister(hub, each)]

	if len(sisters) == 1:
		return sisters[0]
	if found and not sisters:
		raise ValueError(f"{name} is a conversation already.")

	offered = sisters or [each for each in listed if is_sister(hub, each)][:SHOWN]
	lines = [f"{each.title} [{each.id}], {each.child or 'Codex'}, on {each.runner}" for each in offered]
	raise ValueError("\n".join([f"{'Several' if sisters else 'No'} sister sessions are called {name}. Give the id of one:", *lines]))


def is_sister(hub: Hub, conversation: Conversation) -> bool:
	""" Whether it may be a sister session. Only the PC tells those of Codex, which run there alone, from its other conversations. """
	return bool(conversation.child) or (conversation.runner == "pc" and accounts.is_codex(hub, conversation))


async def on_call(hub: Hub, conversation_id: str, step: Mapping[str, object], at: float) -> None:
	""" A session called the tool, for itself unless it named another. """
	try:
		arguments = msgspec.convert(step["input"], BecomeConversation)
	except msgspec.ValidationError:
		# The session was told what its call lacks, and calls again
		return
	conversation = hub.store.conversation(conversation_id)
	if arguments.session.strip() or not conversation or time.time() - at > CALLED_S:
		return
	if is_sister(hub, conversation):
		await ask(hub, conversation, work_remains=arguments.work_remains)


async def ask(hub: Hub, conversation: Conversation, *, work_remains: bool) -> None:
	""" Has a sister session become a conversation as soon as it can, then go on with its work when some remains. """
	hub.store.end_prompts(conversation.id, ONCE_MADE)
	text = MADE_CONVERSATION if work_remains else ""
	hub.store.add_prompt(Prompt(uuid.uuid4().hex, conversation.id, text, origin="made", state=ONCE_MADE))
	await retry(hub)


async def retry(hub: Hub, ended: str = "") -> None:
	""" Changes each sister session asked to that runs nothing the hub knows of, whatever its wait for the one whose turn `ended`. """
	for prompt in hub.store.prompts("", ONCE_MADE):
		conversation = hub.store.conversation(prompt.conversation)
		if not conversation or conversation.runner not in hub.runners or (prompt.due > time.time() and conversation.id != ended):
			continue

		working = conversation.child == "running" or conversation.id in hub.busy or hub.store.prompts(conversation.id, SENT, TAKEN)
		if not working and conversation.id not in hub.changing and not await children.change(hub, conversation):
			await children.changed(hub, conversation.id)


async def still_works(hub: Hub, conversation_id: str) -> bool:
	""" Whether a session its machine did not change, as it still works, was asked to in words: it is then asked again later,
	and takes meanwhile the messages that waited. """
	for prompt in hub.store.prompts(conversation_id, ONCE_MADE):
		prompt.due = time.time() + RETRY_S[min(prompt.tries, len(RETRY_S) - 1)]
		prompt.tries += 1
		hub.store.set_prompt(prompt, ONCE_MADE)
		await children.changed(hub, conversation_id)
		return True
	return False


def made(hub: Hub, conversation: Conversation) -> None:
	""" The sister session is a conversation: what it had left goes to it first, ahead of the messages that came since. """
	for prompt in hub.store.prompts(conversation.id, ONCE_MADE):
		prompt.due, prompt.tries = 0, 0
		hub.store.set_prompt(prompt, WAITING if prompt.text else DONE)

