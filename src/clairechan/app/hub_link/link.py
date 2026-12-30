""" The PC's WebSocket to the hub, on the core's loop, its messages relayed to the Qt thread. """
# Imports
import asyncio
import concurrent.futures
import functools
import logging
import os
import queue
import threading
from collections import deque
from pathlib import Path
from typing import TYPE_CHECKING, assert_never

import stouputils as stp
from PySide6.QtCore import QObject, Signal
from websockets.exceptions import WebSocketException

from clairechan.app import loop
from clairechan.app.hub_link import dictations, discord, meetings
from clairechan.app.hub_link.explorer import locate_shown, reveal
from clairechan.app.hub_link.remote_tools import RemoteTools
from clairechan.app.sessions.remote import turns
from clairechan.claude_code import PROJECTS, transcripts
from clairechan.conversations.accounts import Account, Pool
from clairechan.conversations.copies import Copies, Rules
from clairechan.conversations.disk import lower_priority
from clairechan.engines import branch, codex_limits
from clairechan.hub_protocol import shell_asks, to_hub, to_runner
from clairechan.hub_protocol.connection import Socket, serve
from clairechan.hub_protocol.copier import Copier, Sent
from clairechan.hub_protocol.mcp_relay import Relay
from clairechan.hub_protocol.shell_tasks import Pulse
from clairechan.hub_protocol.shells import Shells
from clairechan.hub_protocol.writing import Writer
from clairechan.link import PEER, to_face
from clairechan.paths import APP_DATA

if TYPE_CHECKING:
	from clairechan.voice.listener import Listener

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
MACHINE: str = "pc"
""" The runner name of the PC, which its token was paired with, and which the hub prefers while it is connected. """
LOCAL: Path = Path(os.environ["LOCALAPPDATA"]) / "ClaireChan" if os.environ.get("LOCALAPPDATA") else APP_DATA
""" Where the PC keeps what only it needs: never in a roaming profile or in a folder synchronized elsewhere. """
SEND_WAIT_S: float = 60.0
ENDINGS: tuple[type[to_hub.Happened], ...] = (to_hub.Reply, to_hub.Failed, to_hub.Answered, to_hub.Expired, to_hub.Died)
""" What ends a turn or a request, which the hub would show as running forever if it missed it. """
MISSED_MAX: int = 200
""" How many `ENDINGS` are kept while the hub is out of reach, the oldest dropped first. """


