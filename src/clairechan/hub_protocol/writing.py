""" The texts being written: which ones the hub asks for, and how a machine tells one as it grows.

Neither end keeps them on disk: the `said` or the `reply` that follows tells each one whole.
"""
# Imports
from collections.abc import Collection

import msgspec


# Classes
class Followed(msgspec.Struct, frozen=True, tag_field="kind", tag="followed"):
	""" The conversations the clients show now, the only ones whose texts a machine tells as they are written.
	Told at each change, and to a machine that connects. """
	conversations: list[str]


class Writing(msgspec.Struct, frozen=True, tag_field="kind", tag="writing", omit_defaults=True):
	""" The text a conversation's agent is writing: what follows its `start` first characters, as far as it went. """
	text: str
	start: int = 0


class Writer:
	""" The texts the conversations of a machine are writing, and how much of each the hub has. A single thread owns it.

	>>> writer = Writer()
	>>> writer.write("c1", "One"), writer.follow(["c1"]), writer.write("c1", "One. Two")
	(None, [('c1', Writing(text='One', start=0))], Writing(text='. Two', start=3))
	>>> writer.write("c1", "One. Two"), writer.write("c1", "Another text")
	(None, Writing(text='Another text', start=0))
	>>> writer.end("c1"), writer.end("c1")
	('Another text', '')
	"""

	def __init__(self) -> None:
		self.followed: frozenset[str] = frozenset()
		self.texts: dict[str, str] = {}
		self.told: dict[str, int] = {}
		""" How many characters of each text the hub has. """

	def follow(self, conversations: Collection[str]) -> list[tuple[str, Writing]]:
		""" The hub follows these from now on: what each writes, whole, as a hub that starts again kept nothing of it. """
		self.followed = frozenset(conversations)
		self.told.clear()
		return [(each, piece) for each in conversations if (piece := self.due(each))]

	def write(self, conversation: str, text: str) -> Writing | None:
		""" What the hub lacks of the text a conversation writes, given as far as it went, None for nothing. """
		if not text.startswith(self.texts.get(conversation, "")):
			self.told.pop(conversation, None)
		self.texts[conversation] = text
		return self.due(conversation)

	def due(self, conversation: str) -> Writing | None:
		text, start = self.texts.get(conversation, ""), self.told.get(conversation, 0)
		if conversation not in self.followed or len(text) <= start:
			return None
		self.told[conversation] = len(text)
		return Writing(text=text[start:], start=start)

	def end(self, conversation: str) -> str:
		""" The text is whole or its turn ended: gives what was being written, which is not told any more. """
		self.told.pop(conversation, None)
		return self.texts.pop(conversation, "")

