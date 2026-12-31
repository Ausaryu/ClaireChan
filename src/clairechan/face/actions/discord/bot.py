""" Her bot on Discord, which keeps the history up to date and does what the tools ask, all on the loop of `service.py`.

It answers by itself only in the forums the user added (`forum/`), registers no command and takes no interaction nor reaction,
as the application may be shared with another bot of the user, whose events it gets too.
Only this module and those it loads load `discord.py`, which an install may lack.
"""
# Imports
import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from io import BytesIO
from typing import override

import aiohttp
import discord

from clairechan.discord_bot import audience
from clairechan.discord_bot.catching_up import Reader
from clairechan.discord_bot.history import Channel, History, Message, Recipient
from clairechan.discord_bot.refusals import RefusedError
from clairechan.face.actions.discord import posting
from clairechan.face.actions.discord.forum import on_discord, settings
from clairechan.face.actions.discord.forum.agent import Agent
from clairechan.face.actions.discord.recording import Transcriptions
from clairechan.face.actions.discord.service import SERVICE, State, unanswered
from clairechan.hub_protocol.discord import Content, Members
from clairechan.i18n import tr

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")


# Classes
@dataclass(frozen=True)
class Present:
	""" A member of a server who is not offline. """
	guild: str
	id: int
	name: str
	username: str
	bot: bool
	status: str
	activities: tuple[str, ...]
	voice: str
	""" The voice channel they are in, empty for none. """


@dataclass(frozen=True)
class Person:
	""" Someone who shares a server with the bot. """
	id: int
	name: str
	username: str


