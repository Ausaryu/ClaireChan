""" The prompts an agent did not take up yet: one sent during a turn waits for its next step, or for the turn that follows. """
# Imports
import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from clairechan.claude_code import stream


# Classes
@dataclass(frozen=True)
class Given:
	""" A prompt an agent was sent, with what its host calls it: its id on the hub for a runner, its text for the PC app. """
	text: str
	images: Sequence[stream.Image] = ()
	prompt: str = ""


class Unread:
	"""
	>>> unread = Unread()
	>>> first, second = unread.add(Given("Bonjour")), unread.add(Given("Et ça ?"))
	>>> unread.read(first)
	>>> [given.text for given in unread.left().values()]
	['Et ça ?']
	"""

	def __init__(self) -> None:
		self.waiting: dict[str, Given] = {}
		""" Each prompt by the name the agent knows it under. """
		self.followed = False
		""" Whether the agent tells which prompts it takes up, which its older versions do not. """

	def add(self, given: Given) -> str:
		""" Keeps a prompt about to be sent, and gives its name, a new one each time: an agent skips one it had already. """
		name = str(uuid.uuid4())
		self.waiting[name] = given
		return name

	def read(self, name: str) -> None:
		self.followed = True
		self.waiting.pop(name, None)

	def prompts(self) -> list[str]:
		""" The ids of what still waits as a turn ends. """
		return [given.prompt for given in self.left().values()]

	def left(self) -> dict[str, Given]:
		""" What still waits as a turn ends, which an agent that does not tell is taken to have read. """
		if not self.followed:
			self.waiting.clear()
		return self.waiting

