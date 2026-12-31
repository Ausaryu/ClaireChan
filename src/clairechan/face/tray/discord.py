""" The rows of the tray menu about the user's Discord bot, in the language last heard and with its state as it changes. """
# Imports
from collections.abc import Callable
from functools import partial

from PySide6.QtCore import QObject, Signal, Slot
from PySide6.QtWidgets import QSystemTrayIcon

from clairechan.face.actions.discord.history import History, Recipient
from clairechan.face.actions.discord.service import SERVICE, described
from clairechan.face.menu.rows import Entry, Row, Submenu, Switch
from clairechan.face.tray.discord_forums import ForumRows
from clairechan.face.tray.hints import HINTS
from clairechan.i18n import tr


# Classes
class DiscordRows(QObject):
	shown = Signal()
	""" The rows changed, for the menu to draw them again. """

	def __init__(self, parent: QSystemTrayIcon, save: Callable[[str, bool], None], *, after: bool, hub_dms: bool) -> None:
		""" Builds the rows, whose switches `save` a setting of the config by its name.

		Args:
			after: Whether a voice channel is transcribed only once its recording ended.
			hub_dms: Whether the hub's page shows the private conversations.
		"""
		super().__init__(parent)
		self.forums = ForumRows(parent)
		self.switch = Switch("", "\ue7e8", on=False, toggled=partial(save, "discord"))
		self.hub_dms = Switch("", "\ue8bd", on=hub_dms, toggled=partial(save, "discord_hub_dms"))
		self.state = Entry("", "\ue946", SERVICE.sign_in)
		self.transcription = Switch("", "\ue720", on=False, toggled=partial(save, "discord_transcription"))
		self.after = Switch("", "\ue823", on=after, toggled=partial(save, "discord_transcribe_after"))
		self.settings = Submenu("", "\ue713", [[self.switch, self.hub_dms, self.state], [self.transcription, self.after]])
		self.recipients = Submenu("", "\ue716", [], self.show_recipients)
		self.menu = Submenu("", "discord.svg", [[self.settings, self.recipients]], self.show)
		self.hints: dict[str, str] = dict(HINTS)
		""" Those of the whole menu, as a hint is found by the label of its row. """
		self.show()
		SERVICE.switched.connect(self.show)
		SERVICE.told.connect(self.show)

	@Slot()
	def show(self) -> None:
		self.menu.label = tr("Discord integration", "Intégration Discord")
		self.settings.label = tr("Settings", "Paramètres")
		self.recipients.label = tr("Recipients", "Destinataires")
		self.switch.label, self.switch.on = tr("Turn on", "Activer"), SERVICE.on
		self.hub_dms.label = tr("Private messages on the hub", "Messages privés sur le hub")
		self.state.label = described(SERVICE.state)
		self.transcription.label = tr("Voice transcription", "Transcription vocale")
		self.transcription.on = SERVICE.transcription
		self.after.label = tr("Transcribe after the recording", "Transcrire après l'enregistrement")
		self.menu.sections[1:] = self.forums.sections() if SERVICE.on else []
		self.hints |= self.forums.hints() | {
			self.menu.label: tr(
				"Your own Discord bot, which your sessions read and write through.",
				"Ton propre bot Discord, par lequel tes sessions lisent et écrivent.",
			),
			self.settings.label: tr("Turns the bot on and tells its state.", "Active le bot et donne son état."),
			self.recipients.label: tr(
				"Whom the bot may write to in private. Ask Claire to allow someone.",
				"À qui le bot peut écrire en privé. Demande à Claire d'autoriser quelqu'un.",
			),
			self.switch.label: tr(
				"Connects the bot and keeps the history of its servers on this PC.",
				"Connecte le bot et garde l'historique de ses serveurs sur ce PC.",
			),
			self.hub_dms.label: tr(
				"Shows the bot's private messages on the web app too, to every paired device.",
				"Montre aussi les messages privés du bot sur l'application web, à tous les appareils appairés.",
			),
			self.state.label: tr(
				"The state of the bot. A click signs in again, with the token as it is now.",
				"L'état du bot. Un clic le reconnecte, avec le jeton tel qu'il est maintenant.",
			),
			self.transcription.label: tr(
				"Your sessions may have the bot transcribe a voice channel, when you ask or once you agree.",
				"Tes sessions peuvent faire transcrire un salon vocal au bot, à ta demande ou avec ton accord.",
			),
			self.after.label: tr(
				"Leaves the graphics card to your game until the recording ends.",
				"Laisse la carte graphique à ton jeu jusqu'à la fin de l'enregistrement.",
			),
		}
		self.shown.emit()

	def show_recipients(self) -> None:
		""" Lists the recipients as they are now, or the state of the bot while its history is not open. """
		history = SERVICE.kept
		if not history:
			self.recipients.sections = [[self.state]]
			return
		without, remove = tr("Without asking me", "Sans mon accord"), tr("Remove, with the messages", "Retirer, avec les messages")
		self.hints |= {
			without: tr(
				"What you ask to send them, files included, goes without another question.",
				"Ce que tu demandes de leur envoyer, fichiers compris, part sans autre question.",
			),
			remove: tr(
				"The bot no longer writes to them, and the private messages kept on this PC are erased.",
				"Le bot ne leur écrit plus, et les messages privés gardés sur ce PC sont effacés.",
			),
		}
		self.recipients.sections = [
			[Submenu(person.name, "\ue77b", recipient_rows(history, person, without, remove)) for person in history.recipients()]
			or [Entry(tr("Nobody yet", "Personne pour l'instant"), "\ue946", lambda: None)],
		]


# Functions
def recipient_rows(history: History, person: Recipient, without: str, remove: str) -> list[list[Row]]:
	""" The rows of one recipient, a click of the user on them being their agreement. """
	return [
		[Switch(without, "\ue8d7", person.trusted, lambda on: history.trust(person.id, trusted=on))],
		[Entry(remove, "\ue74d", partial(history.disallow, person.id))],
	]