class Bot(discord.Client):
	def __init__(self, history: History, told: Callable[[State], None]) -> None:
		""" Starts nothing yet.

		Args:
			told: What takes each new state of the bot.
		"""
		intents = discord.Intents(
			guilds=True, members=True, presences=True, voice_states=True, guild_messages=True, dm_messages=True, message_content=True,
		)
		super().__init__(intents=intents, max_messages=None, allowed_mentions=discord.AllowedMentions.none())
		self.history = history
		self.told = told
		self.online = False
		self.reading: asyncio.Task[None] | None = None
		""" The catching up, None before the first one. """
		self.tasks: set[asyncio.Task[None]] = set()
		""" The readings of the private conversations opened since, which asyncio drops unless something holds them. """
		self.reader = Reader(self, history, lambda room: self.agent.heard(room, live=False))
		self.agent = Agent(self.reader, history)
		self.transcriptions = Transcriptions(self)

	@override
	async def close(self) -> None:
		self.agent.close()
		for task in [self.reading, *self.tasks]:
			if task:
				task.cancel()
		await self.transcriptions.close()
		await super().close()

	async def run_until_refused(self, token: str) -> State:
		""" Stays connected, `discord.py` connecting again when the network drops, and returns why it stopped. """
		try:
			await self.start(token)
		except discord.PrivilegedIntentsRequired:
			return State.NO_INTENTS
		except discord.LoginFailure, discord.ConnectionClosed:
			return State.REFUSED
		except (discord.HTTPException, discord.GatewayNotFound, aiohttp.ClientError, OSError) as error:
			LOG.warning("Discord cannot be reached: %s", type(error).__name__)
		return State.OFFLINE

	async def answer[T](self, job: Callable[[Bot], Awaitable[T]]) -> T:
		""" What a tool asks, a refusal of Discord told as such.

		Raises:
			RefusedError: Discord refused, or did not answer.
		"""
		try:
			return await job(self)
		except discord.HTTPException as error:
			raise RefusedError(tr(
				f"Discord refused with the status {error.status}: {error.text}",
				f"Discord a refusé avec le statut {error.status} : {error.text}",
			)) from error
		except (aiohttp.ClientError, OSError) as error:
			raise RefusedError(unanswered()) from error

	async def on_connect(self) -> None:
		# A new session, unlike a resumed one, does not give the messages it missed
		self.reader.live.clear()

	async def on_ready(self) -> None:
		self.online = True
		self.read_again()
		self.transcriptions.resume()
		await SERVICE.deliver()

	async def on_resumed(self) -> None:
		self.online = True
		self.told(State.CATCHING_UP if self.reading and not self.reading.done() else State.CONNECTED)

	async def on_disconnect(self) -> None:
		self.online = False
		self.told(State.OFFLINE)

	async def on_guild_join(self, _guild: discord.Guild) -> None:
		self.read_again()

	async def on_guild_update(self, _before: discord.Guild, after: discord.Guild) -> None:
		self.history.rename_guild(after.id, after.name)

	async def on_guild_available(self, _guild: discord.Guild) -> None:
		self.read_again()

	async def on_message(self, message: discord.Message) -> None:
		if isinstance(message.channel, discord.abc.GuildChannel | discord.Thread) and not self.history.channel(message.channel.id):
			self.reader.know(message.channel)
		self.reader.keep([message])
		if message.channel.id in self.reader.live:
			self.history.read_to(message.channel.id, newest=message.id)
		self.agent.written(message.channel.id, message.author.id)
		self.agent.heard(message.channel, live=True)

	async def on_raw_message_edit(self, payload: discord.RawMessageUpdateEvent) -> None:
		self.reader.keep([payload.message])
		self.agent.written(payload.channel_id, payload.message.author.id)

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

	async def on_thread_create(self, thread: discord.Thread) -> None:
		self.reader.know(thread)

	async def on_thread_update(self, _before: discord.Thread, after: discord.Thread) -> None:
		self.reader.know(after)

	async def on_raw_thread_delete(self, payload: discord.RawThreadDeleteEvent) -> None:
		self.history.forget_channel(payload.thread_id)

	def read_again(self) -> None:
		if self.reading:
			self.reading.cancel()
		self.reading = asyncio.create_task(self.catch_up())

	async def catch_up(self) -> None:
		""" Reads what was said while the bot was away, everywhere first, then the past it never read. """
		self.told(State.CATCHING_UP)
		await self.reader.read_all()
		if self.online:
			self.told(State.CONNECTED)

	async def allow(self, user: int, username: str) -> Recipient:
		""" Adds to the recipients the person with this exact id and username, and reads their private conversation. """
		person = next((person for person in self.people() if person.id == user), None)
		if not person or person.username.lower() != username.lower():
			raise RefusedError(tr(
				"No member of the bot's servers has both this id and this username.",
				"Aucun membre des serveurs du bot n'a à la fois cet identifiant et ce pseudo.",
			))
		recipient = Recipient(person.id, person.username)
		self.history.allow(recipient)
		room = await self.reader.open_dm(recipient)
		reading = asyncio.create_task(self.reader.read_whole(room))
		self.tasks.add(reading)
		reading.add_done_callback(self.tasks.discard)
		return recipient

	def people(self) -> list[Person]:
		return [
			Person(user.id, user.display_name, user.name)
			for user in {member.id: member for guild in self.guilds for member in guild.members if not member.bot}.values()
		]

	async def candidates(self, name: str) -> list[Person]:
		""" Who has `name` in their name or their username. """
		return [person for person in self.people() if name.lower() in f"{person.name}\n{person.username}".lower()]

	async def present(self) -> list[Present]:
		return [
			Present(
				guild=guild.name, id=member.id, name=member.display_name, username=member.name, bot=member.bot,
				status=member.status.name,
				activities=tuple(activity.name for activity in member.activities if activity.name),
				voice=member.voice.channel.name if member.voice and member.voice.channel else "",
			) for guild in self.guilds for member in guild.members if member.status is not discord.Status.offline
		]

	async def audience(self, room: Channel) -> Members:
		""" Who can read a channel, or the two of a private conversation. """
		if recipient := None if room.guild_id else self.history.recipient(room.parent):
			return audience.of_private(self, recipient)
		return await audience.of_channel(self, room)

	async def avatar(self, user: int) -> Content:
		return await audience.avatar(self, user)

	async def forum(self, link: str) -> tuple[settings.Guild, settings.Forum]:
		return await on_discord.forum_at(self, link)

	async def write(self, channel: Channel, text: str, reply_to: int, files: Sequence[tuple[str, bytes]]) -> int:
		""" Sends a message that notifies nobody but by being there, and returns its id. """
		room = self.get_partial_messageable(channel.id, guild_id=channel.guild_id or None)
		attached = [discord.File(BytesIO(data), filename=name) for name, data in files]
		reference = discord.MessageReference(message_id=reply_to, channel_id=channel.id)
		sent = await (room.send(text, files=attached, reference=reference) if reply_to else room.send(text, files=attached))
		self.reader.keep([sent])
		return sent.id

	async def tags(self, forum: Channel) -> str:
		""" What a session is told of the tags of a forum. """
		return posting.told(posting.forum_of(self, forum))

	async def check_tag(self, forum: Channel, tag: str) -> None:
		""" Refuses a tag the forum does not have, from what the bot holds: her face waits for it before the user is asked. """
		posting.chosen(posting.forum_of(self, forum), tag)

	async def create_post(self, forum: Channel, title: str, text: str, tag: str, files: Sequence[tuple[str, bytes]]) -> int:
		""" Creates a post that notifies nobody but by being there, and returns its id. """
		thread, message = await posting.create(posting.forum_of(self, forum), title, text, tag, files)
		self.reader.know(thread)
		self.reader.keep([message])
		return thread.id

	async def attachment(self, message: Message, attachment: int, *, read: bool) -> tuple[str, bytes]:
		""" A link that works to a file of a message, as those read before have expired, and its content when asked. """
		found = await self.get_partial_messageable(message.channel).fetch_message(message.id)
		for attached in found.attachments:
			if attached.id == attachment:
				return attached.url, await attached.read() if read else b""
		raise RefusedError(tr("The message has lost this attachment.", "Le message n'a plus cette pièce jointe."))

