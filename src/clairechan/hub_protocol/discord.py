""" What the hub asks of the user's Discord bot, which runs on the PC with its history, and what the PC answers.

The hub only reads, and keeps nothing of it. An id reaches the page as text, as JavaScript rounds a number this large.
"""
# Imports
import msgspec


# Classes
class ListRooms(msgspec.Struct, frozen=True, tag="list_rooms"):
	""" The servers' channels and threads, with the private conversations when the PC shows them. """


class ReadRoom(msgspec.Struct, frozen=True, tag="read_room"):
	""" The last messages of a channel, or of every one without it, before the message `before` and holding `words` if any. """
	room: int = 0
	before: int = 0
	words: str = ""


class OpenFile(msgspec.Struct, frozen=True, tag="open_file"):
	message: int
	file: int


class Room(msgspec.Struct, frozen=True):
	id: str
	server: str
	""" The name of its server, empty for a private conversation. """
	server_id: str
	name: str
	kind: str
	""" Discord's name for its type, such as `text`, `forum` or `public_thread`, or `dm`. """
	parent: str
	""" The channel of a thread. """
	newest: str
	""" Its last message kept, "0" without one. """


class Rooms(msgspec.Struct, frozen=True, tag="rooms"):
	rooms: list[Room]
	private: bool
	""" Whether the PC shows the private conversations to the hub. """
	online: bool
	""" Whether the bot is connected: the history ends where it was otherwise. """


class File(msgspec.Struct, frozen=True):
	id: str
	name: str
	size: int
	type: str


class Said(msgspec.Struct, frozen=True):
	id: str
	room: str
	author: str
	""" The id of who wrote it. """
	name: str
	bot: bool
	text: str
	at: float
	edited: bool
	reply_to: str
	""" The message it replies to, "0" for none. """
	files: list[File]


class Page(msgspec.Struct, frozen=True, tag="page"):
	messages: list[Said]
	""" Oldest first. """
	more: bool
	""" Whether there may be older ones. """


class Content(msgspec.Struct, frozen=True, tag="content"):
	media: str
	data: bytes


class Refused(msgspec.Struct, frozen=True, tag="refused"):
	reason: str


class Browse(msgspec.Struct, frozen=True, tag_field="kind", tag="browse"):
	""" The hub asks the PC. """
	request: str
	what: ListRooms | ReadRoom | OpenFile


class Browsed(msgspec.Struct, frozen=True, tag_field="kind", tag="browsed"):
	""" The PC's answer. """
	request: str
	answer: Rooms | Page | Content | Refused


# Constants
type Ask = ListRooms | ReadRoom | OpenFile
type Answer = Rooms | Page | Content | Refused
ANSWERS: msgspec.json.Decoder[Answer] = msgspec.json.Decoder(Rooms | Page | Content | Refused)

