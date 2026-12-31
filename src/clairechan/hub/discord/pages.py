""" What the page is answered by the bot of the hub, as the PC answers it of its own (`face/actions/discord/browsing.py`). """
# Imports
from typing import TYPE_CHECKING

import msgspec

from clairechan.discord_bot import pages
from clairechan.discord_bot.history import DM, Channel
from clairechan.discord_bot.refusals import RefusedError
from clairechan.hub_protocol.discord import (
	Answer,
	Ask,
	Content,
	ListMembers,
	ListRooms,
	OpenAvatar,
	OpenFile,
	ReadRoom,
	Refused,
	Room,
	Rooms,
)

if TYPE_CHECKING:
	from clairechan.hub.discord.service import DiscordService

# Constants
FILE_BYTES: int = 25 * 1024 * 1024


# Functions
async def answer(service: DiscordService, what: Ask) -> Answer:
	""" What the page asks for. Its private conversations show, as the bot is the user's and only their devices read the page. """
	try:
		history = service.seen()
		match what:
			case ListRooms():
				rooms = [told(service, room) for room in history.channels_where("1") if room.kind != "category"]
				return Rooms(rooms, private=True, online=bool(service.bot and service.bot.online), members=True)
			case ReadRoom():
				return pages.page(history, what, private=True)
			case OpenFile():
				return await content(service, what)
			case ListMembers(room=room):
				return await service.ask(lambda bot: bot.audience(service.room(room)))
			case OpenAvatar(user=user):
				return await service.ask(lambda bot: bot.avatar(user))
	except RefusedError as refusal:
		return Refused(str(refusal))


def told(service: DiscordService, room: Channel) -> Room:
	""" A channel, a private conversation being named as the user calls who it is with. """
	person = service.kept.now.people.get(str(room.parent)) if room.kind == DM else None
	return msgspec.structs.replace(pages.told(room), name=person.shown) if person else pages.told(room)


async def content(service: DiscordService, asked: OpenFile) -> Content | Refused:
	message = service.seen().message(asked.message)
	file = next((file for file in message.attachments if file.id == asked.file), None) if message else None
	if not message or not file:
		return Refused("This file is gone.")
	if file.size > FILE_BYTES:
		return Refused("This file is too large to go through the hub.")
	return Content(file.type.partition(";")[0], await service.ask(lambda bot: bot.attachment(message, file.id)))

