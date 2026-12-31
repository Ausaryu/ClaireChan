""" When she answers in a post of a forum, and what becomes of her answer.

Each post is followed by one task, which gives the whole post to a session of its own at each turn.
`claude_code/isolated.py` keeps that session away from this PC. In a server where the user has her act, a turn that is theirs alone
runs in `claude_code/acting.py` instead, and `orders.py` asks them what others want. All of it runs on the loop of the bot.
"""
# Imports
import asyncio
import json
import logging
import re
from collections.abc import Sequence
from functools import partial

import aiohttp
import discord
import msgspec

from clairechan.claude_code import acting, isolated, stream
from clairechan.config import Config
from clairechan.conversations.accounts import Pool
from clairechan.conversations.permission import mask_text
from clairechan.face.actions.discord.catching_up import Reader
from clairechan.face.actions.discord.forum import links, on_discord, orders, settings, wording
from clairechan.face.actions.discord.forum.on_discord import Stage
from clairechan.face.actions.discord.forum.posts import Post, Posts
from clairechan.face.actions.discord.forum.settings import Guild, Mode
from clairechan.face.actions.discord.forum.wording import Kind
from clairechan.face.actions.discord.history import History, Message
from clairechan.face.actions.discord.sent_files import read_files
from clairechan.face.actions.discord.service import SERVICE, RefusedError
from clairechan.i18n import tr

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
TOLD_CHARS: int = 200
""" The most of an action a notification shows, the log having it whole. """
READ: int = 1000
""" The most messages of a post taken from the history. """
type Files = list[tuple[str, bytes]]
""" The names and the contents of the files of an answer. """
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
		self.desk = orders.Desk()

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
				with SERVICE.doing(room.id, "writes"):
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
				return not await self.spoken[post].wait()
		except TimeoutError:
			return True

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
			messages = [message for message in latest if not summary or message.id >= summary.id]
			turns = post.turns + 1 if all(message.bot for message in latest if message.id >= unread[0].id) else 0
			post = Post(latest[-1].id, turns, summary.id if summary else 0)
			if guild.acts and orders.is_from(await self.owner(calls), room.guild.me.id, calls, latest):
				text, files = await self.for_owner(room, guild, calls, wording.prompt(room.name, messages, pages))
			else:
				text, files = await self.for_others(room, guild, calls, messages, pages)
			found = wording.read(text)
			self.posts.keep(room.id, post)
			# The user may have taken the forum away meanwhile
			if found.kind is not Kind.SILENCE and (found.text or files) and settings.of_forum(room.parent_id):
				said = True
				closing = any(not message.bot for message in calls)
				await self.say(room, post, found, (calls or unread)[-1].id, files, closing=closing)
		except (discord.HTTPException, aiohttp.ClientError, OSError, ValueError, isolated.NotIsolatedError) as error:
			LOG.warning("No answer in the Discord post %s: %r", room.id, error)
			self.posts.keep(room.id, msgspec.structs.replace(post, read=max(post.read, unread[-1].id)))
		finally:
			if not said:
				self.posts.uncount(guild.id, place)

	def linked(self, messages: list[Message]) -> list[str]:
		""" The links of messages and of those they answer. """
		answered = [self.history.message(message.reply_to) for message in messages]
		return links.written_in(message.text for message in [*answered, *messages] if message)

	async def owner(self, calls: list[Message]) -> int:
		return await orders.owner(self.reader.client) if calls else 0

	async def for_owner(self, room: discord.Thread, guild: Guild, calls: list[Message], given: str) -> tuple[str, Files]:
		""" The answer of a session that acts on this PC, whose prompt holds the words of the owner alone. """
		account = Pool.load().choose(guild.account, engines=("claude",))
		async with self.turns:
			answer = await acting.answer(
				self.told(room, given=wording.OWNER_GIVEN, means=wording.OWNER_MEANS), wording.owner_prompt(calls), given,
				partial(self.used, room), model=guild.model, effort=guild.effort, config=account.config, token=account.token,
			)
		text, asked = orders.taken(answer)
		text = mask_text(wording.without_addresses(text, given))
		try:
			return text, await self.files(room, [order.what for order in asked if order.kind == orders.FILE])
		except RefusedError as error:
			return f"{text}\n\n{error}".strip(), []

	async def for_others(
		self, room: discord.Thread, guild: Guild, calls: list[Message], messages: list[Message], pages: list[dict[str, str]],
	) -> tuple[str, Files]:
		""" The answer of a session without a tool, after what it asks of this PC was allowed there and done. """
		given = wording.prompt(room.name, messages, pages)
		callers = [message for message in calls if not message.bot] if guild.acts else []
		means = f"{wording.MEANS}\n{wording.ASKING.format(shell=orders.SHELL_NAME)}" if callers else wording.MEANS
		answer = wording.without_addresses(await self.ask(room, guild, given, means), given)
		text, asked = orders.taken(answer) if callers else (answer, [])
		if not asked:
			return text, []

		order = asked[0]
		refused = tr("The owner of this PC did not allow it.", "Le propriétaire de ce PC ne l'a pas autorisé.")
		if not await self.desk.agreed(room, callers, order) or not settings.acts(room.parent_id):
			LOG.info("Refused to the Discord post %s: %s", room.id, mask_text(order.what))
			return refused, []
		if order.kind == orders.FILE:
			try:
				return text, await self.files(room, [order.what])
			except RefusedError as error:
				# Its reason would tell whether the file is there
				LOG.info("Not sent to the Discord post %s: %s", room.id, error)
				return refused, []
		self.acted(room, orders.SHELL_NAME, order.what)
		done = {"command": order.what, "output": await orders.run(order.what)}
		answer = await self.ask(room, guild, wording.prompt(room.name, messages, pages, done), means)
		return mask_text(orders.taken(wording.without_addresses(answer, given))[0]), []

	async def files(self, room: discord.Thread, paths: list[str]) -> Files:
		""" The files to post, none of which may hold a secret.

		Raises:
			RefusedError: One may, or cannot be read.
		"""
		found = await asyncio.to_thread(read_files, paths)
		for path in paths:
			self.acted(room, orders.FILE, path)
		return found

	def used(self, room: discord.Thread, call: stream.Used) -> None:
		self.acted(room, call.tool, json.dumps(call.input, ensure_ascii=False))

	def acted(self, room: discord.Thread, tool: str, given: str) -> None:
		""" Notes what is done on this PC for a post, and tells the user there. """
		done = f"{tool}: {mask_text(given)}"
		LOG.info("Done for the Discord post %s: %s", room.id, done)
		SERVICE.acted.emit(tr(f"Claire, for the post {room.name}", f"Claire, pour le post {room.name}"), done[:TOLD_CHARS])

	def told(self, room: discord.Thread, *, given: str = wording.GIVEN, means: str = wording.MEANS) -> str:
		me = room.guild.me
		roles = [role.id for role in me.roles if not role.is_default()]
		return wording.system_prompt(
			Config.load().name, me.display_name, me.id, roles, settings.local_prompt(), given=given, means=means,
		)

	async def ask(self, room: discord.Thread, guild: Guild, given: str, means: str) -> str:
		account = Pool.load().choose(guild.account, engines=("claude",))
		async with self.turns:
			return await isolated.answer(
				self.told(room, means=means), given, model=guild.model, effort=guild.effort, config=account.config, token=account.token
			)

	async def say(
		self, room: discord.Thread, post: Post, answer: wording.Answer, to: int, files: Sequence[tuple[str, bytes]], *, closing: bool,
	) -> None:
		""" Posts an answer. It closes the post when the session says so and a human called her, never on the word of a bot. """
		sent = await on_discord.reply(room, answer.text, to, files)
		self.reader.keep(sent)
		if closing and answer.kind is not Kind.ANSWER:
			self.posts.keep(room.id, msgspec.structs.replace(post, summary=sent[0].id))
			await on_discord.pin(sent[0])
			await on_discord.tag(room, Stage.DECIDED if answer.kind is Kind.DECIDED else Stage.DROPPED)
		else:
			await on_discord.tag(room, Stage.IN_PROGRESS)

