""" What the hub asks of the user's Discord bot, which runs on the PC with its history, and what the PC answers.

The hub only reads, and keeps nothing of it. An id reaches the page as text, as JavaScript rounds a number this large.
"""
# Imports
from typing import Literal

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


class ListMembers(msgspec.Struct, frozen=True, tag="list_members"):
	""" Who can read a channel or a private conversation. """
	room: int


class OpenAvatar(msgspec.Struct, frozen=True, tag="open_avatar"):
	user: int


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
	members: bool = False
	""" Whether this PC answers `ListMembers` and `OpenAvatar`, which one with an older version does not. """
	forums: list[str] | None = None
	""" The forums of the PC's Discord menu, which the page shows first, None from a PC with an older version. """


class File(msgspec.Struct, frozen=True):
	id: str
	name: str
	size: int
	type: str


class Quoted(msgspec.Struct, frozen=True):
	""" The start of the message another one replies to. """
	name: str
	text: str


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
	quoted: Quoted | None = None
	""" None when the history does not have it. """


class Page(msgspec.Struct, frozen=True, tag="page"):
	messages: list[Said]
	""" Oldest first. """
	more: bool
	""" Whether there may be older ones. """


class Member(msgspec.Struct, frozen=True):
	id: str
	name: str
	bot: bool
	status: str
	""" Discord's name for it: `online`, `idle`, `dnd` or `offline`. """


class Group(msgspec.Struct, frozen=True):
	kind: Literal["role", "online", "offline", "members"]
	""" `members` are the two of a private conversation, or those without a role for a bot that is not told who is connected. """
	name: str
	""" The name of the role, empty for the other kinds. """
	count: int
	members: list[Member]
	""" The first ones only, when there are too many. """


class Members(msgspec.Struct, frozen=True, tag="members"):
	groups: list[Group]


class Content(msgspec.Struct, frozen=True, tag="content"):
	media: str
	data: bytes


class Refused(msgspec.Struct, frozen=True, tag="refused"):
	reason: str


class Browse(msgspec.Struct, frozen=True, tag_field="kind", tag="browse"):
	""" The hub asks the PC. """
	request: str
	what: ListRooms | ReadRoom | OpenFile | ListMembers | OpenAvatar


class Browsed(msgspec.Struct, frozen=True, tag_field="kind", tag="browsed"):
	""" The PC's answer. """
	request: str
	answer: Rooms | Page | Content | Members | Refused


class BotActs(msgspec.Struct, frozen=True, tag_field="kind", tag="bot_acts"):
	""" What the bot does now in each conversation where it works, by id, told by the PC at each change. """
	rooms: dict[str, Act] = {}


class DiscordChanged(msgspec.Struct, frozen=True, tag_field="kind", tag="discord_changed"):
	""" What the hub tells the page once something of the bot it runs changed, which the page then asks again. """
	links: dict[str, str]
	""" The conversation of Claire each Discord conversation is given to. """


# Constants
type Act = Literal["writes", "waits", "transcribes"]
""" It writes an answer, waits for the user's agreement in the conversation of the post, or transcribes a voice channel. """
type Ask = ListRooms | ReadRoom | OpenFile | ListMembers | OpenAvatar
type Answer = Rooms | Page | Content | Members | Refused
ANSWERS: msgspec.json.Decoder[Answer] = msgspec.json.Decoder(Rooms | Page | Content | Members | Refused)

