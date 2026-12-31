""" Runs her Discord bot while the config has it on, on an asyncio loop of its own, and hands it what the tools ask.

The bot's module is loaded only then: it needs `discord.py`, which is an optional dependency.
"""
# Imports
from __future__ import annotations

import asyncio
import logging
import os
import threading
import traceback
from collections.abc import Awaitable, Callable, Generator, Mapping
from contextlib import contextmanager
from enum import Enum, auto
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, Signal, Slot

from clairechan.claude_code import DISCORD_TOKEN
from clairechan.face.actions.discord.history import FILE, History
from clairechan.hub_protocol.discord import Act, BotActs
from clairechan.i18n import tr
from clairechan.link import PEER, to_core, to_face
from clairechan.paths import MEETING_STATE, user_variable

if TYPE_CHECKING:
	from clairechan.face.actions.discord.bot import Bot

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
TRANSCRIPTION: str = "discord_transcription"
""" What the names of the tools that transcribe a voice channel start with. """
RETRY_S: float = 30.0
""" How long before the bot tries again to sign in, when Discord did not answer. Once signed in, `discord.py` does it itself. """
ANSWER_S: float = 60.0
""" How long a tool waits for the bot, within the 90 s its call has. """


# Classes
class State(Enum):
	OFF = auto()
	NO_LIBRARY = auto()
	NO_TOKEN = auto()
	CONNECTING = auto()
	CATCHING_UP = auto()
	CONNECTED = auto()
	OFFLINE = auto()
	REFUSED = auto()
	NO_INTENTS = auto()
	FAILED = auto()


class RefusedError(Exception):
	""" Why the tool did nothing, told to the session as its answer. """


