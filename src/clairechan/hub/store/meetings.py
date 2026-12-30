""" The meetings: what was said in each, who said it, and the report of it. """
# Imports
from typing import Literal

import msgspec

from clairechan.hub.store.database import Database

# Constants
type Source = Literal["phone", "pc"]
""" What recorded it: a client of the hub, or the PC, whose files the hub copies. """
type Stage = Literal["recording", "voices", "report", "done"]
""" Where it is: being recorded, its voices told apart, its report written, or over. """


# Classes
class Line(msgspec.Struct, frozen=True):
	""" A sentence, its times in seconds since the meeting started. """
	at: float
	until: float
	who: str
	""" `Person 1` and so on once the voices are told apart, what the PC calls it for a line of its own, empty when not known. """
	text: str


class Meeting(msgspec.Struct):
	id: str
	started: float
	source: Source
	title: str = ""
	""" The one the user or the report gave, empty until then. """
	stage: Stage = "recording"
	length: float = 0
	""" Its seconds of sound, or those up to its last line for one of the PC. """
	lines: list[Line] = []
	names: dict[str, str] = {}
	""" The names the user gave the voices, by what the lines call them. """
	report: str = ""
	""" In Markdown. """
	failed: str = ""
	""" Why its voices or its report are missing. """
	heard: int = 0
	""" The samples of its sound that are written in `lines`, from which a hub that starts again goes on. """
	files: dict[str, float] = {}
	""" The files of the PC that tell it, the last changed being the one shown, each with when it changed. """
	revision: int = 0
	""" That of the last change the hub kept. """
	deleted: bool = False
	""" Whether the user deleted one of the PC, kept without its lines so that its files do not bring it back. """


class MeetingEntry(msgspec.Struct, frozen=True):
	""" A meeting as the list of meetings shows it. """
	id: str
	title: str
	started: float
	source: Source
	stage: Stage
	length: float
	lines: int
	report: bool
	revision: int
	""" Grows with each change, which the page that shows the meeting then asks for. """

	@classmethod
	def of(cls, meeting: Meeting) -> MeetingEntry:
		return cls(
			id=meeting.id, title=meeting.title, started=meeting.started, source=meeting.source, stage=meeting.stage,
			length=meeting.length, lines=len(meeting.lines), report=bool(meeting.report), revision=meeting.revision,
		)


class MeetingChanged(msgspec.Struct, frozen=True, tag_field="kind", tag="meeting"):
	""" What the clients are told of a meeting that is new or changed, without an entry when it is gone. """
	meeting: str
	entry: MeetingEntry | None


class Meetings(Database):
	def meetings(self) -> list[Meeting]:
		""" The meetings, the last started first, those of the PC the user deleted included. """
		rows = self.db.execute("SELECT data FROM meetings ORDER BY started DESC")
		return [msgspec.json.decode(row["data"], type=Meeting) for row in rows]

	def meeting(self, meeting_id: str) -> Meeting:
		"""
		Raises:
			KeyError: The hub has no such meeting.
		"""
		row = self.db.execute("SELECT data FROM meetings WHERE id = ?", (meeting_id,)).fetchone()
		if row is None:
			raise KeyError(f"no meeting {meeting_id}")
		return msgspec.json.decode(row["data"], type=Meeting)

	def save_meeting(self, meeting: Meeting) -> None:
		""" Keeps a meeting as it is now, under the next revision. """
		meeting.revision += 1
		with self.db:
			self.db.execute(
				"INSERT OR REPLACE INTO meetings (id, started, data) VALUES (?, ?, ?)",
				(meeting.id, meeting.started, msgspec.json.encode(meeting).decode()),
			)

	def forget_meeting(self, meeting_id: str) -> None:
		with self.db:
			self.db.execute("DELETE FROM meetings WHERE id = ?", (meeting_id,))

