""" When she answers in a post of a forum, and what becomes of her answer.

Each post is followed by one task, which gives what is new there to the conversation of the post, which the core holds
(`app/sessions/forum_posts.py`), and waits for its reply. What that conversation may do is not decided here, but by
`app/sessions/forum_turns.py`, which this module tells whose words it gives. All of it runs on the loop of the bot.
"""
# Imports
import asyncio
import logging
import re

import aiohttp
import discord
import msgspec

from clairechan.conversations.public_text import public
from clairechan.face.actions.discord.catching_up import Reader
from clairechan.face.actions.discord.forum import links, on_discord, rights, settings, wording
from clairechan.face.actions.discord.forum.on_discord import Stage
from clairechan.face.actions.discord.forum.posts import Post, Posts
from clairechan.face.actions.discord.forum.settings import Guild, Mode
from clairechan.face.actions.discord.forum.wording import Kind
from clairechan.face.actions.discord.history import History, Message
from clairechan.face.actions.discord.service import SERVICE
from clairechan.link import PEER, to_core, to_face

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
CALM_S: float = 30.0
""" How long nobody writes in a post before she reads it by herself. """
CALLED_S: float = 24 * 3600.0
""" How old a message that calls her may be for her to answer it. """
BOT_TURNS: int = 3
""" Her turns in a row while only bots write. """
TITLE_CHARS: int = 80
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
		self.answers: dict[int, asyncio.Future[bool]] = {}
		""" The posts whose conversation runs a turn, each told whether it said something once it ends. """
		self.owner = 0
		""" The owner of this PC on Discord, 0 until a call has her ask who it is. """

	def close(self) -> None:
		for task in self.following.values():
			task.cancel()

	def heard(self, room: discord.abc.Messageable, *, live: bool) -> None:
		""" Something was written in a channel, or was found there after an absence when not `live`. """
		if not isinstance(room, discord.Thread) or not settings.of_forum(room.parent_id):
			return
		if live:
			self.live.add(room.id)
		else:
			self.taint(room.id)
		self.spoken.setdefault(room.id, asyncio.Event()).set()
		if room.id not in self.following:
			self.following[room.id] = asyncio.create_task(self.follow(room))

	def written(self, post: int, author: int) -> None:
		""" Someone wrote or changed a message in a channel: a running turn of the owner is theirs no more when it is not them. """
		me = self.reader.client.user
		if author != self.owner and not (me and author == me.id):
			self.taint(post)

	def taint(self, post: int) -> None:
		if post in self.posts.kept.posts:
			PEER.send(to_core.ForumTaint(post=post))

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
		""" One turn of the conversation of a post, until its reply is posted.
		Its failure leaves the messages read rather than trying without end. """
		place = self.posts.count(guild.id)
		said = False
		try:
			await self.reader.read_past(room)
			self.owner = await rights.owner(self.reader.client) if calls else self.owner
			pages = await links.opened(self.linked(calls or unread))
			said = await self.give(room, guild, unread, calls, pages)
		except (discord.HTTPException, aiohttp.ClientError, OSError, ValueError) as error:
			LOG.warning("No answer in the Discord post %s: %r", room.id, error)
			post = self.posts.post(room.id)
			self.posts.keep(room.id, msgspec.structs.replace(post, read=max(post.read, unread[-1].id)))
		finally:
			self.answers.pop(room.id, None)
			if not said:
				self.posts.uncount(guild.id, place)

	def linked(self, messages: list[Message]) -> list[str]:
		""" The links of messages and of those they answer. """
		answered = [self.history.message(message.reply_to) for message in messages]
		return links.written_in(message.text for message in [*answered, *messages] if message)

	def give(
		self, room: discord.Thread, guild: Guild, unread: list[Message], calls: list[Message], pages: list[dict[str, str]],
	) -> asyncio.Future[bool]:
		""" Gives the conversation of a post what is new there, and returns what tells whether it said something.
		It waits for nothing, so that nobody writes between what decides whose turn it is and the turn. """
		before, latest, me = self.posts.post(room.id), self.history.latest(room.id, READ), room.guild.me
		owned = rights.is_from(self.owner, me.id, calls, latest)
		you = {
			"name": me.display_name, "id": str(me.id), "roles": [str(role.id) for role in me.roles if not role.is_default()],
			"server": str(room.guild.id), "post": str(room.id),
		}
		if owned:
			text = wording.owner_prompt(you, calls)
		else:
			new = [message for message in latest if message.id > before.given and message.author != me.id]
			text = wording.prompt(you, room.parent.name if room.parent else "", room.name, new or unread, pages)

		self.posts.keep(room.id, Post(
			read=latest[-1].id, turns=before.turns + 1 if all(message.bot for message in latest if message.id >= unread[0].id) else 0,
			# What others wrote before a turn of the owner is still to give
			given=before.given if owned else latest[-1].id,
			asked=(calls or unread)[-1].id, closing=any(not message.bot for message in calls),
		))
		PEER.send(to_core.ForumTurn(
			post=room.id, title=room.name[:TITLE_CHARS], text=text, owned=owned,
			attached=tuple(message.id for message in latest if message.attachments),
			account=guild.account, model=guild.model, effort=guild.effort,
		))
		self.answers[room.id] = asyncio.get_running_loop().create_future()
		return self.answers[room.id]

	async def on_answer(self, answer: to_face.ForumAnswer) -> None:
		""" Posts the reply of the conversation of a post, asked by this agent or before her face started again. """
		said = False
		try:
			said = not answer.failed and await self.say(answer.post, answer.text)
		except (discord.HTTPException, aiohttp.ClientError, OSError) as error:
			LOG.warning("No answer in the Discord post %s: %r", answer.post, error)
		finally:
			waiting = self.answers.get(answer.post)
			if waiting and not waiting.done():
				waiting.set_result(said)

	async def say(self, number: int, text: str) -> bool:
		""" Posts a reply without anything that names this PC, and says whether there was one to post.
		It closes the post when the session says so and a human called her, never on the word of a bot. """
		post, found = self.posts.post(number), wording.read(text)
		client = self.reader.client
		room = client.get_channel(number) or await client.fetch_channel(number)
		# The user may have taken the forum away meanwhile
		if not isinstance(room, discord.Thread) or not settings.of_forum(room.parent_id):
			return False
		given = "\n".join(message.text for message in self.history.latest(number, READ) if message.author != room.guild.me.id)
		public_text = public(wording.without_addresses(found.text, given), given)
		if found.kind is Kind.SILENCE or not public_text or not post.asked:
			return False

		sent = await on_discord.reply(room, public_text, post.asked)
		self.reader.keep(sent)
		if post.closing and found.kind is not Kind.ANSWER:
			await on_discord.pin(sent[0])
			await on_discord.tag(room, Stage.DECIDED if found.kind is Kind.DECIDED else Stage.DROPPED)
		else:
			await on_discord.tag(room, Stage.IN_PROGRESS)
		return True