class Service(QObject):
	switched = Signal()
	""" The bot was turned on or off, and its tools with it. """
	told = Signal(object)
	""" The bot's new `State`, from its loop. """
	recorded = Signal(str)
	""" The voice channel the bot starts to record, empty once it left it, from its loop. """

	def __init__(self) -> None:
		super().__init__()
		self.on = False
		self.state = State.OFF
		self.transcription = False
		""" Whether the tools that transcribe a voice channel are offered. """
		self.recording = ""
		""" The voice channel being recorded. """
		self.kept: History | None = None
		""" What the bot saw, opened by its loop the first time it runs. """
		self.acts: list[tuple[int, Act]] = []
		""" What the bot does and in which conversation, the last begun last, which only its loop touches. """
		self.answers: list[to_face.ForumAnswer] = []
		""" The replies of the conversations of the posts, until the bot is there to post them, which only its loop touches. """
		self.bot: Bot | None = None
		""" The bot signing in or connected, which only the loop touches, as it does `serving`. """
		self.serving: asyncio.Task[None] | None = None
		self.changing = asyncio.Lock()
		self.loop: asyncio.AbstractEventLoop | None = None
		self.told.connect(self.on_told)
		self.recorded.connect(self.on_recorded)

	@Slot(object)
	def on_told(self, state: State) -> None:
		self.state = state if self.on else State.OFF

	@Slot(str)
	def on_recorded(self, channel: str) -> None:
		self.recording = channel
		PEER.send(to_core.Recording(on=bool(channel)))

	@contextmanager
	def doing(self, room: int, act: Act) -> Generator[None]:
		""" Has the hub show what the bot does in a conversation for as long as it does, the last begun over the others. """
		self.acts.append((room, act))
		self.tell_acts()
		try:
			yield
		finally:
			self.acts.remove((room, act))
			self.tell_acts()

	def on_forum(self, message: to_face.ForumAnswer | to_face.ForumWaits) -> None:
		""" Takes what the core tells of the posts, on the loop of the bot. Nobody waits for it while the bot never ran. """
		if self.loop:
			asyncio.run_coroutine_threadsafe(self.take(message), self.loop)

	async def take(self, message: to_face.ForumAnswer | to_face.ForumWaits) -> None:
		match message:
			case to_face.ForumAnswer():
				self.answers.append(message)
				await self.deliver()
			case to_face.ForumWaits(posts=posts):
				waiting: list[tuple[int, Act]] = [(post, "waits") for post in posts]
				self.acts = [*(each for each in self.acts if each[1] != "waits"), *waiting]
				self.tell_acts()

	async def deliver(self) -> None:
		while self.answers and self.bot and self.bot.online:
			await self.bot.agent.on_answer(self.answers.pop(0))

	def tell_acts(self) -> None:
		PEER.send(BotActs({str(room): act for room, act in self.acts}))

	def apply(self, *, on: bool, transcription: bool) -> None:
		if (on, transcription) == (self.on, self.transcription):
			return
		turned = on != self.on
		self.on, self.transcription = on, transcription
		if turned:
			self.sign_in()
		elif self.loop and not transcription:
			asyncio.run_coroutine_threadsafe(self.stop_recording(), self.loop)
		self.switched.emit()

	def offers(self, action: str) -> bool:
		""" Whether the config has the tool `action` of the bot on. """
		return self.on and (self.transcription or not action.startswith(TRANSCRIPTION))

	async def stop_recording(self) -> None:
		if self.bot and self.bot.transcriptions.current:
			await self.bot.transcriptions.stop(tr("turned off in the settings", "désactivée dans les réglages"))

	def to_stop(self, arguments: Mapping[str, str | None]) -> str:
		""" The voice channel whose transcription a call stops.

		Raises:
			RefusedError: None is recorded, or the user may mean the transcription of the PC.
		"""
		if not self.recording:
			raise RefusedError(tr(
				"No Discord transcription is running. meeting_stop stops the PC's.",
				"Aucune transcription Discord ne tourne. meeting_stop arrête celle du PC.",
			))
		if MEETING_STATE.exists() and arguments.get("discord_only") != "true":
			raise RefusedError(tr(
				f"Two transcriptions are running: the Discord one of {self.recording}, and the PC's. Unless the user said which, ask "
				"them. Then call again with `discord_only`, or call meeting_stop for the PC's.",
				f"Deux transcriptions tournent : celle de {self.recording} sur Discord, et celle du PC. Si l'utilisateur n'a pas dit "
				"laquelle, demande-lui. Ensuite, rappelle avec `discord_only`, ou appelle meeting_stop pour celle du PC.",
			))
		return self.recording

	def sign_in(self) -> None:
		""" Starts the bot again with the token as it is now, or stops it when it is off. """
		if not self.loop:
			self.loop = asyncio.new_event_loop()
			threading.Thread(target=self.loop.run_forever, name="discord", daemon=True).start()
		self.told.emit(State.CONNECTING if self.on else State.OFF)
		asyncio.run_coroutine_threadsafe(self.restart(on=self.on), self.loop)

	async def restart(self, *, on: bool) -> None:
		async with self.changing:
			if self.serving:
				self.serving.cancel()
				await asyncio.wait([self.serving])
			self.serving = asyncio.create_task(self.serve()) if on else None

	async def serve(self) -> None:
		try:
			self.told.emit(await self.run())
		# Its type and its place alone: what an error of the library says may quote what was sent
		except Exception as error:  # noqa: BLE001
			place = traceback.extract_tb(error.__traceback__)[-1]
			LOG.error("The Discord bot stopped: %s in %s:%s", type(error).__name__, place.filename, place.lineno)
			self.told.emit(State.FAILED)

	async def run(self) -> State:
		""" Keeps the bot connected, and returns why it cannot be. """
		if not self.kept:
			FILE.parent.mkdir(parents=True, exist_ok=True)
			self.kept = History(FILE)
		try:
			from clairechan.face.actions.discord.bot import Bot
		except ImportError:
			return State.NO_LIBRARY
		if not (key := token()):
			return State.NO_TOKEN

		while True:
			self.told.emit(State.CONNECTING)
			try:
				async with Bot(self.kept, self.told.emit) as self.bot:
					ended = await self.bot.run_until_refused(key)
			finally:
				self.bot = None
			if ended is not State.OFFLINE:
				return ended
			self.told.emit(ended)
			await asyncio.sleep(RETRY_S)

	def history(self) -> History:
		if not self.kept:
			raise RefusedError(described(self.state))
		return self.kept

	def ask[T](self, job: Callable[[Bot], Awaitable[T]]) -> T:
		""" What the bot answers, from the thread of a tool.

		Raises:
			RefusedError: It is not connected, or Discord refused.
		"""
		async def asked() -> T:
			if not self.bot or not self.bot.online:
				raise RefusedError(tr("The Discord bot is not connected.", "Le bot Discord n'est pas connecté."))
			return await self.bot.answer(job)

		if not self.loop:
			raise RefusedError(described(self.state))
		answer = asyncio.run_coroutine_threadsafe(asked(), self.loop)
		try:
			return answer.result(ANSWER_S)
		except TimeoutError as error:
			answer.cancel()
			raise RefusedError(unanswered()) from error


# Functions
def token() -> str:
	""" The bot's token, from the registry first, which has the new one after a reset while the environment keeps the old. """
	return (user_variable(DISCORD_TOKEN) or os.environ.get(DISCORD_TOKEN, "")).strip()


def unanswered() -> str:
	return tr(
		"Discord did not answer, so this may have been done or not: read the conversation before trying again.",
		"Discord n'a pas répondu, donc c'est peut-être fait ou non : relis la conversation avant de réessayer.",
	)


def described(state: State) -> str:
	match state:
		case State.OFF:
			return tr("Off", "Désactivé")
		case State.NO_LIBRARY:
			return tr("The discord.py package is missing", "Le paquet discord.py manque")
		case State.NO_TOKEN:
			return tr(f"No token in {DISCORD_TOKEN}", f"Pas de jeton dans {DISCORD_TOKEN}")
		case State.CONNECTING:
			return tr("Connecting", "Connexion en cours")
		case State.CATCHING_UP:
			return tr("Connected, reading the history", "Connecté, lecture de l'historique")
		case State.CONNECTED:
			return tr("Connected", "Connecté")
		case State.OFFLINE:
			return tr("Discord cannot be reached", "Discord est injoignable")
		case State.REFUSED:
			return tr("Discord refuses the token", "Discord refuse le jeton")
		case State.NO_INTENTS:
			return tr("Privileged intents are missing", "Il manque les intents privilégiés")
		case State.FAILED:
			return tr("Stopped by an error, see the log", "Arrêté par une erreur, voir le journal")


# Constants
SERVICE: Service = Service()
""" The bot of this PC. """

