""" What the followers of a machine need of what holds its accounts: the runner of a server, or the app of a PC. """
# Imports
import asyncio
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from clairechan.conversations.account import Account
from clairechan.conversations.accounts import Pool
from clairechan.hub_protocol import to_hub, to_runner
from clairechan.hub_protocol.connection import Socket

if TYPE_CHECKING:
	from clairechan.runner.own_sessions import Own
	from clairechan.runner.terminals import Terminals


# Classes
class Running(Protocol):
	""" The agent of a conversation. """

	@property
	def session(self) -> str: ...

	@property
	def account(self) -> Account: ...

	@property
	def cwd(self) -> Path: ...

	@property
	def started_at(self) -> float: ...


class Host(Protocol):
	""" The machine, on whose loop the followers run. """
	pool: Pool
	moved: asyncio.Event
	terminals: Terminals
	own: Own
	telling: set[asyncio.Future[None]]
	reading_limits: dict[str, asyncio.Task[None]]

	@property
	def socket(self) -> Socket | None: ...

	@property
	def known(self) -> Mapping[str, to_runner.Listed]: ...

	@property
	def processes(self) -> Mapping[str, Running]: ...

	async def send(self, message: to_hub.Frame) -> None: ...

	def at_work(self, conversation: str) -> bool:
		""" Whether its agent has a prompt it did not answer yet. """
		...

	async def let_go(self, conversation: str) -> None:
		""" Stops its agent, which its next prompt starts again. """
		...

