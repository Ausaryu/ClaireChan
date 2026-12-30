""" What the hub's page reads of the bot, and never writes: the channels, their messages with their files, and who reads them.

The private conversations, which the history keeps only with the allowed recipients, stay out of it unless the config shows them.
"""
# Imports
import threading

import msgspec

from clairechan.face.actions.discord.forum import settings
from clairechan.face.actions.discord.history import Channel, Message
from clairechan.face.actions.discord.reading import EPOCH_MS
from clairechan.face.actions.discord.service import SERVICE, RefusedError, State
from clairechan.face.permission.questions import folded
from clairechan.hub_protocol.discord import (
	Answer,
	Ask,
	Content,
	File,
	ListMembers,
	ListRooms,
	Members,
	OpenAvatar,
	OpenFile,
	Page,
	Quoted,
	ReadRoom,
	Refused,
	Room,
	Rooms,
	Said,
)
from clairechan.link import PEER, Reply, to_face

# Constants
COUNT: int = 50
""" Messages of a page. """
FILE_BYTES: int = 10 * 1024 * 1024
""" The largest file the PC gives the hub, on the connection its conversations share. """
QUOTED_CHARS: int = 200


# Functions
def answer_soon(message: to_face.Browse, *, private: bool) -> None:
	""" Answers on a thread of its own, as a file is fetched from Discord. """
	def answered() -> None:
		PEER.send(Reply(to=message.ask, text=msgspec.json.encode(answer(message.what, private=private)).decode()))

	threading.Thread(target=answered, daemon=True).start()


def answer(what: Ask, *, private: bool) -> Answer:
	""" What the page asks for, `private` telling whether it may show the private conversations. """
	if not SERVICE.on:
		return Refused("The Discord bot is off on the PC.")
	try:
		match what:
			case ListRooms():
				rooms = SERVICE.history().channels_where("guild_id != 0 OR ?", private)
				online = SERVICE.state in {State.CONNECTED, State.CATCHING_UP}
				forums = [str(forum.id) for guild in settings.load() for forum in guild.forums]
				return Rooms([told(room) for room in rooms], private=private, online=online, members=True, forums=forums)
			case ReadRoom():
				return page(what, private=private)
			case OpenFile():
				return content(what, private=private)
			case ListMembers(room=room):
				return members(room, private=private)
			case OpenAvatar(user=user):
				return SERVICE.ask(lambda bot: bot.avatar(user))
	except RefusedError as refusal:
		return Refused(str(refusal))


def page(asked: ReadRoom, *, private: bool) -> Page | Refused:
	history = SERVICE.history()
	if asked.room and not shown(asked.room, private=private):
		return Refused("This channel is gone.")

	if asked.room and not asked.words:
		messages = history.latest(asked.room, COUNT, asked.before)
	else:
		messages = history.messages_where(
			"instr(folded, ?) > 0 AND (? = 0 OR channel = ?) AND (? = 0 OR id < ?) "
			"AND channel IN (SELECT id FROM channels WHERE guild_id != 0 OR ?)",
			[folded(asked.words), asked.room, asked.room, asked.before, asked.before, private], COUNT,
		)
	return Page([said(message) for message in messages], more=len(messages) == COUNT)


def content(asked: OpenFile, *, private: bool) -> Content | Refused:
	message = SERVICE.history().message(asked.message)
	file = next((file for file in message.attachments if file.id == asked.file), None) if message else None
	if not message or not file or not shown(message.channel, private=private):
		return Refused("This file is gone.")
	if file.size > FILE_BYTES:
		return Refused("This file is too large to go through the hub.")
	_link, data = SERVICE.ask(lambda bot: bot.attachment(message, file.id, read=True))
	return Content(file.type.partition(";")[0], data)


def members(room: int, *, private: bool) -> Members | Refused:
	channel = SERVICE.history().channel(room)
	if not channel or not shown(room, private=private):
		return Refused("This channel is gone.")
	return SERVICE.ask(lambda bot: bot.audience(channel))


def shown(room: int, *, private: bool) -> bool:
	found = SERVICE.history().channel(room)
	return bool(found and (found.guild_id or private))


def told(room: Channel) -> Room:
	return Room(str(room.id), room.guild, str(room.guild_id), room.name, room.kind, str(room.parent), str(room.newest))


def said(message: Message) -> Said:
	quoted = SERVICE.history().message(message.reply_to) if message.reply_to else None
	if quoted and quoted.channel != message.channel:
		# A forwarded message points at another channel, which may be a private conversation
		quoted = None
	return Said(
		id=str(message.id), room=str(message.channel), author=str(message.author), name=message.name, bot=message.bot,
		text=message.text, at=((message.id >> 22) + EPOCH_MS) / 1000, edited=bool(message.edited), reply_to=str(message.reply_to),
		files=[File(str(file.id), file.name, file.size, file.type) for file in message.attachments],
		quoted=Quoted(quoted.name, quoted.text[:QUOTED_CHARS]) if quoted else None,
	)

