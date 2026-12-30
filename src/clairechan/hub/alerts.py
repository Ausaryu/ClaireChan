""" What the user is told of the accounts: a machine that went to another one by itself, a window nearly full, then free again. """
# Imports
import asyncio
import math
import time
from typing import TYPE_CHECKING

from clairechan.hub import to_client
from clairechan.hub_protocol import to_hub, to_runner
from clairechan.hub_protocol.overview import Alert

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
LIMITS_EVERY_S: float = 60.0
""" How often the machines are asked for the plan limits at most, as clients connect. """
PICKED_S: float = 30.0
""" How long after the user picked an account a machine that goes to one does it for them. """
SAME_S: float = 600.0
""" Within how long the same move of two machines is told once. """
FREE: float = 0.5
""" Under which share a window that was nearly full is free again: two machines read it at different times. """
WINDOWS: tuple[str, ...] = ("five_hour", "seven_day")


# Classes
class Alerts:
	def __init__(self, hub: Hub) -> None:
		self.hub = hub
		self.seats: dict[tuple[str, str], str] = {}
		""" The account in use of each machine, by engine, kept while it is away. """
		self.moves: dict[tuple[str, str], float] = {}
		""" When each move was last told, by the account left and the one taken. """
		self.full: dict[tuple[str, str], bool] = {}
		""" Whether each window of each account was past the line as it was last read. """
		self.picked_at = -math.inf
		self.asked_at = -math.inf
		self.sending: set[asyncio.Task[None]] = set()

	async def refresh(self, *, due: bool = False) -> None:
		""" Has each connected machine read the plan limits of its accounts again, at most each `LIMITS_EVERY_S` when only `due`. """
		if due and time.monotonic() - self.asked_at < LIMITS_EVERY_S:
			return
		self.asked_at = time.monotonic()
		for runner in list(self.hub.runners):
			await self.hub.send_runner(runner, to_runner.Limits())

	async def on_accounts(self, runner: str, message: to_hub.Accounts) -> None:
		""" Tells a machine went to another account, unless the user just picked one. """
		for engine, account in (("claude", message.in_use), ("codex", message.codex_in_use)):
			left = self.seats.get((runner, engine), "")
			if not account or account == left:
				continue
			self.seats[runner, engine] = account
			now = time.monotonic()
			# An account that got another name is no move
			told_at = self.moves.get((left, account), -math.inf)
			if left not in message.names or now - self.picked_at < PICKED_S or now - told_at < SAME_S:
				continue
			self.moves[left, account] = now
			if self.hub.glance.choices.tell_account:
				await self.tell(Alert("account", account, left=left, machine=self.hub.machine_names().get(runner, runner)))

	async def on_limits(self, event: to_hub.Limits) -> None:
		""" Keeps what an account used of its windows, and tells when one gets past the line of the rotation, then is free again. """
		self.hub.limits[event.account] = to_client.Limit.of(event)
		for window in WINDOWS:
			reset, key = event.resets.get(window, 0), (event.account, window)
			# Read before its reset, it tells nothing of now
			if (used := event.used.get(window)) is None or 0 < reset <= time.time():
				continue
			before = self.full.get(key)
			full = used * 100 >= self.hub.rotation.at or (bool(before) and used >= FREE)
			self.full[key] = full
			# The first reading since the hub started is no news
			if before is not None and before != full and self.hub.glance.choices.tell_quota:
				await self.tell(Alert("full" if full else "free", event.account, window=window, used=used))

	async def tell(self, alert: Alert) -> None:
		await self.hub.broadcast(alert)
		if self.hub.notifications:
			sending = asyncio.create_task(self.hub.notifications.alert(alert))
			self.sending.add(sending)
			sending.add_done_callback(self.sending.discard)

