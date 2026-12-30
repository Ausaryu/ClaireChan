""" The rows of the tray menu about the user's Discord bot, in the language last heard and with its state as it changes. """
# Imports
from collections.abc import Callable

from PySide6.QtCore import QObject, Signal, Slot

from clairechan.face.actions.discord.service import SERVICE, described
from clairechan.face.menu.rows import Entry, Submenu, Switch
from clairechan.face.tray.hints import HINTS
from clairechan.i18n import tr


# Classes
class DiscordRows(QObject):
	shown = Signal()
	""" The rows changed, for the menu to draw them again. """

	def __init__(self, parent: QObject, switched: Callable[[bool], None]) -> None:
		super().__init__(parent)
		self.switch = Switch("", "\ue7e8", on=False, toggled=switched)
		self.state = Entry("", "\ue946", SERVICE.sign_in)
		self.settings = Submenu("", "\ue713", [[self.switch, self.state]])
		self.menu = Submenu("", "\ue8f2", [[self.settings]])
		self.hints: dict[str, str] = dict(HINTS)
		""" Those of the whole menu, as a hint is found by the label of its row. """
		self.show()
		SERVICE.switched.connect(self.show)
		SERVICE.told.connect(self.show)

	@Slot()
	def show(self) -> None:
		self.menu.label = tr("Discord integration", "Intégration Discord")
		self.settings.label = tr("Settings", "Paramètres")
		self.switch.label, self.switch.on = tr("Turn on", "Activer"), SERVICE.on
		self.state.label = described(SERVICE.state)
		self.hints |= {
			self.menu.label: tr(
				"Your own Discord bot, which your sessions read and write through.",
				"Ton propre bot Discord, par lequel tes sessions lisent et écrivent.",
			),
			self.settings.label: tr("Turns the bot on and tells its state.", "Active le bot et donne son état."),
			self.switch.label: tr(
				"Connects the bot and keeps the history of its servers on this PC.",
				"Connecte le bot et garde l'historique de ses serveurs sur ce PC.",
			),
			self.state.label: tr(
				"The state of the bot. A click signs in again, with the token as it is now.",
				"L'état du bot. Un clic le reconnecte, avec le jeton tel qu'il est maintenant.",
			),
		}
		self.shown.emit()

