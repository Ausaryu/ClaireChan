""" The messages the sessions send one another, as a conversation's history holds them: the tools that send one,
and the prompts that give one to its receiver. """
# Imports
import re

import msgspec

from clairechan.claude_code import peers
from clairechan.i18n import tr

# Constants
SENDERS: tuple[str, ...] = (peers.SEND, "mcp__clairechan__tell_assistant", "clairechan.tell_assistant")
""" The tools that send one, `tell_assistant` being named by Claude Code, then by Codex. Its text is their `message`. """
SISTER: re.Pattern[str] = re.compile(
	r"(?:The (?:sister )?session|La session(?: sœur)?) (.+?) "
	r"(?:writes to you, it is not the user:|t'écrit, ce n'est pas l'utilisateur :) (.*)",
	re.DOTALL,
)
""" The prompt `session_prompt` writes, which older histories hold with the word sister. """
STARTER: re.Pattern[str] = re.compile(
	r"\bid (\S+)(?:: give this id to `tell_assistant` to write to it\.| : donne cet id à `tell_assistant` pour lui écrire\.)\s*\Z",
)
""" The end of a brief, as `started_by` writes it. """


# Classes
class Wake(msgspec.Struct, frozen=True, tag_field="kind", tag="wake"):
	""" A session writes `to` another one, by its name or its address: the PC opens the conversation it stands for if it is closed. """
	to: str


# Functions
def session_prompt(name: str, message: str) -> str:
	""" What `tell_assistant` has its receiver read, which tells it that the user does not speak. """
	return tr(
		f"The session {name} writes to you, it is not the user: {message}",
		f"La session {name} t'écrit, ce n'est pas l'utilisateur : {message}",
	)


def started_by(name: str, conversation: str) -> str:
	""" What ends the brief of a sister session, for it to know who it may write to. """
	return tr(
		f'\n\nThe conversation that started you is "{name}", id {conversation}: give this id to `tell_assistant` to write to it.',
		f"\n\nLa conversation qui t'a lancée est « {name} », id {conversation} : donne cet id à `tell_assistant` pour lui écrire.",
	)


def starter_of(brief: str) -> str:
	""" The id of the conversation that started a sister session, read at the end of its brief, empty when none did.

	>>> starter_of("Fix the bug." + started_by("Id 5: give", "c-1")), starter_of(started_by("A", "c-1") + " Go on."), starter_of("")
	('c-1', '', '')
	"""
	return found[1] if (found := STARTER.search(brief)) else ""


def received(prompt: str) -> list[peers.Received]:
	""" The messages of other sessions a prompt holds, none for one of the user.

	>>> received(session_prompt("Tests", "Fini.")) == received("La session sœur Tests t'écrit, ce n'est pas l'utilisateur : Fini.")
	True
	>>> received("Lance les tests.")
	[]
	"""
	if found := SISTER.fullmatch(prompt):
		return [peers.Received(found[1], "", found[2])]
	return peers.received(prompt)

