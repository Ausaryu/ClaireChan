""" Runs the Discord bot of the hub while the user has it there, on the loop of the hub, and ties the channels to conversations.

`hearing.py` decides what becomes of each message it hears.
"""
# Imports
import asyncio
import logging
import os
import time
from collections.abc import Awaitable, Callable, Sequence
from typing import TYPE_CHECKING

from clairechan.claude_code import DISCORD_TOKEN
from clairechan.discord_bot.history import Channel, History, Message, Recipient
from clairechan.discord_bot.pages import EPOCH_MS
from clairechan.discord_bot.refusals import RefusedError
from clairechan.hub import accounts, deliveries, placement, to_client
from clairechan.hub.discord import wording
from clairechan.hub.discord.hearing import Hearing
from clairechan.hub.discord.settings import KEPT_OUT, Kept, Plug
from clairechan.hub.discord.steps import Steps
from clairechan.hub.push import notification
from clairechan.hub_protocol.discord import DiscordChanged

if TYPE_CHECKING:
	from clairechan.hub.discord.bot import ServerBot
	from clairechan.hub.server import Hub

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.hub")
ORIGIN: str = "discord"
""" Who writes the prompts that give a message, which the page then draws as one of Discord. """
RETRY_S: float = 30.0
TOLD_S: float = 0.5
""" How long the pages wait to be told, so that the messages of a busy server reach them together. """
TEXT_CHARS: int = 2000


