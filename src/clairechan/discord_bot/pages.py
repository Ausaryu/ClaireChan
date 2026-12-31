""" What the hub's page is shown of the history of the bot, the ids as text. """
# Imports
from clairechan.discord_bot.history import Channel, History, Message
from clairechan.hub_protocol.discord import File, Page, Quoted, ReadRoom, Refused, Room, Said
from clairechan.phrases import folded

# Constants
EPOCH_MS: int = 1_420_070_400_000
""" When the ids of Discord start, in milliseconds since that of Unix: the bits of an id over the 22nd count from there. """
COUNT: int = 50
""" Messages of a page. """
QUOTED_CHARS: int = 200


# Functions
def page(history: History, asked: ReadRoom, *, private: bool) -> Page | Refused:
	""" The last messages the history holds of what is asked, `private` telling whether the private conversations count. """
	if asked.room and not shown(history, asked.room, private=private):
		return Refused("This channel is gone.")

	if asked.room and not asked.words:
		messages = history.latest(asked.room, COUNT, asked.before)
	else:
		messages = history.messages_where(
			"instr(folded, ?) > 0 AND (? = 0 OR channel = ?) AND (? = 0 OR id < ?) "
			"AND channel IN (SELECT id FROM channels WHERE guild_id != 0 OR ?)",
			[folded(asked.words), asked.room, asked.room, asked.before, asked.before, private], COUNT,
		)
	return Page([said(history, message) for message in messages], more=len(messages) == COUNT)


def shown(history: History, room: int, *, private: bool) -> bool:
	found = history.channel(room)
	return bool(found and (found.guild_id or private))


def told(room: Channel) -> Room:
	return Room(str(room.id), room.guild, str(room.guild_id), room.name, room.kind, str(room.parent), str(room.newest))


def said(history: History, message: Message) -> Said:
	quoted = history.message(message.reply_to) if message.reply_to else None
	if quoted and quoted.channel != message.channel:
		# A forwarded message points at another channel, which may be a private conversation
		quoted = None
	return Said(
		id=str(message.id), room=str(message.channel), author=str(message.author), name=message.name, bot=message.bot,
		text=message.text, at=((message.id >> 22) + EPOCH_MS) / 1000, edited=bool(message.edited), reply_to=str(message.reply_to),
		files=[File(str(file.id), file.name, file.size, file.type) for file in message.attachments],
		quoted=Quoted(quoted.name, quoted.text[:QUOTED_CHARS]) if quoted else None,
	)

