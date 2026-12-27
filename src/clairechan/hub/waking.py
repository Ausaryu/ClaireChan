""" The messages between sessions, told to the PC, which alone knows the names of its sessions and which of them are closed. """
# Imports
import time
from typing import TYPE_CHECKING

from clairechan.conversations.registry import PEERS_OPEN_S
from clairechan.hub_protocol.session_messages import Wake

if TYPE_CHECKING:
	from clairechan.hub.server import Hub


# Functions
async def wake(hub: Hub, to: str, at: float) -> None:
	""" Has the PC open the conversation a message was sent `to`, once it is back when it is away.
	A sister session's machine may tell its old steps again: the conversation had their messages long ago. """
	if time.time() - at < PEERS_OPEN_S and not await hub.send_runner("pc", Wake(to=to)):
		hub.to_wake.add(to)


async def wake_late(hub: Hub, runner: str) -> None:
	""" Tells the PC that connects the messages sent while it was away. """
	if runner == "pc":
		waiting, hub.to_wake = hub.to_wake, set()
		for to in waiting:
			await wake(hub, to, time.time())

