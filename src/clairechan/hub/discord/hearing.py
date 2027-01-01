""" Decides what becomes of each message the Discord bot of the hub hears.

A private message goes to the conversation it is given to, or waits for the user.
In a channel plugged to Claire, what is said to the bot goes to the conversation of the channel, of its forum, or a new one.
Someone the allowlist keeps out is a request, which the user alone sees.
"""
# Imports
import asyncio
import logging
import re
import time
from typing import TYPE_CHECKING

from clairechan.discord_bot.history import DM, Channel, Message
from clairechan.hub.discord import wording
from clairechan.hub.discord.settings import Plug

if TYPE_CHECKING:
	from clairechan.hub.discord.service import DiscordService

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.hub")
READ: int = 200
""" The most messages of a channel looked at at once. """
HOURLY: int = 30
""" How many messages of a channel reach Claire in an hour, as each one costs a turn. """
BOT_TURNS: int = 3
""" How many messages of bots in a row reach her in a channel while no human writes there. """
CALL: re.Pattern[str] = re.compile(r"<@(?P<role>&?)!?(?P<id>\d+)>")


# Classes
class Hearing:
	def __init__(self, service: DiscordService) -> None:
		self.service, self.kept = service, service.kept
		self.looking: dict[int, asyncio.Lock] = {}
		self.told_at: dict[int, list[float]] = {}
		""" When each channel last had messages given to Claire. """

	# What it hears
	def heard(self, room: int) -> None:
		self.service.soon(self.look(room))

	async def look(self, room: int) -> None:
		""" Follows what is new in a channel, one look at a time. """
		async with self.looking.setdefault(room, asyncio.Lock()):
			if not (known := self.service.seen().channel(room)):
				await self.forget(room)
				return

			while (after := self.read_to(known)) is not None and (news := self.service.seen().following(room, after, READ)):
				for message in news:
					# The user may have unplugged the channel, or plugged it again, while the message before was given
					if (after := self.read_to(known)) is None:
						break
					if message.id > after:
						# Kept before it is given, so that a hub stopped in between gives none twice
						self.kept.now.given[str(room)] = message.id
						self.kept.save()
						plug = self.plug(known)
						await (self.in_channel(known, plug, message) if plug else self.in_private(known, message))
		self.service.tell()

	def plug(self, room: Channel) -> Plug | None:
		plugs = self.kept.now.plugs
		return plugs.get(str(room.id)) or plugs.get(str(room.parent)) if room.guild_id else None

	def read_to(self, room: Channel) -> int | None:
		""" The message of a channel after which nothing was looked at yet, None for one that is not plugged. """
		plug = self.plug(room)
		if room.guild_id and not plug:
			return None
		return max(self.kept.now.given.get(str(room.id), 0), plug.since if plug else self.kept.now.since)

	async def forget(self, room: int) -> None:
		""" Unplugs a channel deleted on Discord. Its conversation stays. """
		settings, key = self.kept.now, str(room)
		if key in settings.links or key in settings.plugs:
			self.service.unplug(room)
			await self.service.notify("Discord", "A channel plugged to Claire was deleted.")
		settings.given.pop(key, None)
		settings.unread.pop(key, None)
		self.kept.save()
		await self.service.changed()

	async def in_private(self, room: Channel, message: Message) -> None:
		if message.author != room.parent or self.kept.now.blocks(message.author):
			return
		settings, key = self.kept.now, str(room.id)
		name, text = settings.shown(message.author, message.name), message.text or "📎"
		if not settings.may_talk(message.author):
			# Once for all they write until the user answers their request
			first = next((each.id for each in self.asked_since(room) if each.id > settings.since), message.id)
			if message.id == first:
				await self.service.notify(f"{name} (Discord)", text, room.id)
			return

		if (link := settings.links.get(key)) and await self.service.give(link, self.told(room, message)):
			return
		settings.links.pop(key, None)
		settings.unread[key] = settings.unread.get(key, 0) + 1
		self.kept.save()
		await self.service.notify(f"{name} (Discord)", text, room.id)

	async def in_channel(self, room: Channel, plug: Plug, message: Message) -> None:
		settings = self.kept.now
		if not self.calls(room, message) or not self.may_call(room, plug, message):
			return
		times = [at for at in self.told_at.get(room.id, []) if time.time() - at < 3600]
		if len(times) >= HOURLY:
			LOG.warning("The Discord channel %s had its %s messages of the hour for Claire", room.id, HOURLY)
			return

		self.told_at[room.id] = [*times, time.time()]
		prompt = self.told(room, message)
		link = settings.links.get(str(room.id)) or settings.links.get(str(room.parent), "")
		if not link or not await self.service.give(link, prompt):
			made = await self.service.converse(f"Discord · #{room.name}", prompt)
			# The user may have unplugged the channel meanwhile, or given it to another conversation
			if self.plug(room) is plug and settings.links.get(str(room.id), "") in {"", link}:
				self.service.link(room.id, made)

	def calls(self, room: Channel, message: Message) -> bool:
		""" Whether a message speaks to the bot: it names it or one of its roles, or answers it. """
		me = self.service.bot.user.id if self.service.bot and self.service.bot.user else 0
		if not self.service.bot or not me or message.author == me:
			return False
		answered, roles = self.service.seen().message(message.reply_to), self.service.bot.roles(room)
		return bool(answered and answered.author == me) or any(
			int(found["id"]) in (roles if found["role"] else {me}) for found in CALL.finditer(message.text)
		)

	def may_call(self, room: Channel, plug: Plug, message: Message) -> bool:
		if self.kept.now.blocks(message.author) or not (plug.everyone or self.kept.now.may_talk(message.author)):
			return False
		if not message.bot:
			return True
		# Two bots that answer each other would never stop
		before = [each for each in self.service.seen().latest(room.id, READ, message.id) if not self.mine(each)]
		return not all(each.bot for each in before[-BOT_TURNS:]) or len(before) < BOT_TURNS

	def mine(self, message: Message) -> bool:
		return bool(self.service.bot and self.service.bot.user and message.author == self.service.bot.user.id)

	def told(self, room: Channel, message: Message) -> str:
		""" A message as the conversation gets it. """
		settings = self.kept.now
		person, answered = settings.people.get(str(message.author)), self.service.seen().message(message.reply_to)
		if answered and (answered.channel != room.id or settings.blocks(answered.author)):
			answered = None
		# Nor may a stranger, or another bot, be quoted by someone trusted to have her act
		trusted = settings.trusts(message.author) and (not answered or self.mine(answered) or settings.trusts(answered.author))
		return wording.said(
			room, message, settings.shown(message.author, message.name), person.note if person else "",
			answered.text if answered else "", trusted=trusted,
		)

	# The people the allowlist keeps out
	def asked_since(self, room: Channel) -> list[Message]:
		""" What someone who is not on the allowlist wrote since the user last ignored them. """
		person = self.kept.now.people.get(str(room.parent))
		return self.service.seen().written_by(room.parent, room.id, person.answered if person else 0, READ)

	def requests(self) -> list[tuple[Channel, list[Message]]]:
		if not self.service.history or not self.kept.now.allowlist:
			return []
		rooms = [
			room for room in self.service.history.channels_where(f"kind = '{DM}'") if not self.kept.now.may_talk(room.parent)
			and not self.kept.now.blocks(room.parent)
		]
		return [(room, asked) for room in rooms if (asked := self.asked_since(room))]

