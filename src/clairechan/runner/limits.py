""" The plan limits of a runner's accounts, read for the hub and for the rotation, which moves the turns to another account. """
# Imports
import asyncio
import contextlib
import logging
import time
from pathlib import Path
from typing import TYPE_CHECKING

import msgspec
import stouputils as stp

from clairechan.conversations.accounts import Account, Pool
from clairechan.conversations.rotation import Seat
from clairechan.engines import claude_limits, codex_limits
from clairechan.engines.codex_process import account_list
from clairechan.engines.engine import Told
from clairechan.hub_protocol import to_hub, to_runner
from clairechan.paths import APP_DATA

if TYPE_CHECKING:
	from clairechan.runner.client import Runner

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.runner")
SEAT: Path = APP_DATA / "seat.json"
""" The Claude account in use, kept from a start of the runner to the next. """
CODEX_SEAT: str = "seat_codex.json"
LOOK_S: float = 60.0
""" How often the rotation is asked, and one account at most is read for it. """
IN_USE_S: float = 300.0
IDLE_S: float = 600.0
""" How old the limits of the account in use, and of the others, get before they are read again. """


# Functions
def refresh(runner: Runner) -> None:
	""" Starts a reading of each account's limits, but of those being read. Called on the runner's loop. """
	for account in runner.pool.accounts:
		if account.login:
			runner.terminals.listed_at = 0.0
			runner.moved.set()
		elif not (reading := runner.reading_limits.get(account.name)) or reading.done():
			runner.reading_limits[account.name] = asyncio.create_task(read(runner, account))


async def read(runner: Runner, account: Account) -> None:
	if account.engine == "codex":
		limits = await codex_limits.plan_limits(account)
	else:
		plan = await asyncio.to_thread(claude_limits.plan_usage, account)
		limits = claude_limits.plan_limits(plan, account.name) if plan else None
	if limits:
		runner.pool.update(account.name, limits.used, limits.resets, allowed=limits.allowed)
		await runner.send(to_hub.Event(conversation="", event=limits))
	else:
		runner.pool.failures[account.name] = runner.pool.failures.get(account.name, 0) + 1
	rotate(runner)


def prefer(runner: Runner, message: to_runner.Prefer) -> None:
	""" Takes the account and the rotation the hub keeps. """
	before, shown = seats(runner), account_list(runner.pool)
	runner.pool.rotation = message.kept
	runner.pool.prefer(message.account, picked=message.picked)
	runner.pool.rotate()
	keep(runner, before)
	runner.moved.set()
	if account_list(runner.pool) != shown:
		tell(runner)


def rotate(runner: Runner) -> None:
	""" Asks the rotation where the next turns go, and tells the hub when that changes. Called on the runner's loop. """
	before = seats(runner)
	if runner.pool.rotate():
		for left, taken in zip(before, seats(runner), strict=True):
			if left.account != taken.account:
				LOG.warning("The turns move from the account %s to %s", left.account or "none", taken.account)
		tell(runner)
	keep(runner, before)


def compared(pool: Pool) -> list[Account]:
	""" The accounts whose limits are asked here, claude-swap telling those it holds. An account signed in by a token file alone
	tells none, and one alone of its engine has none to be compared with. """
	codex = [account for account in pool.accounts if account.engine == "codex"]
	claude = [account for account in pool.accounts if account.engine == "claude"]
	read_here = [account for account in claude if not account.login and (account.config or not account.token)]
	return (read_here if len(claude) > 1 else []) + (codex if len(codex) > 1 else [])


def seats(runner: Runner) -> tuple[Seat, Seat]:
	return runner.pool.seat, runner.pool.codex_seat


def sooner[T: Told](runner: Runner, account: Account, conversation: str, told: T) -> T:
	""" A turn a ChatGPT account's limits ended may go on now when the turns moved to another: its reset is not waited for. """
	if not isinstance(told, to_hub.Failed) or not told.retry_at or account.engine != "codex":
		return told
	runner.pool.exhaust(account.name, conversation, told.retry_at)
	rotate(runner)
	free = runner.pool.seated(account.name) != account.name
	return msgspec.structs.replace(told, retry_at=int(time.time())) if free else told


def changed(runner: Runner, before: tuple[Seat, Seat]) -> None:
	""" The accounts of the machine changed: the seat goes to one of them, and the hub is told. """
	runner.pool.rotate()
	keep(runner, before)
	tell(runner)


def tell(runner: Runner) -> None:
	telling = asyncio.ensure_future(runner.send(account_list(runner.pool)))
	runner.telling.add(telling)
	telling.add_done_callback(runner.telling.discard)


def keep(runner: Runner, before: tuple[Seat, Seat]) -> None:
	for path, left, taken in zip((SEAT, SEAT.with_name(CODEX_SEAT)), before, seats(runner), strict=True):
		if left != taken:
			runner.moved.set()
			with stp.super_open(path, "wb") as file:
				file.write(msgspec.json.encode(taken))


async def follow(runner: Runner) -> None:
	""" Keeps the limits of the Claude accounts fresh enough for the rotation, from the runner's start to its end. """
	if SEAT.exists():
		runner.pool.seat = msgspec.json.decode(SEAT.read_bytes(), type=Seat)
	if (codex := SEAT.with_name(CODEX_SEAT)).exists():
		runner.pool.codex_seat = msgspec.json.decode(codex.read_bytes(), type=Seat)
	tried: dict[str, float] = {}
	while True:
		runner.moved.clear()
		rotate(runner)
		try:
			await runner.terminals.follow(runner)
		except Exception:
			LOG.exception("The terminals did not follow the account in use")
		asked = compared(runner.pool)
		if runner.pool.rotation.on and asked and (account := due(runner, asked, tried)):
			tried[account.name] = time.time()
			try:
				await read(runner, account)
			except Exception:
				LOG.exception("The limits of %s were not read", account.name)
		with contextlib.suppress(TimeoutError):
			await asyncio.wait_for(runner.moved.wait(), LOOK_S)


def due(runner: Runner, asked: list[Account], tried: dict[str, float]) -> Account | None:
	""" The account whose limits are the most out of date, one that cannot be read being tried again as late as any other. """
	def lateness(account: Account) -> float:
		last = max(runner.pool.read_at.get(account.name, 0.0), tried.get(account.name, 0.0))
		return time.time() - last - (IN_USE_S if account.name in [seat.account for seat in seats(runner)] else IDLE_S)

	latest = max(asked, key=lateness)
	return latest if lateness(latest) >= 0 else None

