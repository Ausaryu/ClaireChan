""" The turns a plan's limit ended, taken up again once it resets, in the conversations the user asked it of. """
# Imports
import asyncio
import logging
import time
from typing import TYPE_CHECKING

from clairechan.hub import becoming, deliveries, to_client
from clairechan.hub.store import Conversation
from clairechan.hub_protocol.handoff import CONTINUE

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.hub")
MARGIN_S: int = 60
""" How long after a limit's reset its conversation is told to go on, the reset being told to the minute. """
POLL_S: float = 10.0


# Functions
async def ask(hub: Hub, conversation: Conversation, at: int) -> None:
	""" Keeps when the conversation goes on by itself: `MARGIN_S` after the reset `at`, never with 0. """
	conversation.resume_at = at + MARGIN_S if at else 0
	hub.store.save(conversation)
	await hub.broadcast(to_client.changed(conversation))


async def follow(hub: Hub) -> None:
	""" As long as the hub runs, sends each conversation that is due the prompt to go on, and again what did not reach its session.
	The meetings are looked after in the same rounds. """
	while True:
		for conversation in hub.store.conversations():
			if not 0 < conversation.resume_at <= time.time():
				continue
			# One that fails leaves the others their turn, now and at the next limits
			try:
				await deliveries.keep(hub, conversation, CONTINUE)
			except Exception:
				LOG.exception("The conversation %s did not go on after its limits", conversation.id[:8])
		try:
			await deliveries.retry(hub)
			await becoming.retry(hub)
			await hub.meetings.tend()
		except Exception:
			LOG.exception("What waits was not taken up again")
		await asyncio.sleep(POLL_S)

