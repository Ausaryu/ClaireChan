""" The plan limits of a runner's accounts, read again when a client asks, for the hub and for the pool that picks an account. """
# Imports
import asyncio
from typing import TYPE_CHECKING

from clairechan.conversations.accounts import Account
from clairechan.engines import claude_limits, codex_limits
from clairechan.hub_protocol import to_hub

if TYPE_CHECKING:
	from clairechan.runner.client import Runner


# Functions
def refresh(runner: Runner) -> None:
	""" Starts a reading of each account's limits, but of those being read. Called on the runner's loop. """
	for account in runner.pool.accounts:
		if not (reading := runner.reading_limits.get(account.name)) or reading.done():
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

