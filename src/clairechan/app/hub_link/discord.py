""" What the hub's page reads of the user's Discord bot, which her face runs, and what the hub is told it does. """
# Imports
import asyncio
from collections.abc import Callable
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, Slot

from clairechan.hub_protocol import to_hub
from clairechan.hub_protocol.discord import ANSWERS, BotActs, Browse, Browsed, Refused
from clairechan.link import PEER, to_face

if TYPE_CHECKING:
	from clairechan.app.hub_link.link import HubLink


# Classes
class BotTeller(QObject):
	""" Tells the hub what the bot does, at each change and each time the connection opens. """

	def __init__(self, link: HubLink) -> None:
		super().__init__()
		self.link, self.acts = link, BotActs()
		link.opened.connect(self.tell_again)
		PEER.closed.connect(self.on_closed)

	def tell(self, acts: BotActs) -> None:
		self.acts = acts
		self.link.send(acts)

	@Slot()
	def tell_again(self) -> None:
		self.link.send(self.acts)

	@Slot()
	def on_closed(self) -> None:
		""" The bot stopped with her face, which may not have had the time to tell it. """
		self.tell(BotActs())


# Functions
async def browse(asked: Browse, send: Callable[[to_hub.Frame], None]) -> None:
	try:
		reply = await asyncio.wrap_future(PEER.ask(to_face.Browse(what=asked.what)))
	# Her face starts again, such as for a change to its code
	except ConnectionError:
		send(Browsed(asked.request, Refused("The PC did not answer.")))
	else:
		send(Browsed(asked.request, ANSWERS.decode(reply.text)))

