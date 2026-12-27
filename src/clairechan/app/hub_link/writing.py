""" The texts the PC's sister sessions are writing, told to the hub as they grow. """
# Imports
from collections.abc import Mapping

from PySide6.QtCore import QObject, Signal

from clairechan.app.hub_link.link import HubLink
from clairechan.claude_code import hooks
from clairechan.claude_code.displayed import Texts
from clairechan.hub_protocol import sister_texts, to_hub


# Classes
class SisterTexts(QObject):
	""" What the hooks of the sister sessions post, brought to the Qt thread. """
	displayed = Signal(object)

	def __init__(self, link: HubLink, sisters: Mapping[str, to_hub.Child]) -> None:
		super().__init__()
		self.link, self.sisters, self.texts = link, sisters, Texts()
		self.displayed.connect(self.on_displayed)

	def start(self) -> None:
		sister_texts.serve(self.displayed.emit)

	def on_displayed(self, event: hooks.MessageDisplay) -> None:
		text, _ = self.texts.take(event)
		for conversation, sister in self.sisters.items():
			if sister.session == event.session_id:
				self.link.tell(conversation, to_hub.Writing(text=text.strip()))

