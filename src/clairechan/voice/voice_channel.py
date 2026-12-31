""" A Discord voice channel recorded sentence by sentence: the files its recorder, in her face, leaves to its transcriber.

A session is a folder. Each sentence is a sound there, named after its millisecond in the session and the id of who said it,
which the transcriber replaces with a text of the same name. Only the recorder writes `SESSION`.
"""
# Imports
import wave
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import msgspec
import numpy as np
import stouputils as stp

from clairechan.i18n import tr
from clairechan.paths import APP_DATA

# Constants
FOLDER: Path = APP_DATA / "discord" / "voice"
""" Where each session has its folder, gone once its text is posted. """
SESSION: str = "session.json"
RATE: int = 16000
""" The samples per second Whisper takes. """
PAUSE_S: float = 1.0
""" How long someone is silent for their sentence to end: Discord sends nothing of a silence. """
LONGEST_S: float = 28.0
""" How long a sentence lasts at most, under the 30 s Whisper hears at once. """
SHORTEST_S: float = 0.3
""" Under this, a sentence is a noise. """
GAP_S: float = 0.3
""" A silence within a sentence from which it is kept, a shorter one being the network's. """
type Samples = np.ndarray[tuple[int], np.dtype[np.int16]]


# Classes
class Session(msgspec.Struct, frozen=True, kw_only=True):
	guild: str
	channel: str
	channel_id: int
	started_at: float
	ended_at: float = 0.0
	""" 0 while it is recorded, and after a crash. """
	speakers: dict[int, str] = msgspec.field(default_factory=dict[int, str])
	""" The name of each person heard, by their id. """
	failed: bool = False
	""" Whether the channel was told that its transcription failed. """

	def save(self, folder: Path) -> None:
		with stp.super_open(folder / SESSION, "w") as file:
			file.write(msgspec.json.encode(self).decode())


# `Recorder` adds to it as the person speaks
@dataclass
class Sentence:
	start: float
	""" When it began, as `heard` on the clock of `time.monotonic`. """
	heard: float
	parts: list[Samples] = field(default_factory=list[Samples])
	length: int = 0
	""" The samples of `parts`. """

	def add(self, samples: Samples) -> None:
		self.parts.append(samples)
		self.length += len(samples)


class Recorder:
	""" Cuts the sound of each person into sentences. It holds one of `LONGEST_S` per person at most. """
	def __init__(self, folder: Path, started: float) -> None:
		self.folder = folder
		self.started = started
		self.said: dict[int, Sentence] = {}
		""" The sentence each person is saying, by their id. """

	def hear(self, user: int, pcm: bytes, at: float) -> None:
		""" Adds a piece of sound as Discord gives it, 48 kHz stereo, whose end came at `at`. """
		samples = lowered(pcm)
		self.close_idle(at)
		if (said := self.said.get(user)) and said.length >= LONGEST_S * RATE:
			self.close(user)
			said = None
		if not said:
			said = self.said[user] = Sentence(start=at - len(samples) / RATE, heard=at)

		silence = round((at - said.start) * RATE) - said.length - len(samples)
		if silence > GAP_S * RATE:
			said.add(np.zeros(silence, dtype=np.int16))
		said.add(samples)
		said.heard = at

	def close_idle(self, now: float) -> None:
		for user in [user for user, said in self.said.items() if now - said.heard >= PAUSE_S]:
			self.close(user)

	def close_all(self) -> None:
		for user in list(self.said):
			self.close(user)

	def close(self, user: int) -> None:
		said = self.said.pop(user)
		if said.length < SHORTEST_S * RATE:
			return
		milliseconds = max(0, round((said.start - self.started) * 1000))
		path = self.folder / f"{milliseconds:09d}-{user}.wav"
		# The transcriber looks for the finished files alone
		unfinished = path.with_suffix(".part")
		with wave.open(str(unfinished), "wb") as file:
			file.setnchannels(1)
			file.setsampwidth(2)
			file.setframerate(RATE)
			file.writeframes(np.concatenate(said.parts).tobytes())
		unfinished.replace(path)


# Functions
def lowered(pcm: bytes) -> Samples:
	""" Discord's 48 kHz stereo as the 16 kHz mono Whisper takes: the mean of three samples of both sides.

	>>> lowered(np.array([1, 3, 1, 3, 1, 3, 10, 10, 10, 10, 10, 10], dtype=np.int16).tobytes()).tolist()
	[2, 10]
	"""
	return np.frombuffer(pcm, dtype=np.int16).reshape(-1, 6).mean(axis=1).astype(np.int16)


def load(folder: Path) -> Session:
	return msgspec.json.decode((folder / SESSION).read_bytes(), type=Session)


def transcript(folder: Path, session: Session) -> str:
	""" What was said, in Markdown and in order, empty when nothing was understood. """
	lines: list[str] = []
	for path in sorted(folder.glob("*.txt")):
		milliseconds, user = path.stem.split("-")
		after = int(milliseconds) / 1000
		clock = datetime.fromtimestamp(session.started_at + after).strftime("%H:%M:%S")
		minutes, seconds = divmod(int(after), 60)
		elapsed = f"{minutes // 60:02d}:{minutes % 60:02d}:{seconds:02d}"
		lines.append(f"[{clock} · +{elapsed}] **{session.speakers[int(user)]}** : {path.read_text(encoding='utf-8')}")
	if not lines:
		return ""

	start, end = (datetime.fromtimestamp(at).strftime("%d/%m/%Y %H:%M:%S") for at in (session.started_at, session.ended_at))
	title = tr("Transcription of", "Transcription de")
	speakers = tr("Speakers", "Locuteurs")
	head = [
		f"# {title} #{session.channel} ({session.guild})", f"{start} - {end} ({duration(session)})",
		f"{speakers} : {', '.join(session.speakers.values())}",
	]
	return "\n\n".join([*head, *lines]) + "\n"


def duration(session: Session) -> str:
	"""
	>>> [duration(Session(guild="", channel="", channel_id=1, started_at=0, ended_at=end)) for end in (42, 185, 3720)]
	['42 s', '3 min 05 s', '1 h 02 min']
	"""
	minutes, seconds = divmod(int(session.ended_at - session.started_at), 60)
	if minutes >= 60:
		return f"{minutes // 60} h {minutes % 60:02d} min"
	return f"{minutes} min {seconds:02d} s" if minutes else f"{seconds} s"

