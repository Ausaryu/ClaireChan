""" The recording of a meeting by a phone: its sound, kept in a file as it comes, is written sentence by sentence meanwhile.

The phone sends 16-bit mono samples at `RATE`, from the byte the hub says it has as it connects, which it tells again as it goes:
a phone that lost its network sends what is missing. Any text ends the meeting.
"""
# Imports
import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

import numpy as np
from fastapi import WebSocket

from clairechan.hub import models, pc_ears
from clairechan.hub.ears import BYTES_S, RATE, Samples, Transcriber, samples_of
from clairechan.hub.store.meetings import Line

if TYPE_CHECKING:
	from clairechan.hub.meetings.course import Meetings

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.hub")
PAUSE_S: float = 0.5
""" The silence that ends a sentence: short, as a sentence is given to one voice and people answer one another fast. """
LONGEST_S: float = 15.0
""" Past it, a sentence is cut at its next breath, so that one who talks without a pause is written as they go. """
STEP_BYTES: int = BYTES_S
""" The new sound worth looking for sentences in, after which the phone is told what the hub has. """
READ_BYTES: int = 60 * BYTES_S
""" The most sound looked at in one go, a phone that was away for long sending all it kept at once. """
PC_REST_S: float = 60.0
""" How long the PC is left alone once it did not answer: each sentence would wait for it otherwise. """


# Classes
@dataclass(frozen=True)
class Speech:
	""" A sentence cut from the sound, `start` being its first sample since the first one given. """
	start: int
	samples: Samples


class Cuts(Protocol):
	""" Cuts sound given in order into sentences, the `last` of it ending the one being said. """

	def __call__(self, samples: Samples, *, last: bool) -> list[Speech]: ...


class Cutter:
	""" Cuts where nobody speaks, as Silero VAD hears it. """

	def __init__(self) -> None:
		self.detector = models.voice_detector(2 * READ_BYTES // BYTES_S, PAUSE_S, LONGEST_S)

	def __call__(self, samples: Samples, *, last: bool) -> list[Speech]:
		self.detector.accept_waveform(samples)
		if last:
			self.detector.flush()
		found: list[Speech] = []
		while not self.detector.empty():
			found.append(Speech(self.detector.front.start, np.array(self.detector.front.samples, np.float32)))
			self.detector.pop()
		return found


class Recording:
	""" A meeting a phone records. Its coroutines run on the hub's loop, which alone touches it. """

	def __init__(self, meetings: Meetings, meeting_id: str, ears: Transcriber, cutter: Callable[[], Cuts]) -> None:
		self.meetings, self.id, self.ears, self.cutter = meetings, meeting_id, ears, cutter
		self.path = meetings.sound(meeting_id)
		self.path.touch()
		self.origin = meetings.hub.store.meeting(meeting_id).heard
		""" The first sample to write, past those a hub that started again had written. """
		self.read = 2 * self.origin
		self.socket: WebSocket | None = None
		self.ended = False
		self.pc_after = 0.0
		self.news = asyncio.Event()
		self.writing = asyncio.create_task(self.write())

	async def listen(self, socket: WebSocket) -> bool:
		""" Keeps the sound the phone sends until it goes away, and says whether it ended the meeting.
		One that connects again takes the place of the connection it lost, which may not know yet. """
		if self.ended:
			return False
		self.socket = socket
		with self.path.open("ab", buffering=0) as file:
			told = kept = file.tell()
			await socket.send_json({"have": kept})
			while True:
				message = await socket.receive()
				self.meetings.seen[self.id] = time.monotonic()
				if self.socket is not socket or message["type"] == "websocket.disconnect":
					return False
				chunk: bytes = message.get("bytes") or b""
				if not chunk:
					return True

				kept += file.write(chunk)
				if kept - told >= STEP_BYTES:
					told = kept
					self.news.set()
					await socket.send_json({"have": kept})

	async def end(self) -> None:
		""" Ends once every sentence is written. """
		self.ended, self.socket = True, None
		self.news.set()
		await self.writing

	async def write(self) -> None:
		cuts = await asyncio.to_thread(self.cutter)
		ended = False
		while not ended:
			await self.news.wait()
			self.news.clear()
			ended = self.ended
			while speeches := await asyncio.to_thread(self.sentences, cuts, last=ended):
				for speech in speeches:
					# What fails loses the sentence, never the meeting
					try:
						await self.add(speech)
					except (OSError, RuntimeError):
						LOG.exception("A sentence of the meeting %s is lost, the recording goes on", self.id)

	def sentences(self, cuts: Cuts, *, last: bool) -> list[Speech]:
		""" The next sentences of the sound that came since, none once all of it was read. """
		with self.path.open("rb") as file:
			file.seek(self.read)
			while sound := file.read(READ_BYTES):
				# A sample cut in two waits for its other half
				sound = sound[:len(sound) // 2 * 2]
				self.read += len(sound)
				if not sound:
					return []
				if found := cuts(samples_of(sound), last=False):
					return found
		return cuts(samples_of(b""), last=True) if last else []

	async def add(self, speech: Speech) -> None:
		""" Writes a sentence, on the PC while it is on, whose Whisper keeps to one language. """
		hub = self.meetings.hub
		text = await asyncio.to_thread(self.ears, speech.samples)
		# Only what the ears found words in: Whisper writes some of its own on noise
		if text and "pc" in hub.runners and time.monotonic() > self.pc_after:
			better = await pc_ears.written(hub, (speech.samples * 32767).astype(np.int16).tobytes())
			self.pc_after = 0.0 if better else time.monotonic() + PC_REST_S
			text = better or text

		start = self.origin + speech.start
		meeting = hub.store.meeting(self.id)
		meeting.heard = start + len(speech.samples)
		meeting.length = self.read / BYTES_S
		if text:
			meeting.lines.append(Line(at=start / RATE, until=meeting.heard / RATE, who="", text=text))
		await self.meetings.keep(meeting)

