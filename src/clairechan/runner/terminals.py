""" The Claude accounts of the machine, which claude-swap holds for its terminals and for the conversations alike. """
# Imports
import asyncio
import logging
import time
from typing import TYPE_CHECKING

import msgspec
import stouputils as stp

from clairechan.claude_code import swap
from clairechan.claude_code.swap import Slot
from clairechan.conversations import accounts, logins
from clairechan.conversations.account import Account, Login
from clairechan.conversations.accounts import DEFAULT
from clairechan.conversations.logins import accounts_of
from clairechan.engines import sign_in
from clairechan.hub_protocol import to_hub
from clairechan.runner import limits, shell_tasks

if TYPE_CHECKING:
	from clairechan.runner.host import Host

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.runner")
LIST_S: float = 120.0
""" How often its accounts are listed, with their limits, which it reads again when it sees fit. """


# Functions
def limits_of(slot: Slot, account: str) -> to_hub.Limits | None:
	windows = {"five_hour": slot.usage.five_hour, "seven_day": slot.usage.seven_day} if slot.usage else {}
	used = {name: window.pct / 100 for name, window in windows.items() if window}
	if not used:
		return None
	resets = {name: int(window.resets_at.timestamp()) for name, window in windows.items() if window and window.resets_at}
	return to_hub.Limits(used=used, allowed=max(used.values()) < 1, account=account, resets=resets)


# Classes
class Terminals:
	""" What claude-swap was last asked, one call at a time. """

	def __init__(self) -> None:
		self.followed = ""
		""" The account of the runner the terminals were last moved to. """
		self.listed_at = 0.0
		self.started = False
		self.added = Login()
		""" The last login of the machine's own Claude Code claude-swap was asked to hold, once each. """
		self.asking = asyncio.Lock()
		self.told: dict[str, tuple[object, float]] = {}
		""" On which connection the limits of each account were last told, and when these were read. """

	async def follow(self, runner: Host) -> None:
		""" Takes the accounts in as the runner starts, lists them now and then, and moves the terminals with the account in use. """
		if not runner.pool.swaps:
			return
		async with self.asking:
			if not self.started:
				self.started = True
				# Before the first listing, which leaves out those of the people claude-swap already holds
				signed_in = [account for account in runner.pool.accounts if account.engine == "claude" and account.config]
				await self.look(runner)
				await self.take_in(signed_in)
				await self.look(runner)
			if not self.listed_at or time.monotonic() - self.listed_at >= LIST_S:
				await self.look(runner)
			await self.move(runner)

	async def catch_up(self, runner: Host) -> None:
		""" Lists the accounts again when someone else moved the terminals since, before an agent starts on the wrong folder. """
		own = logins.login_of(Account(DEFAULT))
		if any(not slot.active and own == Login(slot.email, slot.organization_uuid) for slot in runner.pool.terminals):
			async with self.asking:
				await self.look(runner)

	async def look(self, runner: Host) -> None:
		slots = await asyncio.to_thread(swap.slots)
		own = logins.login_of(Account(DEFAULT))
		if slots is not None and own not in (self.added, Login()) and not any(slot.active for slot in slots):
			self.added = own
			if await asyncio.to_thread(swap.add):
				slots = await asyncio.to_thread(swap.slots)
		if slots is None:
			# Without it, the accounts of the file go on by themselves
			runner.pool.unlisted = False
			return
		self.listed_at = time.monotonic()
		await self.take(runner, slots)

	async def take(self, runner: Host, slots: list[Slot]) -> None:
		""" Takes what claude-swap told of its accounts, and tells the hub what changed. """
		pool = runner.pool
		before = limits.seats(runner)
		changed, pool.unlisted = pool.hold(slots) or pool.unlisted, False
		for slot, account in zip(slots, accounts_of(slots), strict=True):
			at = slot.usage_fetched_at.timestamp() if slot.usage_fetched_at else 0.0
			if (told := limits_of(slot, account.name)) is None:
				pool.failures[account.name] = pool.failures.get(account.name, 0) + 1
				continue
			if at > pool.read_at.get(account.name, 0.0):
				pool.update(account.name, told.used, told.resets, allowed=told.allowed, at=at)
			# A hub that restarted knows none of them
			if runner.socket and self.told.get(account.name) != (runner.socket, at):
				self.told[account.name] = (runner.socket, at)
				await runner.send(to_hub.Event(conversation="", event=told))
		if changed:
			with stp.super_open(accounts.FILE.with_name(accounts.SLOTS), "wb") as file:
				file.write(msgspec.json.encode(slots))
			limits.changed(runner, before)

	async def take_in(self, signed_in: list[Account]) -> None:
		""" Has claude-swap hold the logins Claire signed in, which no agent runs on yet. """
		own = accounts.FILE.parent / "logins"
		for account in signed_in:
			if account.config and account.config.is_relative_to(own) and await asyncio.to_thread(logins.take_in, account.config):
				sign_in.forget(account, accounts.FILE)
				LOG.warning("claude-swap now holds the account %s", account.name)

	async def move(self, runner: Host) -> None:
		""" Moves the terminals once the account in use changed, never back when the user moved them since. """
		pool = runner.pool
		seat = pool.seat.account if pool.rotation.on and pool.rotation.terminals else ""
		if seat == self.followed:
			return
		account = pool.find(seat)
		slot = next((slot for slot in pool.terminals if seat and slot.number == account.slot), None)
		if slot and not slot.active:
			# On the terminals, its login leaves the folder its agents run on
			agents = [name for name, agent in runner.processes.items() if agent.account == account]
			if any([runner.at_work(name) or await shell_tasks.running(runner, name) for name in agents]):
				return
			for name in agents:
				await runner.let_go(name)
			if await asyncio.to_thread(swap.switch, slot):
				LOG.warning("The terminals of this machine move to the account %s", seat)
			await self.look(runner)
		self.followed = seat

