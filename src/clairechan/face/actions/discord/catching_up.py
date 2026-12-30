""" Reads into the history what the bot did not see said: the past of the channels, and what happened while it was away. """
# Imports
import contextlib
import logging
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Sequence

import aiohttp
import discord

from clairechan.face.actions.discord.history import DM, Attached, Channel, History, Message, Recipient

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
PAGE: int = 100
""" Messages Discord gives at once, and how many of the last ones known are read again for what changed while the bot was away. """
type Room = discord.TextChannel | discord.VoiceChannel | discord.StageChannel | discord.Thread | discord.DMChannel
""" What holds messages. """
type Named = discord.abc.GuildChannel | discord.Thread


# Classes
class Reader:
	def __init__(self, client: discord.Client, history: History, caught_up: Callable[[Room], None]) -> None:
		""" Reads nothing yet.

		Args:
			caught_up: What takes each channel once what was said there during an absence is read.
		"""
		self.client = client
		self.history = history
		self.caught_up = caught_up
		self.live: set[int] = set()
		""" The channels read up to now, whose next message follows the last one kept. """
		self.gone: set[int] = set()
		""" The messages deleted since the bot started, which a page read just before would bring back. """

	def know(self, channel: Named) -> None:
		if isinstance(channel, discord.CategoryChannel):
			return
		parent = channel.parent_id if isinstance(channel, discord.Thread) else 0
		self.history.know(Channel(channel.id, channel.guild.name, channel.guild.id, channel.name, channel.type.name, parent))

	def keep(self, messages: Sequence[discord.Message]) -> None:
		self.history.keep(kept(message) for message in messages if message.id not in self.gone)

	def forget(self, messages: set[int]) -> None:
		self.gone |= messages
		self.history.forget(messages)

	async def read_all(self) -> None:
		""" Reads what was said while the bot was away, everywhere first, then the past it never read. """
		self.live.clear()
		rooms = [room async for room in self.rooms()]
		for room in rooms:
			async with skipping(f"The news of the Discord channel {room.id}"):
				await self.read_news(room)
				self.caught_up(room)
		for room in rooms:
			async with skipping(f"The past of the Discord channel {room.id}"):
				await self.read_past(room)

	async def rooms(self) -> AsyncIterator[Room]:
		""" Every place the bot may read, after noting the channels that appeared or went. """
		for recipient in self.history.recipients():
			async with skipping(f"The private conversation with the Discord user {recipient.id}"):
				yield await self.open_dm(recipient)

		for guild in self.client.guilds:
			if not guild.unavailable:
				self.know_all(guild)
				readable = [channel for channel in guild.channels if may_read(channel)]
				for channel in readable:
					if isinstance(channel, discord.TextChannel | discord.VoiceChannel | discord.StageChannel):
						yield channel
				async for thread in self.threads(guild, readable):
					yield thread

	def know_all(self, guild: discord.Guild) -> None:
		for channel in guild.channels:
			self.know(channel)
		for known in self.history.channels():
			if known.guild_id == guild.id and not guild.get_channel(known.id):
				self.history.forget_channel(known.id)

	async def threads(self, guild: discord.Guild, readable: Sequence[discord.abc.GuildChannel]) -> AsyncIterator[discord.Thread]:
		""" The threads of a server, the archived ones only when something was said there since. """
		found: set[int] = set()
		for thread in guild.threads:
			found.add(thread.id)
			self.know(thread)
			yield thread

		for channel in readable:
			if isinstance(channel, discord.TextChannel | discord.ForumChannel):
				async with skipping(f"The archived threads of the Discord channel {channel.id}"):
					async for thread in archived(channel):
						found.add(thread.id)
						self.know(thread)
						if self.has_news(thread):
							yield thread
		await self.forget_threads(guild, found)

	def has_news(self, thread: discord.Thread) -> bool:
		known = self.history.channel(thread.id)
		return not known or not known.complete or (thread.last_message_id or 0) > known.newest

	async def forget_threads(self, guild: discord.Guild, found: set[int]) -> None:
		""" Drops the threads deleted while the bot was away, `found` being those listed. """
		for known in self.history.threads(guild.id):
			if known.id not in found:
				# An archived private thread is listed only to who manages the threads, so that one unlisted may still be there
				try:
					await self.client.fetch_channel(known.id)
				except discord.NotFound:
					self.history.forget_channel(known.id)
				except discord.HTTPException as error:
					LOG.info("The Discord thread %s cannot be read: %s", known.id, error.status)

	async def read_news(self, room: Room) -> None:
		""" Reads again the last messages known, for those changed or deleted, then what follows them. """
		known = self.history.channel(room.id)
		if not known:
			return
		# A channel that was empty is complete without a newest message: all it holds now is news
		if known.newest or known.complete:
			recent = [message async for message in room.history(limit=PAGE, before=discord.Object(known.newest + 1))]
			first = recent[-1].id if len(recent) == PAGE else 0
			self.history.forget_missing(room.id, first, known.newest, (message.id for message in recent))
			self.keep(recent)
			async for page in pages(room.history(limit=None, after=discord.Object(known.newest), oldest_first=True)):
				self.keep(page)
				self.history.read_to(room.id, newest=page[-1].id)
		else:
			await self.read_past(room, limit=PAGE)
		self.live.add(room.id)

	async def read_past(self, room: Room, limit: int | None = None) -> None:
		""" Reads the messages before the first one known, down to the first of the channel without a `limit`. """
		known = self.history.channel(room.id)
		if not known or known.complete:
			return
		read = 0
		async for page in pages(room.history(limit=limit, before=discord.Object(known.oldest) if known.oldest else None)):
			self.keep(page)
			self.history.read_to(room.id, newest=page[0].id, oldest=page[-1].id)
			read += len(page)
		self.history.read_to(room.id, complete=limit is None or read < limit)

	async def open_dm(self, recipient: Recipient) -> discord.DMChannel:
		""" The private conversation with an allowed recipient, kept from then on. Opening one tells them nothing. """
		channel = await (self.client.get_user(recipient.id) or await self.client.fetch_user(recipient.id)).create_dm()
		self.history.know(Channel(channel.id, "", 0, recipient.name, DM, recipient.id))
		return channel

	async def read_whole(self, room: Room) -> None:
		async with skipping(f"The Discord channel {room.id}"):
			await self.read_news(room)
			await self.read_past(room)


