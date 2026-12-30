""" The meetings of the hub: those a phone records, and those the PC transcribes, which `from_pc.py` copies. """
# Imports
import asyncio
import logging
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from clairechan.hub.ears import Transcriber
from clairechan.hub.meetings import closing
from clairechan.hub.meetings.recording import Cuts, Cutter, Recording
from clairechan.hub.store.meetings import Meeting, MeetingChanged, MeetingEntry
from clairechan.voice.diarization import Turn, turns_in

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.hub")
AWAY_S: float = 3600.0
""" How long a meeting whose phone or PC went away waits for it before it ends by itself: the phone sends what it kept meanwhile. """
SOUND_S: float = 30 * 86400.0
""" How long the sound of a meeting is kept, for a passage badly written to be heard again. """


# Classes
class Meetings:
	ears: Transcriber
	""" What writes the sentences, set as the hub's app is made. """

	def __init__(self, hub: Hub) -> None:
		self.hub = hub
		self.folder = hub.store.path.parent / "meetings"
		self.cutter: Callable[[], Cuts] = Cutter
		self.voices: Callable[[Path], list[Turn]] = turns_in
		self.reporter: Callable[[str], str] | None = None
		""" Writes the report of a transcription, None without a Claude account to ask. """
		self.recordings: dict[str, Recording] = {}
		self.closings: dict[str, asyncio.Task[None]] = {}
		self.live = {meeting.id for meeting in hub.store.meetings() if meeting.stage != "done"}
		""" The meetings that are not over. """
		self.seen: dict[str, float] = {}
		""" When the phone or the PC that records each of them last gave a sign, in `time.monotonic` seconds. """
		self.asked: dict[str, asyncio.Future[str]] = {}
		""" The answers waited for of the PC, asked to transcribe or to stop, by request. """

	@property
	def working(self) -> bool:
		""" Whether a restart of the hub would cut a recording or what follows it. """
		return bool(self.recordings or self.closings)

	async def tend(self) -> None:
		""" Goes on with the meetings a restart cut, ends those whose phone or PC is gone, and erases the old sounds. """
		now = time.monotonic()
		for meeting_id in list(self.live):
			meeting = self.hub.store.meeting(meeting_id)
			from_pc = meeting.source == "pc"
			if from_pc and "pc" in self.hub.runners:
				self.seen[meeting_id] = now
			recorded = meeting.stage == "recording" or (from_pc and meeting.stage == "voices")
			if not recorded or now - self.seen.setdefault(meeting_id, now) > AWAY_S:
				self.close(meeting_id)

		for sound in self.folder.glob("*"):
			if time.time() - sound.stat().st_mtime > SOUND_S:
				sound.unlink()

	async def keep(self, meeting: Meeting) -> None:
		""" Keeps a meeting as it was just changed, and tells the clients. """
		self.hub.store.save_meeting(meeting)
		(self.live.discard if meeting.stage == "done" else self.live.add)(meeting.id)
		await self.hub.broadcast(MeetingChanged(meeting=meeting.id, entry=None if meeting.deleted else MeetingEntry.of(meeting)))

	async def forget(self, meeting: Meeting) -> None:
		self.hub.store.forget_meeting(meeting.id)
		self.live.discard(meeting.id)
		await self.hub.broadcast(MeetingChanged(meeting=meeting.id, entry=None))

	def sound(self, meeting_id: str) -> Path:
		""" Where the samples of a meeting are kept until its voices are told apart, an MP3 beside them taking their place then. """
		return self.folder / f"{meeting_id}.pcm"

	async def record(self) -> str:
		""" A new meeting for a phone to record. """
		meeting = Meeting(id=uuid.uuid4().hex, started=time.time(), source="phone")
		await self.keep(meeting)
		return meeting.id

	def recording(self, meeting_id: str) -> Recording:
		""" The recording of a meeting, taken up where a restart of the hub left it.

		Raises:
			KeyError:   There is no such meeting.
			ValueError: It is over, or the PC's.
		"""
		if recording := self.recordings.get(meeting_id):
			return recording
		meeting = self.hub.store.meeting(meeting_id)
		if meeting.source != "phone" or meeting.stage != "recording":
			raise ValueError("This meeting is over.")
		self.folder.mkdir(parents=True, exist_ok=True)
		return self.recordings.setdefault(meeting_id, Recording(self, meeting_id, self.ears, self.cutter))

	def close(self, meeting_id: str) -> None:
		""" Takes a meeting to its report, on a task of its own. """
		if meeting_id not in self.closings:
			self.closings[meeting_id] = asyncio.create_task(self.closed(meeting_id))

	async def closed(self, meeting_id: str) -> None:
		try:
			await closing.close(self, meeting_id)
		except Exception:
			LOG.exception("The meeting %s could not be closed", meeting_id)
			meeting = self.hub.store.meeting(meeting_id)
			meeting.stage, meeting.failed = "done", "The meeting could not be closed."
			await self.keep(meeting)
		finally:
			del self.closings[meeting_id]

	async def report(self, meeting_id: str) -> None:
		""" Writes the report of a meeting that is over, again if it has one.

		Raises:
			KeyError:   There is no such meeting.
			ValueError: It is not over.
		"""
		meeting = self.over(meeting_id)
		meeting.stage, meeting.failed = "report", ""
		self.close(meeting_id)
		await self.keep(meeting)

	async def delete(self, meeting_id: str) -> None:
		""" Deletes a meeting that is over, with its sound. The files of the PC stay there.

		Raises:
			KeyError:   There is no such meeting.
			ValueError: It is not over.
		"""
		meeting = self.over(meeting_id)
		if meeting.source == "phone":
			for suffix in (".pcm", ".mp3"):
				self.sound(meeting_id).with_suffix(suffix).unlink(missing_ok=True)
			await self.forget(meeting)
			return
		meeting.deleted, meeting.lines, meeting.report = True, [], ""
		await self.keep(meeting)

	def over(self, meeting_id: str) -> Meeting:
		meeting = self.hub.store.meeting(meeting_id)
		if meeting.stage != "done" or meeting_id in self.closings:
			raise ValueError("This meeting is not over.")
		return meeting

