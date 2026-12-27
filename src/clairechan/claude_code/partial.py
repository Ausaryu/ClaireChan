""" The words of a text as the model writes them, which `claude --print` streams besides its whole messages when asked to. """
# Imports
from collections.abc import Mapping
from dataclasses import dataclass

import msgspec

# Constants
FLAG: str = "--include-partial-messages"
""" What has `claude --print` write them, a `stream_event` line for a few words. """


# Classes
@dataclass(frozen=True)
class Piece:
	""" Words the model added to the text it writes, or that it begins another text when there is none. """
	text: str = ""


class Delta(msgspec.Struct, frozen=True):
	text: str = ""


class Streamed(msgspec.Struct, frozen=True):
	""" What the API streams, whose `delta` holds words when it is a piece of text. """
	type: str
	delta: Delta = Delta()


# Functions
def read(row: Mapping[str, object]) -> list[Piece]:
	""" The words a line of `claude --print` adds to the text of the conversation, none for any other line or for an agent's own text.

	>>> event = {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Bon"}}
	>>> read({"type": "stream_event", "event": event, "parent_tool_use_id": None})
	[Piece(text='Bon')]
	>>> read({"type": "stream_event", "event": {"type": "content_block_start"}})
	[Piece(text='')]
	>>> read({"type": "stream_event", "event": event, "parent_tool_use_id": "t1"}), read({"type": "system"})
	([], [])
	"""
	if row.get("type") != "stream_event" or row.get("parent_tool_use_id"):
		return []
	event = msgspec.convert(row["event"], Streamed)
	return [Piece(event.delta.text)] if event.delta.text or event.type == "content_block_start" else []

