""" The Discord bot that runs beside the hub, on its loop. It keeps its history and hands each channel where something was written
to `service.py`, which decides what becomes of it. Only this module loads `discord.py`, which an install may lack. """
# Imports
import asyncio
import logging
from collections.abc import Callable, Sequence
from io import BytesIO
from typing import override

import aiohttp
import discord

from clairechan.discord_bot import audience
from clairechan.discord_bot.catching_up import may_read
from clairechan.discord_bot.history import Channel, History, Message, Recipient
from clairechan.discord_bot.refusals import RefusedError
from clairechan.hub.discord.reader import ServerReader
from clairechan.hub.discord.settings import Kept, Person
from clairechan.hub_protocol.discord import Content, Members

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.hub")
FOUND: int = 20


# Classes
class ServerBot(discord.Client):
	def __init__(
		self, history: History, kept: Kept, heard: Callable[[int], None], told: Callable[[], None], *, presences: bool = True,
	) -> None:
		""" Starts nothing yet.

		Args:
			heard: What takes the id of each channel where something was written, or found there after an absence.
			told: What is called as the bot connects or goes away.
			presences: Whether Discord tells it who is connected, which its owner may not have turned on.
		"""
		intents = discord.Intents(
			guilds=True, members=True, presences=presences, guild_messages=True, dm_messages=True, message_content=True,
		)
		super().__init__(intents=intents, max_messages=None, allowed_mentions=discord.AllowedMentions.none())
		self.history, self.kept, self.heard, self.told = history, kept, heard, told
		self.online = False
		self.reading: asyncio.Task[None] | None = None
		self.held: set[int] = set()
		""" The channels where something was said while what came before was still to be read. """
		self.reader = ServerReader(self, history, kept, lambda room: heard(room.id))

	@override
	async def close(self) -> None:
		if self.reading:
			self.reading.cancel()
		await super().close()

	# What Discord tells
	async def on_connect(self) -> None:
		# A new session, unlike a resumed one, does not give the messages it missed
		self.reader.live.clear()

	async def on_ready(self) -> None:
		self.online = True
		self.read_again()
		self.told()

	async def on_resumed(self) -> None:
		self.online = True
		self.told()

	async def on_disconnect(self) -> None:
		self.online = False
		self.told()

	async def on_guild_join(self, _guild: discord.Guild) -> None:
		self.read_again()

	async def on_guild_available(self, _guild: discord.Guild) -> None:
		if self.online:
			self.read_again()

	async def on_message(self, message: discord.Message) -> None:
		if isinstance(message.channel, discord.DMChannel):
			if not self.keep_private(message.channel, message.author):
				return
		elif isinstance(message.channel, discord.abc.GuildChannel | discord.Thread) and not self.history.channel(message.channel.id):
			self.reader.know(message.channel)
		self.reader.keep([message])
		if message.channel.id in self.reader.live:
			self.history.read_to(message.channel.id, newest=message.id)
		if self.catching_up(message.channel.id):
			self.held.add(message.channel.id)
		else:
			self.heard(message.channel.id)

	def catching_up(self, room: int) -> bool:
		""" Whether what was said in a channel before its last message is still to be read, which is heard with it then. """
		if room in self.reader.live or (self.online and (not self.reading or self.reading.done())):
			return False
		known = self.history.channel(room)
		return bool(known and (known.newest or known.complete))

	async def on_raw_message_edit(self, payload: discord.RawMessageUpdateEvent) -> None:
		self.reader.keep([payload.message])

	async def on_raw_message_delete(self, payload: discord.RawMessageDeleteEvent) -> None:
		self.reader.forget({payload.message_id})

	async def on_raw_bulk_message_delete(self, payload: discord.RawBulkMessageDeleteEvent) -> None:
		self.reader.forget(payload.message_ids)

	async def on_guild_channel_create(self, channel: discord.abc.GuildChannel) -> None:
		self.reader.know(channel)

	async def on_guild_channel_update(self, _before: discord.abc.GuildChannel, after: discord.abc.GuildChannel) -> None:
		self.reader.know(after)

	async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel) -> None:
		self.history.forget_channel(channel.id)
		self.heard(channel.id)

	async def on_thread_create(self, thread: discord.Thread) -> None:
		self.reader.know(thread)

	async def on_thread_update(self, _before: discord.Thread, after: discord.Thread) -> None:
		self.reader.know(after)

	async def on_thread_remove(self, thread: discord.Thread) -> None:
		thread.me = None

	async def on_raw_thread_delete(self, payload: discord.RawThreadDeleteEvent) -> None:
		self.history.forget_channel(payload.thread_id)
		self.heard(payload.thread_id)

	def read_again(self) -> None:
		if self.reading:
			self.reading.cancel()
		self.reading = asyncio.create_task(self.catch_up())

	async def catch_up(self) -> None:
		await self.reader.read_all()
		# Those whose news Discord refused are not heard by the reader
		held, self.held = self.held, set[int]()
		for room in held:
			self.heard(room)

	def keep_private(self, channel: discord.DMChannel, author: discord.User | discord.Member) -> bool:
		""" Whether a private message is to be kept: not that of someone blocked, which keeps the others from the bots too. """
		if self.user and author.id == self.user.id:
			return self.history.channel(channel.id) is not None
		people, key = self.kept.now.people, str(author.id)
		if author.bot or (key in people and people[key].blocked):
			return False

		if key not in people:
			people[key] = Person(author.display_name, author.name)
			self.kept.save()
		self.history.allow(Recipient(author.id, author.name))
		self.history.know(Channel(channel.id, "", 0, author.name, "dm", author.id))
		return True

	# What the hub asks
	async def person(self, user: int) -> Person:
		""" Someone who shares a server with the bot, or wrote to it, bots too, as the settings keep them, added there when new.

		Raises:
			RefusedError: The bot shares no server with them, or they are itself.
		"""
		people = self.kept.now.people
		if known := people.get(str(user)):
			return known
		found = audience.shared(self, user)
		if not found or found == self.user:
			raise RefusedError("Nobody of the bot's servers has this id.")
		people[str(user)] = Person(found.display_name, found.name, bot=found.bot)
		self.kept.save()
		return people[str(user)]

	async def anyone(self, user: int) -> Person:
		""" Anyone of Discord, bots too, whom the user blocks before they share a server with the bot. """
		found = audience.shared(self, user) or await self.fetch_user(user)
		self.kept.now.people[str(user)] = person = Person(found.display_name, found.name, bot=found.bot)
		return person

	def find(self, words: str) -> list[discord.Member]:
		""" The members of the servers whose name holds `words`, or whose id it is, other bots included. """
		words = words.strip().removeprefix("@").casefold()
		members = (member for guild in self.guilds for member in guild.members if member != self.user)
		found = {
			member.id: member for member in members
			if words and (words == str(member.id) or words in f"{member.display_name}\n{member.name}".casefold())
		}
		return sorted(found.values(), key=lambda each: each.display_name.casefold())[:FOUND]

	async def private(self, user: int) -> Channel:
		""" The private conversation with someone, opened when there was none, which tells them nothing. """
		person = await self.person(user)
		if person.bot:
			raise RefusedError("Discord lets no bot write to another in private.")
		self.history.allow(Recipient(user, person.username))
		if not (known := self.history.dm(user)):
			await self.reader.open_dm(Recipient(user, person.username))
			known = self.history.dm(user)
		if not known:
			raise RefusedError("Discord does not open a private conversation with them.")
		return known

	def writable(self, room: Channel) -> bool:
		""" Whether the bot may write in a channel: a forum takes posts alone. """
		if not room.guild_id:
			return True
		channel = self.get_channel(room.id)
		if not isinstance(channel, discord.TextChannel | discord.VoiceChannel | discord.Thread) or not channel.guild.me:
			return False
		allowed = channel.permissions_for(channel.guild.me)
		writes = allowed.send_messages_in_threads if isinstance(channel, discord.Thread) else allowed.send_messages
		return allowed.view_channel and writes

	def readable(self, room: Channel) -> bool:
		""" Whether the bot may still read a channel, a thread as the channel it belongs to, which alone is known once archived. """
		if not room.guild_id:
			return True
		channel = self.get_channel(room.id)
		holder = channel if isinstance(channel, discord.abc.GuildChannel) else self.get_channel(room.parent)
		if not isinstance(holder, discord.abc.GuildChannel) or not may_read(holder):
			return False
		joined = isinstance(channel, discord.Thread) and channel.me is not None
		return room.kind != "private_thread" or joined or holder.permissions_for(holder.guild.me).manage_threads

	def roles(self, room: Channel) -> set[int]:
		""" The roles of the bot in the server of a channel, but the one everybody has. """
		guild = self.get_guild(room.guild_id)
		return {role.id for role in guild.me.roles if not role.is_default()} if guild and guild.me else set()

	async def write(
		self, room: Channel, text: str, reply_to: int, files: Sequence[tuple[str, bytes]], ping: Sequence[int] = (),
	) -> Message:
		""" Sends a message, which notifies those in `ping` alone, and who it answers. """
		place = self.get_partial_messageable(room.id, guild_id=room.guild_id or None)
		attached = [discord.File(BytesIO(data), filename=name) for name, data in files]
		pinged = [discord.Object(user) for user in ping]
		mentions = discord.AllowedMentions(everyone=False, roles=False, users=pinged, replied_user=True)
		if reply_to:
			answered = discord.MessageReference(message_id=reply_to, channel_id=room.id, fail_if_not_exists=False)
			sent = await place.send(text, files=attached, allowed_mentions=mentions, reference=answered)
		else:
			sent = await place.send(text, files=attached, allowed_mentions=mentions)
		return self.known([sent], sent.id)

	async def edit(self, message: Message, text: str) -> Message:
		""" Changes the text of a message of the bot. """
		if not self.user or message.author != self.user.id:
			raise RefusedError("The bot did not write this message.")
		partial = self.get_partial_messageable(message.channel).get_partial_message(message.id)
		return self.known([await partial.edit(content=text)], message.id)

	def known(self, messages: Sequence[discord.Message], message: int) -> Message:
		self.reader.keep(messages)
		if found := self.history.message(message):
			return found
		raise RefusedError("The message was sent, but its channel is gone.")

	async def attachment(self, message: Message, attachment: int) -> bytes:
		""" The content of a file of a message, read from Discord as the links kept have expired. """
		found = await self.get_partial_messageable(message.channel).fetch_message(message.id)
		for attached in found.attachments:
			if attached.id == attachment:
				return await attached.read()
		raise RefusedError("The message has lost this file.")

	async def audience(self, room: Channel) -> Members:
		if recipient := None if room.guild_id else self.history.recipient(room.parent):
			return audience.of_private(self, recipient)
		return await audience.of_channel(self, room)

	async def avatar(self, user: int) -> Content:
		return await audience.avatar(self, user)


# Functions
async def refusal_of(bot: ServerBot, token: str) -> str:
	""" Keeps the bot connected, `discord.py` connecting again when the network drops, and returns why it cannot be,
	empty when Discord was only out of reach. """
	try:
		await bot.start(token)
	except discord.PrivilegedIntentsRequired:
		return "intents"
	except discord.LoginFailure, discord.ConnectionClosed:
		return "refused"
	except (discord.HTTPException, discord.GatewayNotFound, aiohttp.ClientError, OSError) as error:
		LOG.warning("Discord cannot be reached: %s", type(error).__name__)
	return ""


ERRORS: tuple[type[Exception], ...] = (discord.HTTPException, aiohttp.ClientError, OSError)
""" What a call to Discord may raise. """

