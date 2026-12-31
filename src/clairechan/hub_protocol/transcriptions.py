""" The meetings the PC transcribes: what the hub asks of it, and the transcriptions of its folder, which the hub copies.
A meeting is named by when it started, as `2026-12-22-21-02`, which its files share. The PC writes a phone's dictations too. """
# Imports
from typing import Literal

import msgspec


# Classes
class Transcribe(msgspec.Struct, frozen=True, tag_field="kind", tag="transcribe"):
	""" A finished dictation, 16-bit mono at 16 kHz in base64, for the PC's Whisper to write. """
	request: str
	sound: str


class Meet(msgspec.Struct, frozen=True, tag_field="kind", tag="meet"):
	""" A client has the PC transcribe a meeting, or stop when not `on`. """
	request: str
	on: bool


class Met(msgspec.Struct, frozen=True, tag_field="kind", tag="met"):
	""" What became of the `meet` of the same `request`: why the PC does not record, empty when it did as asked. """
	request: str
	refused: str


class KeptTranscripts(msgspec.Struct, frozen=True, tag_field="kind", tag="transcripts"):
	""" The files the hub has, each with when it changed: the PC sends the others, then those that change. """
	kept: dict[str, float]


class Sentence(msgspec.Struct, frozen=True):
	at: float
	""" In seconds since the meeting started. """
	who: str
	text: str


class Transcript(msgspec.Struct, frozen=True, tag_field="kind", tag="transcript"):
	""" A file of a meeting of the PC, one of several when its voices were told apart or the user made a copy. """
	meeting: str
	started: float
	file: str
	changed: float
	sentences: list[Sentence]


class Recorded(msgspec.Struct, frozen=True, tag_field="kind", tag="recorded"):
	""" The meeting the PC records now or tells the voices of, none when it is empty: the others are over. """
	meeting: str = ""
	started: float = 0
	stage: Literal["recording", "voices"] = "recording"


# Constants
type FromPc = Met | Transcript | Recorded

