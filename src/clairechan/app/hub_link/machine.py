""" What the app does of a runner for the PC it runs on: the sessions of its terminals, the tokens they used, and its accounts,
which claude-swap holds and the rotation moves the turns between. """
# Imports
import asyncio
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, assert_never

import stouputils as stp
from PySide6.QtCore import QObject, Signal

from clairechan.app import loop
from clairechan.app.sessions.stream import StreamSession
from clairechan.conversations.account import Account
from clairechan.conversations.registry import folder_of
from clairechan.hub_protocol import to_hub, to_runner
from clairechan.hub_protocol.shells import Shells
from clairechan.runner import limits, own_sessions, tokens
from clairechan.runner.terminals import Terminals

if TYPE_CHECKING:
	from clairechan.app.hub_link.bridge import HubBridge
	from clairechan.hub_protocol.connection import Socket

# Constants
WAIT_S: float = 10.0
POLL_S: float = 0.05


# Functions
def wall_time(started: float) -> float:
	""" A moment of `time.monotonic` in seconds since 1970. """
	return time.time() - (time.monotonic() - started)


# Classes
@dataclass(frozen=True)
class Agent:
	""" What a runner's modules read of a session of hers. """
	session: str
	account: Account
	cwd: Path
	started_at: float


@stp.inheritable
class Machine(QObject):
	""" The PC as the modules of a runner take one, which run on the core's loop. """
	left = Signal(str)
	""" The session of a conversation is to be closed, its account moving to another folder. """

	def __init__(self, bridge: HubBridge) -> None:
		super().__init__()
		self.bridge, self.pool = bridge, bridge.core.pool
		# claude-swap holds the logins of a machine the hub knows, those of its terminals among them
		self.pool.swaps = self.pool.unlisted = True
		self.terminals, self.moved, self.own = Terminals(), asyncio.Event(), own_sessions.Own()
		self.shells = Shells(bridge.link.send)
		self.telling: set[asyncio.Future[None]] = set()
		self.reading_limits: dict[str, asyncio.Task[None]] = {}
		self.following: list[asyncio.Task[None]] = []
		self.left.connect(self.on_left)

	@property
	def socket(self) -> Socket | None:
		return self.bridge.link.socket

	@property
	def known(self) -> dict[str, to_runner.Listed]:
		return self.bridge.known

	@property
	def processes(self) -> dict[str, Agent]:
		return {
			session.conversation.id: Agent(
				session.conversation.session, session.account, folder_of(session.conversation.cwd), wall_time(session.started_at),
			)
			for session in list(self.bridge.core.sessions.values())
		}

	async def send(self, message: to_hub.Frame) -> None:
		self.bridge.link.send(message)

	def at_work(self, conversation: str) -> bool:
		session = self.bridge.core.sessions.get(conversation)
		return session is not None and session.occupied

	async def let_go(self, conversation: str) -> None:
		session = self.bridge.core.sessions.get(conversation)
		self.left.emit(conversation)
		async with asyncio.timeout(WAIT_S):
			while session and self.bridge.core.sessions.get(conversation) is session:
				await asyncio.sleep(POLL_S)
		if isinstance(session, StreamSession):
			await session.process.close()

	def on_left(self, conversation: str) -> None:
		if session := self.bridge.core.sessions.get(conversation):
			self.bridge.core.drop(session)

	def start(self) -> None:
		""" Follows them from now on, until the app quits. """
		async def follow() -> None:
			self.following = [asyncio.create_task(each.follow(self)) for each in (limits, tokens, own_sessions)]

		loop.submit(follow())

	def on_message(self, message: to_runner.Prefer | to_runner.Limits | to_runner.ReadSession | to_runner.Shell) -> None:
		match message:
			case to_runner.Prefer():
				self.bridge.link.loop.call_soon_threadsafe(limits.prefer, self, message)
			case to_runner.Limits():
				self.refresh()
			case to_runner.Shell():
				self.shells.on_message(message)
			case to_runner.ReadSession():
				loop.submit(own_sessions.answer(self, message))
			case _:
				assert_never(message)

	def refresh(self) -> None:
		# Before claude-swap told its accounts, the one of the terminals would be shown under another name
		if not self.pool.unlisted:
			self.bridge.link.loop.call_soon_threadsafe(limits.refresh, self)

	def rotate(self) -> None:
		""" Has the rotation pick again, before the turn that just met its limits goes on. """
		async def pick() -> None:
			limits.rotate(self)

		loop.submit(pick()).result(WAIT_S)

