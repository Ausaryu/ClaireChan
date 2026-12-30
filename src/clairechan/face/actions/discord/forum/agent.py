""" When she answers in a post of a forum, and what becomes of her answer.

Each post is followed by one task, which gives the whole post to a session of its own at each turn.
`claude_code/isolated.py` keeps that session away from this PC. All of it runs on the loop of the bot.
"""
# Imports
import asyncio
import logging
import re

import aiohttp
import discord
import msgspec

from clairechan.claude_code import isolated
from clairechan.conversations.accounts import Pool
from clairechan.face.actions.discord.catching_up import Reader
from clairechan.face.actions.discord.forum import links, on_discord, settings, wording
from clairechan.face.actions.discord.forum.on_discord import Stage
from clairechan.face.actions.discord.forum.posts import Post, Posts
from clairechan.face.actions.discord.forum.settings import Guild, Mode
from clairechan.face.actions.discord.forum.wording import Kind
from clairechan.face.actions.discord.history import History, Message

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
CALM_S: float = 30.0
""" How long nobody writes in a post before she reads it by herself. """
CALLED_S: float = 24 * 3600.0
""" How old a message that calls her may be for her to answer it. """
BOT_TURNS: int = 3
""" Her turns in a row while only bots write. """
AT_ONCE: int = 2
""" The sessions that run together. """
READ: int = 1000
""" The most messages of a post taken from the history. """
CALL: re.Pattern[str] = re.compile(r"<@(?P<role>&?)!?(?P<id>\d+)>|@(?:everyone|here)\b")


