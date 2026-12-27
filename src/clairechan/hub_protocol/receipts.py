""" The receipts of the prompts typed on the hub, which keeps each one until the machine it goes to says it has it.

A machine that gives receipts says so as it connects, then names the prompts it has before it tells anything else.
The hub sends it those it lacks, and a prompt sent twice, which keeps its id, is taken once.
"""
# Imports
from collections.abc import Collection
from pathlib import Path

import msgspec
import stouputils as stp

from clairechan.paths import APP_DATA

# Constants
HEADER: str = "X-Receipts"
""" The header of the connection of a machine that gives receipts. """
FILE: Path = APP_DATA / "receipts.json"
""" What a runner keeps of the prompts it took. """
KEPT: int = 500
""" How many prompts a machine still knows once their turn ended, far more than the hub may have in doubt. """


# Classes
class Taken(msgspec.Struct, frozen=True, tag_field="kind", tag="taken", omit_defaults=True):
	""" The `prompts` the machine has, which it gives their session whatever becomes of the connection. """
	prompts: list[str] = []
	done: list[str] = []
	""" Those whose turn ended, which need nothing more. """
	cut: list[str] = []
	""" Those an agent left without an answer as it stopped, which the hub sends once more. """


class Untaken(msgspec.Struct, frozen=True, tag_field="kind", tag="untaken"):
	""" The machine could not give a prompt to its session, for the reason in `text`: the hub sends it again later. """
	prompt: str
	text: str


class Saved(msgspec.Struct):
	""" What `FILE` holds. """
	running: dict[str, str] = {}
	""" The conversation of each prompt whose turn runs, by the prompt's id. """
	cut: list[str] = []
	""" The prompts whose agent or runner stopped before their turn ended, until the hub sends them again. """
	ended: list[str] = []


class Journal:
	""" The prompts a runner took, kept in a file so that a restart neither takes one twice nor leaves one without an answer.

	>>> journal = Journal(getfixture("tmp_path") / "receipts.json")
	>>> journal.take("p1", "c1"), journal.take("p2", "c1"), journal.end("c1", {"p2"})
	(None, None, ['p1'])
	>>> journal.receipt(), Journal(journal.file).receipt()
	(Taken(prompts=['p2'], done=['p1'], cut=[]), Taken(prompts=[], done=['p1'], cut=['p2']))
	>>> "p1" in journal, "p3" in journal
	(True, False)
	"""

	def __init__(self, file: Path) -> None:
		self.file = file
		self.saved = msgspec.json.decode(file.read_bytes(), type=Saved) if file.exists() else Saved()
		self.saved.cut, self.saved.running = [*self.saved.cut, *self.saved.running][-KEPT:], {}

	def __contains__(self, prompt: str) -> bool:
		return prompt in self.saved.running or prompt in self.saved.ended

	def receipt(self) -> Taken:
		""" What the hub is told as the connection opens. """
		return Taken(prompts=[*self.saved.running], done=self.saved.ended, cut=self.saved.cut)

	def take(self, prompt: str, conversation: str) -> None:
		self.saved.cut = [each for each in self.saved.cut if each != prompt]
		self.saved.running[prompt] = conversation
		self.save()

	def end(self, conversation: str, unread: Collection[str] = ()) -> list[str]:
		""" The conversation's turn ended, which answered its prompts but for the `unread` ones: gives those it answered. """
		if ended := self.leave(conversation, unread):
			self.saved.ended = [*self.saved.ended, *ended][-KEPT:]
			self.save()
		return ended

	def cut(self, conversation: str) -> list[str]:
		""" The conversation's agent stopped before its turn ended: gives the prompts it left.
		The hub is told them at each connection until they come again. """
		left = self.leave(conversation)
		self.saved.cut = [*self.saved.cut, *left][-KEPT:]
		self.save()
		return left

	def drop(self, prompt: str) -> None:
		""" The prompt did not reach its agent after all. """
		self.saved.running.pop(prompt, None)
		self.save()

	def leave(self, conversation: str, unread: Collection[str] = ()) -> list[str]:
		left = [prompt for prompt, held in self.saved.running.items() if held == conversation and prompt not in unread]
		for prompt in left:
			del self.saved.running[prompt]
		return left

	def save(self) -> None:
		with stp.super_open(self.file, "wb") as file:
			file.write(msgspec.json.encode(self.saved))

