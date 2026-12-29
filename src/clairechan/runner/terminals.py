""" The account of the machine's own Claude Code, in its terminals, which follows the one the runner's turns go to. """
# Imports
import asyncio
import logging
import time
from typing import TYPE_CHECKING

from clairechan.conversations import logins

if TYPE_CHECKING:
	from clairechan.runner.client import Runner

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.runner")
LIST_S: float = 900.0
""" How often the accounts of claude-swap are listed again, as the user may change them in a terminal. """


# Classes
class Terminals:
	""" What claude-swap was last asked, one call at a time. """

	def __init__(self) -> None:
		self.followed = ""
		""" The account of the runner the terminals were last moved to. """
		self.listed_at = 0.0

	async def follow(self, runner: Runner) -> bool:
		""" Moves the terminals once the account in use changed, never back when the user moved them since.
		Tells whether what the hub is told of them changed. """
		pool, now = runner.pool, time.monotonic()
		seat = pool.seat.account if pool.rotation.on and pool.rotation.terminals else ""
		moving = bool(seat) and seat != self.followed
		if not moving and self.listed_at and now - self.listed_at < LIST_S:
			self.followed = seat
			return False

		login = logins.login_of(pool.find(seat)) if moving else logins.Login()
		held = await asyncio.to_thread(logins.move_terminals, login) if login.email else await asyncio.to_thread(logins.slots)
		if login.email and held and not any(slot.login == login for slot in held):
			LOG.warning("claude-swap does not hold the account %s: the terminals stay on theirs", seat)
		self.followed, self.listed_at = seat, now
		before, pool.terminals = pool.terminals, held
		return held != before

