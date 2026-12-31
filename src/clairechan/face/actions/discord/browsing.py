""" What the hub's page reads of the bot, and never writes: the channels, their messages with their files, and who reads them.

The private conversations, which the history keeps only with the allowed recipients, stay out of it unless the config shows them.
"""
# Imports
import threading

import msgspec

from clairechan.discord_bot import pages
from clairechan.discord_bot.refusals import RefusedError
from clairechan.face.actions.discord.forum import settings
from clairechan.face.actions.discord.service import SERVICE, State
from clairechan.hub_protocol.discord import (
	Answer,
	Ask,
	Content,
	ListMembers,
	ListRooms,
	Members,
	OpenAvatar,
	OpenFile,
	ReadRoom,
	Refused,
	Rooms,
)
from clairechan.link import PEER, Reply, to_face

# Constants
FILE_BYTES: int = 10 * 1024 * 1024
""" The largest file the PC gives the hub, on the connection its conversations share. """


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
				return Rooms([pages.told(room) for room in rooms], private=private, online=online, members=True, forums=forums)
			case ReadRoom():
				return pages.page(SERVICE.history(), what, private=private)
			case OpenFile():
				return content(what, private=private)
			case ListMembers(room=room):
				return members(room, private=private)
			case OpenAvatar(user=user):
				return SERVICE.ask(lambda bot: bot.avatar(user))
	except RefusedError as refusal:
		return Refused(str(refusal))


def content(asked: OpenFile, *, private: bool) -> Content | Refused:
	message = SERVICE.history().message(asked.message)
	file = next((file for file in message.attachments if file.id == asked.file), None) if message else None
	if not message or not file or not pages.shown(SERVICE.history(), message.channel, private=private):
		return Refused("This file is gone.")
	if file.size > FILE_BYTES:
		return Refused("This file is too large to go through the hub.")
	_link, data = SERVICE.ask(lambda bot: bot.attachment(message, file.id, read=True))
	return Content(file.type.partition(";")[0], data)


def members(room: int, *, private: bool) -> Members | Refused:
	channel = SERVICE.history().channel(room)
	if not channel or not pages.shown(SERVICE.history(), room, private=private):
		return Refused("This channel is gone.")
	return SERVICE.ask(lambda bot: bot.audience(channel))