# Classes
@stp.inheritable
class HubLink(QObject):
	""" The connection to the hub, kept on the core's loop, its messages relayed to the Qt thread. """
	received = Signal(object)
	""" A message of the hub the Qt thread carries out: a `to_runner.Message` that is not wholly kept or answered here. """
	opened = Signal()
	""" The connection opened, again after it was lost: the time to tell the hub which conversations the PC holds. """
	followed = Signal(list)
	""" The conversations the hub's clients show now. """
	meet = Signal(object)
	""" A client of the hub asks the PC to transcribe a meeting or to stop, with a `to_runner.Meet`. """

	def __init__(self, token: str, url: str, rules: Rules | None = None, local: Path = LOCAL) -> None:
		super().__init__()
		self.token, self.url = token, url
		self.machine = MACHINE
		self.socket: Socket | None = None
		self.loop = loop.loop()
		self.pulse, self.shells = Pulse(), Shells(self.send)
		self.copier = Copier(rules or Rules())
		self.mirror = Copies(local / "mirror")
		""" The copies of the conversations the other machines hold, which the PC resumes when one of them fails. """
		self.carried = Copies(local / "carried")
		""" Where the copy of a conversation that moves to the PC is put together before its session takes it. """
		self.waiting: queue.Queue[tuple[str, Path, str]] = queue.Queue()
		""" The conversations whose copy on the hub is to be brought up to date, with their transcript and folder. """
		self.copying: threading.Thread | None = None
		self.missed: deque[to_hub.Event | shell_asks.Printed] = deque(maxlen=MISSED_MAX)
		""" The `ENDINGS` and the ends of terminals told while the hub was away, in order, told again once it is back. """
		self.limits: dict[str, threading.Thread] = {}
		""" The last reading of each Claude account's limits, by its name: a request that comes during one takes its answer. """
		self.remote_tools: RemoteTools | None = None
		""" Her actions for the conversations of the other machines, set once her tools are served. """
		self.listener: Listener | None = None
		""" Her ears, whose Whisper writes the hub's dictations, set once made. """
		self.pool: Pool | None = None
		""" The accounts whose sessions the hub forks and rewinds, set once the core is made. """
		self.writer = Writer()
		""" The texts her conversations and the sister sessions are writing, which the Qt thread owns. """
		self.followed.connect(self.on_followed)
		self.meet.connect(self.on_meet)

	def start(self) -> None:
		loop.submit(serve(self, self.url, self.token, lambda: PEER.send(to_face.HubOutdated())))

	async def connected(self) -> None:
		self.copier.lost()
		if self.socket:
			held = await asyncio.to_thread(lambda: self.mirror.held(self.mirror.conversations()))
			await self.socket.send(to_hub.ENCODER.encode(to_hub.Mirror(held=held)).decode())
		self.opened.emit()

	async def handle(self, message: to_runner.Message) -> None:
		match message:
			case to_runner.Held():
				self.copier.on_held(message)
				self.received.emit(message)
			case to_runner.Copied():
				self.copier.on_copied(message)
			case to_runner.Copy() | to_runner.Uncopy() | to_runner.Carry() | to_runner.Carried():
				await self.keep(message)
			case to_runner.Locate(request=request, items=items) if self.socket:
				# Answered here, off the Qt thread, as File Explorer takes about a second to tell what it shows
				paths = await asyncio.to_thread(locate_shown, items)
				await self.socket.send(to_hub.ENCODER.encode(to_hub.Located(request=request, paths=paths)).decode())
			case to_runner.Reveal(path=path) if self.socket:
				paths = [path] if await asyncio.to_thread(reveal, path) else []
				await self.socket.send(to_hub.ENCODER.encode(to_hub.Located(request=path, paths=paths)).decode())
			case to_runner.Followed(conversations=conversations):
				self.followed.emit(conversations)
			case to_runner.Meet():
				self.meet.emit(message)
			case to_runner.KeptTranscripts(kept=kept) if self.socket:
				meetings.follow_soon(self, self.socket, kept)
			case to_runner.McpAnswer():
				self.relay.answered(message)
			case to_runner.McpCall() if self.remote_tools:
				self.remote_tools.answer(message)
			case to_runner.Transcribe() if self.listener and self.socket:
				dictations.write_soon(message, self.listener, self.socket)
			case to_runner.Forget(conversation=conversation):
				await asyncio.to_thread(self.shells.close, conversation)
				self.received.emit(message)
			case shell_asks.Ask():
				await asyncio.to_thread(self.shells.on_message, message)
			case to_runner.Branch() if self.pool:
				# It starts Claude Code or Codex, which holds back nothing the hub asks meanwhile
				loop.submit(self.branched(message, self.pool))
			case to_runner.Browse():
				loop.submit(discord.browse(message, self.send))
			case _:
				self.received.emit(message)

	async def branched(self, asked: to_runner.Branch, pool: Pool) -> None:
		self.send(await branch.answer(asked, pool, MACHINE))

	@functools.cached_property
	def relay(self) -> Relay:
		""" The hub's mind map tools for the PC's Claude sessions, served once the first one starts. """
		return Relay(self, kept="maps")

	def offered(self) -> list[dict[str, object]]:
		""" The tools the other machines may call, none before hers are served. """
		return self.remote_tools.offered() if self.remote_tools else []

	async def keep(self, message: to_runner.Copy | to_runner.Uncopy | to_runner.Carry | to_runner.Carried) -> None:
		""" Keeps here, off the Qt thread, the copies the hub sends: of a conversation another machine holds (`copy`, `uncopy`),
		or of one that moves to the PC (`carry`), put where her session resumes it once whole (`carried`). """
		match message:
			case to_runner.Copy():
				await asyncio.to_thread(self.mirror.write, "hub", message)
			case to_runner.Uncopy(conversation=conversation):
				await asyncio.to_thread(self.mirror.delete, conversation)
			case to_runner.Carry():
				await asyncio.to_thread(self.carried.write, "hub", message)
			case to_runner.Carried(conversation=conversation, session=session, cwd=cwd):
				# Put in place before the Qt thread is told, which the prompt that follows reaches after
				if folder := await asyncio.to_thread(self.carried.files, conversation):
					await asyncio.to_thread(transcripts.place, session, folder, PROJECTS, Path(cwd) if cwd else Path.home())
					self.copier.sent[conversation] = Sent(sizes=await asyncio.to_thread(self.carried.sizes, conversation))
					await asyncio.to_thread(self.carried.delete, conversation)
					self.received.emit(message)
			case _:
				assert_never(message)

	def copy_later(self, conversation: str, transcript: Path, cwd: str = "") -> None:
		""" Has the hub's copy of a conversation brought up to date, on a thread of its own at a low priority. """
		self.waiting.put((conversation, transcript, cwd))
		if self.copying is None or not self.copying.is_alive():
			self.copying = threading.Thread(target=self.copy_waiting, daemon=True, name="copies")
			self.copying.start()

	def copy_waiting(self) -> None:
		lower_priority()
		while True:
			try:
				conversation, transcript, cwd = self.waiting.get(timeout=SEND_WAIT_S)
			except queue.Empty:
				return
			self.copier.known.wait()
			for piece in self.copier.pieces(conversation, transcript, cwd):
				if not self.send_now(piece):
					self.copier.lost()
					break

	def send_now(self, message: to_runner.Copy | to_hub.Uncopy) -> bool:
		""" Sends the hub a message from a thread other than the connection's, and says whether it went. """
		if (socket := self.socket) is None:
			return False
		try:
			asyncio.run_coroutine_threadsafe(socket.send(to_hub.ENCODER.encode(message).decode()), self.loop).result(SEND_WAIT_S)
		except (OSError, WebSocketException, TimeoutError, concurrent.futures.CancelledError) as error:
			LOG.warning("A copy's piece could not reach the hub: %s", error)
			return False
		return True

	def send(self, message: to_hub.Frame) -> None:
		""" Sends a message from any thread, dropped while the hub is out of reach: it keeps its own history,
		but for what ends a turn or a request, which the hub would otherwise show as running. """
		match message:
			case to_hub.Event(event=event) if isinstance(event, ENDINGS):
				ending = message
			case shell_asks.Printed(ended=True) | shell_asks.Printed(ran=shell_asks.Ran()):
				ending = message
			case _:
				ending = None

		def keep_unsent(sending: concurrent.futures.Future[None]) -> None:
			if ending and (sending.cancelled() or sending.exception()):
				self.missed.append(ending)

		if socket := self.socket:
			sending = asyncio.run_coroutine_threadsafe(socket.send(to_hub.ENCODER.encode(message).decode()), self.loop)
			sending.add_done_callback(keep_unsent)
		elif ending:
			self.missed.append(ending)

	def resend(self) -> None:
		""" Tells the hub what ended while it was out of reach. What it follows, it tells again. """
		self.writer.follow(())
		while self.missed:
			self.send(self.missed.popleft())

	def refresh_limits(self, pool: Pool) -> None:
		def tell_limits(account: Account) -> None:
			if plan := turns.plan_usage(account):
				self.tell("", turns.plan_limits(plan, account.name))

		async def tell_codex_limits(account: Account) -> None:
			if limits := await codex_limits.plan_limits(account):
				self.tell("", limits)

		for account in pool.accounts:
			if account.engine == "codex":
				asyncio.run_coroutine_threadsafe(tell_codex_limits(account), self.loop)
			elif not ((reading := self.limits.get(account.name)) and reading.is_alive()):
				self.limits[account.name] = threading.Thread(target=tell_limits, args=(account,), daemon=True, name="limits")
				self.limits[account.name].start()

	def tell(self, conversation: str, event: to_hub.Events | to_hub.Live | to_hub.Writing) -> None:
		""" Tells the hub what happened in a conversation, and what it lacks of the text being written, which comes from its start.
		A text its turn cut is told as it was left. """
		told = self.writer.write(conversation, event.text) if isinstance(event, to_hub.Writing) else event
		if isinstance(event, to_hub.Said | to_hub.Reply | to_hub.Failed | to_hub.Died):
			cut = self.writer.end(conversation)
			if cut and isinstance(event, to_hub.Failed | to_hub.Died):
				self.send(to_hub.Event(conversation=conversation, event=to_hub.Said(text=cut)))
		if told:
			self.send(to_hub.Event(conversation=conversation, event=told))

	def on_meet(self, asked: to_runner.Meet) -> None:
		self.send(meetings.answer(asked))

	def on_followed(self, conversations: list[str]) -> None:
		for conversation, piece in self.writer.follow(conversations):
			self.send(to_hub.Event(conversation=conversation, event=piece))