# Functions
@contextlib.asynccontextmanager
async def skipping(what: str) -> AsyncGenerator[None]:
	""" Goes on with the next channel when Discord refuses this one or goes away, the next catching up reading it. """
	try:
		yield
	except (discord.HTTPException, aiohttp.ClientError, OSError) as error:
		LOG.warning("%s cannot be read: %s", what, type(error).__name__)


def may_read(channel: discord.abc.GuildChannel) -> bool:
	permissions = channel.permissions_for(channel.guild.me)
	return permissions.view_channel and permissions.read_message_history


async def archived(channel: discord.TextChannel | discord.ForumChannel) -> AsyncIterator[discord.Thread]:
	async for thread in channel.archived_threads(limit=None):
		yield thread
	if isinstance(channel, discord.TextChannel) and channel.permissions_for(channel.guild.me).manage_threads:
		async for thread in channel.archived_threads(private=True, limit=None):
			yield thread


async def pages(messages: AsyncIterator[discord.Message]) -> AsyncIterator[list[discord.Message]]:
	page: list[discord.Message] = []
	async for message in messages:
		page.append(message)
		if len(page) == PAGE:
			yield page
			page = []
	if page:
		yield page


def kept(message: discord.Message) -> Message:
	""" A message as the history keeps it, its text with those of its embeds and of the message it forwards. """
	embeds = (part for embed in message.embeds for part in (embed.title, embed.description))
	forwarded = (snapshot.content for snapshot in message.message_snapshots)
	return Message(
		id=message.id, channel=message.channel.id, author=message.author.id, name=message.author.display_name, bot=message.author.bot,
		text="\n".join(filter(None, [message.system_content, *forwarded, *embeds])),
		edited=message.edited_at.timestamp() if message.edited_at else 0.0,
		reply_to=(message.reference.message_id or 0) if message.reference else 0,
		attachments=tuple(
			Attached(attached.id, attached.filename, attached.size, attached.content_type or "") for attached in message.attachments
		),
	)

