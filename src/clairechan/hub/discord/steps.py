""" Tells which conversation called a tool of Discord: the call names none, and the step its machine tells names no outcome. """
# Imports
import time
from dataclasses import dataclass

import msgspec

from clairechan.hub_protocol.events import shortened

# Constants
CALL_S: float = 20.0
""" How long a call that ended waits for its step, which Codex tells last. """
STEP_S: float = 3600.0
""" How long a step waits for the end of its call, which the user may have to allow first. """


# Classes
@dataclass(frozen=True)
class Half:
	key: str
	at: float
	room: int = 0
	""" The channel a call gives to its conversation, 0 for none, as when it failed. """
	conversation: str = ""
	""" Whose step it is, empty for a call. """
	use: str | msgspec.UnsetType = msgspec.UNSET


class Steps:
	""" The calls and the steps whose other half did not come yet. """
	def __init__(self) -> None:
		self.halves: list[Half] = []

	def paired(self, half: Half) -> tuple[int, str]:
		""" The channel and the conversation to tie once both halves came, in whichever order, 0 or an empty text before that. """
		self.halves = [each for each in self.halves if half.at - each.at < (STEP_S if each.conversation else CALL_S)]
		for each in self.halves:
			if each.key == half.key and bool(each.conversation) != bool(half.conversation):
				self.halves.remove(each)
				return each.room or half.room, each.conversation or half.conversation
		self.halves.append(half)
		return 0, ""

	def called(self, machine: str, tool: str, asked: dict[str, object], room: int) -> tuple[int, str]:
		return self.paired(Half(key_of(machine, tool, asked), time.time(), room=room))

	def told(
		self, machine: str, tool: str, asked: dict[str, object], conversation: str, use: str | msgspec.UnsetType,
	) -> tuple[int, str]:
		return self.paired(Half(key_of(machine, tool, asked), time.time(), conversation=conversation, use=use))

	def failed(self, conversation: str, use: str) -> None:
		""" Drops the step of a call that never came, as when the user refused it. """
		self.halves = [each for each in self.halves if (each.conversation, each.use) != (conversation, use)]


# Functions
def key_of(machine: str, tool: str, asked: dict[str, object]) -> str:
	""" What a call and its step share, the step having its long values cut.

	>>> long = {"user": "2", "text": "x" * 400}
	>>> key_of("pc", "discord_send", long) == key_of("pc", "discord_send", shortened(long))
	True
	"""
	cut = shortened({name: asked.get(name, "") for name in ("room", "user", "text")})
	return msgspec.json.encode([machine, tool, cut]).decode()

