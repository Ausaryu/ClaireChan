""" The ends of the sister sessions that each conversation learns with its next prompt, without a turn of their own. """
# Imports
from pathlib import Path
from threading import Lock

import msgspec
import stouputils as stp

from clairechan.paths import APP_DATA

# Constants
NOTES: Path = APP_DATA / "conversation_notes.json"
""" The lines each conversation has not learned yet, by its id. """


# Classes
class SisterNotes:
	""" What `NOTES` holds, behind a lock: the Qt thread adds the lines and the threads of the hooks take them. """

	def __init__(self) -> None:
		self.lock = Lock()

	def add(self, conversation: str, line: str) -> None:
		with self.lock:
			notes = self.read()
			self.write(notes | {conversation: [*notes.get(conversation, []), line]})

	def take(self, conversation: str) -> str:
		""" What a conversation has not learned yet, which it is given only once, empty for nothing. """
		with self.lock:
			notes = self.read()
			if lines := notes.pop(conversation, []):
				self.write(notes)
			return "\n".join(lines)

	@staticmethod
	def read() -> dict[str, list[str]]:
		return msgspec.json.decode(NOTES.read_bytes(), type=dict[str, list[str]]) if NOTES.exists() else {}

	@staticmethod
	def write(notes: dict[str, list[str]]) -> None:
		with stp.super_open(NOTES, "wb") as file:
			file.write(msgspec.json.encode(notes))

