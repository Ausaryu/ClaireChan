""" What the hub's page reads of the user's Discord bot, which her face runs. """
# Imports
import asyncio
from collections.abc import Callable

from clairechan.hub_protocol import to_hub
from clairechan.hub_protocol.discord import ANSWERS, Browse, Browsed, Refused
from clairechan.link import PEER, to_face


# Functions
async def browse(asked: Browse, send: Callable[[to_hub.Frame], None]) -> None:
	try:
		reply = await asyncio.wrap_future(PEER.ask(to_face.Browse(what=asked.what)))
	# Her face starts again, such as for a change to its code
	except ConnectionError:
		send(Browsed(asked.request, Refused("The PC did not answer.")))
	else:
		send(Browsed(asked.request, ANSWERS.decode(reply.text)))