# Classes
class DiscordService:
	""" The bot, connected between the start and the end of the hub it is entered with, while the user has it run here. """
	def __init__(self, hub: Hub) -> None:
		self.hub = hub
		self.kept = Kept(hub.store.path.parent / "discord")
		self.history: History | None = None
		self.bot: ServerBot | None = None
		self.serving: asyncio.Task[None] | None = None
		self.trouble = ""
		""" Why the bot cannot connect: `token`, `intents` or `refused`, empty while nothing is wrong. """
		self.presences = True
		""" Whether the bot asks who is connected, which it goes without once Discord refused. """
		self.hearing, self.steps = Hearing(self), Steps()
		self.tasks: set[asyncio.Task[None]] = set()
		self.telling = False

	# Its life
	async def __aenter__(self) -> None:
		self.start()

	async def __aexit__(self, *_error: object) -> None:
		await self.stop()

	def start(self) -> None:
		if self.kept.now.server and not self.serving:
			self.serving = asyncio.create_task(self.serve())

	async def stop(self) -> None:
		for task in [*self.tasks, *([self.serving] if self.serving else [])]:
			task.cancel()
			await asyncio.wait([task])
		self.serving = self.bot = None
		self.telling = False
		if self.history:
			self.history.close()
			self.history = None

	async def turn(self, *, on: bool) -> None:
		""" Has the bot run here, or leaves it to the PC. """
		settings = self.kept.now
		settings.server = on
		if on and not settings.since:
			settings.since = id_now()
		self.kept.save()
		await self.stop()
		self.presences = True
		self.start()
		await self.changed()

	async def serve(self) -> None:
		from clairechan.hub.discord.bot import ServerBot, refusal_of
		if not self.history:
			self.kept.folder.mkdir(parents=True, exist_ok=True)
			self.history = History(self.kept.folder / "history.db")
		while True:
			if not (key := token(self.kept)):
				self.trouble = "token"
				return
			self.trouble = ""
			async with ServerBot(self.history, self.kept, self.hearing.heard, self.tell, presences=self.presences) as self.bot:
				self.trouble = await refusal_of(self.bot, key)
			self.bot = None
			if self.trouble == "intents" and self.presences:
				self.presences = False
				continue
			await self.changed()
			if self.trouble:
				return
			await asyncio.sleep(RETRY_S)

	def tell(self) -> None:
		""" Has the pages told soon, once for all that changes until then. """
		async def told() -> None:
			try:
				await asyncio.sleep(TOLD_S)
			finally:
				self.telling = False
			await self.changed()

		if not self.telling:
			self.telling = True
			self.soon(told())

	async def changed(self) -> None:
		""" Has the pages ask again what they show of Discord. """
		await self.hub.broadcast(DiscordChanged(self.kept.now.links))

	def soon(self, job: Awaitable[None]) -> None:
		async def done() -> None:
			try:
				await job
			except Exception:
				LOG.exception("A message of Discord was not followed")

		task = asyncio.create_task(done())
		self.tasks.add(task)
		task.add_done_callback(self.tasks.discard)

	# What the page and the tools ask
	def seen(self) -> History:
		if not self.history:
			raise RefusedError("The Discord bot is off on the server.")
		return self.history

	async def ask[T](self, job: Callable[[ServerBot], Awaitable[T]]) -> T:
		""" What the bot answers.

		Raises:
			RefusedError: It is not connected, or Discord refused.
		"""
		if not self.bot or not self.bot.online:
			raise RefusedError("The Discord bot is not connected.")
		from clairechan.hub.discord.bot import ERRORS
		try:
			return await job(self.bot)
		except ERRORS as error:
			raise RefusedError(f"Discord refused: {getattr(error, 'text', '') or type(error).__name__}") from error

	def room(self, room: int) -> Channel:
		if found := self.seen().channel(room):
			return found
		raise RefusedError("This channel is gone.")

	async def send(
		self, room: Channel, text: str, files: Sequence[tuple[str, bytes]] = (), reply_to: int = 0, ping: Sequence[int] = (),
	) -> Message:
		if len(text) > TEXT_CHARS:
			raise RefusedError(f"A message has at most {TEXT_CHARS} characters.")
		if not text.strip() and not files:
			raise RefusedError("The message is empty.")
		if self.bot and not self.bot.writable(room):
			raise RefusedError("The bot may not write in this channel.")
		sent = await self.ask(lambda bot: bot.write(room, text, reply_to, files, ping))
		await self.changed()
		return sent

	def allowed(self, room: Channel) -> Channel:
		""" A channel Claire may read and write in: a private conversation only with whom the user lets her talk to. """
		if not room.guild_id and not self.kept.now.may_talk(room.parent):
			raise RefusedError(KEPT_OUT)
		return room

	def reads(self, room: Channel) -> bool:
		""" Whether Claire may read what is kept of a channel, which the bot may have lost the right to see since.
		Away from Discord, it is not told so. """
		if not room.guild_id:
			return self.kept.now.may_talk(room.parent)
		return bool(self.bot and self.bot.online and self.bot.readable(room))

	def legible(self, room: Channel) -> Channel:
		if not self.reads(self.allowed(room)):
			raise RefusedError("The bot may not read this channel now.")
		return room

	def link(self, room: int, conversation: str) -> None:
		""" Gives what comes from a channel to a conversation, or to none without it. """
		settings, key = self.kept.now, str(room)
		if conversation:
			settings.links[key] = conversation
			settings.unread.pop(key, None)
		else:
			settings.links.pop(key, None)
		self.kept.save()

	def plug(self, room: Channel, *, everyone: bool | None = None) -> None:
		""" Has Claire hear what is said to the bot in a channel, or in the posts of a forum. """
		plugs, key = self.kept.now.plugs, str(room.id)
		if key not in plugs:
			plugs[key] = Plug(since=id_now())
		if everyone is not None:
			plugs[key].everyone = everyone
		self.kept.save()

	def unplug(self, room: int) -> None:
		self.kept.now.plugs.pop(str(room), None)
		self.link(room, "")

	async def entrust(self, room: Channel) -> str:
		""" Gives a channel to a new conversation, and its id. """
		conversation = await self.converse(f"Discord · {self.title(room)}", self.asked(room))
		self.link(room.id, conversation)
		return conversation

	async def attach(self, room: Channel, conversation: str) -> None:
		""" Gives a channel, or every post of a forum, to a conversation the user already has. """
		if not await self.give(conversation, self.asked(room)):
			raise RefusedError("Pick a conversation on Claude that is still there, and no sister session.")
		if room.guild_id:
			self.plug(room)
		self.link(room.id, conversation)

	def title(self, room: Channel) -> str:
		return f"#{room.name}" if room.guild_id else self.kept.now.shown(room.parent, room.name)

	def asked(self, room: Channel) -> str:
		""" What a conversation is told as the user gives it a channel. """
		person = self.kept.now.people.get(str(room.parent)) if not room.guild_id else None
		return wording.given(room, self.title(room), person.note if person else "")

	async def converse(self, title: str, prompt: str) -> str:
		""" Starts a conversation of the user, on the server when it has a runner, as the bot there answers while the PC is off. """
		made = self.hub.store.create(title)
		if "server" in self.hub.runners:
			made.runner, made.pinned = "server", True
		offered = self.hub.accounts.get(placement.place(self.hub, made) or "")
		if offered and self.hub.preferred in offered.models:
			made.account = next((name for name in offered.names if name not in offered.models), "")
			made.account_picked = bool(made.account)
		self.hub.store.save(made)
		await self.hub.broadcast(to_client.changed(made))
		await self.give(made.id, prompt)
		return made.id

	async def give(self, conversation: str, prompt: str) -> bool:
		""" Gives a prompt to a conversation, once its turn ends, and says whether it takes it: one that is still there,
		and whose calls `discord_bot/guard.py` judges, on Claude and no sister session. """
		known = self.hub.store.conversation(conversation)
		if not known or known.child or accounts.is_codex(self.hub, known):
			return False
		await deliveries.keep(self.hub, known, prompt, origin=ORIGIN)
		await deliveries.advance(self.hub, known.id)
		return True

	# The people of the lists
	def block(self, user: int, *, blocked: bool) -> None:
		""" Drops what someone wrote in private and keeps nothing more of them, or lets them write again. """
		person = self.kept.now.people[str(user)]
		person.blocked = blocked
		if blocked:
			person.allowed = False
			if self.history:
				if room := self.history.dm(user):
					self.link(room.id, "")
					self.kept.now.unread.pop(str(room.id), None)
				self.history.disallow(user)
		self.kept.save()

	async def allow(self, user: int) -> None:
		person = await self.ask(lambda bot: bot.person(user))
		person.allowed, person.blocked = True, False
		self.seen().allow(Recipient(user, person.username))
		self.kept.save()

	async def notify(self, title: str, body: str, room: int = 0) -> None:
		if self.hub.notifications:
			path = f"/discord/{room}" if room else "/discord"
			await self.hub.notifications.send(notification(title, body[:200], "") | {"path": path})


# Functions
def token(kept: Kept) -> str:
	""" The token of the bot: from the environment of the hub, or from the file `token` of the folder of its settings. """
	file = kept.folder / "token"
	return os.environ.get(DISCORD_TOKEN, "").strip() or (file.read_text(encoding="utf-8").strip() if file.exists() else "")


def id_now() -> int:
	""" The id Discord would give a message now. """
	return (int(time.time() * 1000) - EPOCH_MS) << 22