# Classes
class Agent:
	def __init__(self, reader: Reader, history: History) -> None:
		self.reader = reader
		self.history = history
		self.posts = Posts()
		self.following: dict[int, asyncio.Task[None]] = {}
		""" The posts with something to read. """
		self.spoken: dict[int, asyncio.Event] = {}
		""" Set when someone writes in one of them. """
		self.live: set[int] = set()
		""" Those of them where someone wrote while the bot was there, as she never enters by herself a talk she missed. """
		self.turns = asyncio.Semaphore(AT_ONCE)

	def close(self) -> None:
		for task in self.following.values():
			task.cancel()

	def heard(self, room: discord.abc.Messageable, *, live: bool) -> None:
		""" Something was written in a channel, or was found there after an absence when not `live`. """
		if not isinstance(room, discord.Thread) or not settings.of_forum(room.parent_id):
			return
		if live:
			self.live.add(room.id)
		self.spoken.setdefault(room.id, asyncio.Event()).set()
		if room.id not in self.following:
			self.following[room.id] = asyncio.create_task(self.follow(room))

	async def follow(self, room: discord.Thread) -> None:
		""" Takes turns in a post until all of it is read. """
		try:
			if room.id not in self.reader.live:
				# A new post, or an archived one that wakes up
				await self.reader.read_whole(room)
			while room.id in self.reader.live and (place := settings.of_forum(room.parent_id)):
				guild, forum = place
				if not (unread := self.unread(room, forum.since)):
					break
				await self.advance(room, guild, unread)
		finally:
			# With no wait since the last look, so that no message comes between the two
			del self.following[room.id], self.spoken[room.id]
			self.live.discard(room.id)

	def unread(self, room: discord.Thread, since: int) -> list[Message]:
		after = max(self.posts.post(room.id).read, since)
		found = self.history.latest(room.id, READ)
		return [message for message in found if message.id > after and message.author != room.guild.me.id]

	async def advance(self, room: discord.Thread, guild: Guild, unread: list[Message]) -> None:
		""" Answers what was not read, marks it read without a word, or waits for a better time to look at it again. """
		calls = [message for message in unread if self.calls(room, message)]
		post = self.posts.post(room.id)
		turns = post.turns if all(message.bot for message in unread) else 0
		chosen = bool(calls) or (guild.mode is Mode.ACTIVE and room.id in self.live)
		skipped = msgspec.structs.replace(post, read=unread[-1].id, turns=turns)
		if guild.mode is Mode.OFF or not chosen or turns >= BOT_TURNS:
			self.posts.keep(room.id, skipped)
		elif calls or await self.calm(room.id):
			if not (wait_s := self.posts.wait_s(guild.id, guild.hourly)):
				await self.answer(room, guild, unread, calls)
			elif calls:
				LOG.info("The Discord server %s had its %s replies of the hour", guild.id, guild.hourly)
				await asyncio.sleep(wait_s)
			else:
				self.posts.keep(room.id, skipped)

	async def calm(self, post: int) -> bool:
		self.spoken[post].clear()
		try:
			async with asyncio.timeout(CALM_S):
				await self.spoken[post].wait()
		except TimeoutError:
			return True
		return False

	def calls(self, room: discord.Thread, message: Message) -> bool:
		""" Whether a recent message speaks to her: it mentions her, one of her roles or everyone, or answers her. """
		if message.id < settings.id_at(discord.utils.utcnow().timestamp() - CALLED_S):
			return False
		me = room.guild.me
		roles = {role.id for role in me.roles}
		answered = self.history.message(message.reply_to)
		return bool(answered and answered.author == me.id) or any(
			not found["id"] or int(found["id"]) in (roles if found["role"] else {me.id}) for found in CALL.finditer(message.text)
		)

	async def answer(self, room: discord.Thread, guild: Guild, unread: list[Message], calls: list[Message]) -> None:
		""" One turn of the session of a post, whose failure leaves the messages read rather than trying without end. """
		place = self.posts.count(guild.id)
		post = self.posts.post(room.id)
		said = False
		try:
			await self.reader.read_past(room)
			latest = self.history.latest(room.id, READ)
			summary = self.history.message(post.summary)
			pages = await links.opened(self.linked(calls or unread))
			given = wording.prompt(room.name, [message for message in latest if not summary or message.id >= summary.id], pages)
			turns = post.turns + 1 if all(message.bot for message in latest if message.id >= unread[0].id) else 0
			post = Post(latest[-1].id, turns, summary.id if summary else 0)
			found = wording.read(wording.without_addresses(await self.ask(room, guild, given), given))
			self.posts.keep(room.id, post)
			# The user may have taken the forum away meanwhile
			if found.kind is not Kind.SILENCE and found.text and settings.of_forum(room.parent_id):
				said = True
				await self.say(room, post, found, (calls or unread)[-1].id, closing=any(not message.bot for message in calls))
		except (discord.HTTPException, aiohttp.ClientError, OSError, isolated.NotIsolatedError) as error:
			LOG.warning("No answer in the Discord post %s: %r", room.id, error)
			self.posts.keep(room.id, msgspec.structs.replace(post, read=max(post.read, unread[-1].id)))
		finally:
			if not said:
				self.posts.uncount(guild.id, place)

	def linked(self, messages: list[Message]) -> list[str]:
		""" The links of messages and of those they answer. """
		answered = [self.history.message(message.reply_to) for message in messages]
		return links.written_in(message.text for message in [*answered, *messages] if message)

	async def ask(self, room: discord.Thread, guild: Guild, given: str) -> str:
		me = room.guild.me
		roles = [role.id for role in me.roles if not role.is_default()]
		account = Pool.load().choose(guild.account, engines=("claude",))
		async with self.turns:
			return await isolated.answer(
				wording.system_prompt(me.display_name, me.id, roles, settings.local_prompt()), given,
				model=guild.model, effort=guild.effort, config=account.config, token=account.token,
			)

	async def say(self, room: discord.Thread, post: Post, answer: wording.Answer, to: int, *, closing: bool) -> None:
		""" Posts an answer. It closes the post when the session says so and a human called her, never on the word of a bot. """
		sent = await on_discord.reply(room, answer.text, to)
		self.reader.keep(sent)
		if closing and answer.kind is not Kind.ANSWER:
			self.posts.keep(room.id, msgspec.structs.replace(post, summary=sent[0].id))
			await on_discord.pin(sent[0])
			await on_discord.tag(room, Stage.DECIDED if answer.kind is Kind.DECIDED else Stage.DROPPED)
		else:
			await on_discord.tag(room, Stage.IN_PROGRESS)

