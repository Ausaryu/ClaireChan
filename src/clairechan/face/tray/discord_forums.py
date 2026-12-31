""" The rows of the tray menu about the Discord forums she answers in: a menu for each server, a forum to add and the prompt. """
# Imports
import threading

from PySide6.QtCore import Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QInputDialog, QSystemTrayIcon

from clairechan.claude_code import MODELS, catalog
from clairechan.conversations.accounts import Pool
from clairechan.discord_bot.refusals import RefusedError
from clairechan.face.actions.discord.forum import settings
from clairechan.face.actions.discord.forum.settings import Forum, Guild, Mode
from clairechan.face.actions.discord.service import SERVICE
from clairechan.face.menu.rows import Entry, Row, Submenu
from clairechan.face.tray.choices import EFFORT_CHOICES, picker
from clairechan.face.tray.startup import open_file
from clairechan.i18n import tr
from clairechan.paths import FORUM_PROMPT

# Constants
HOURLY: tuple[tuple[str, str], ...] = tuple((str(count), str(count)) for count in (5, 10, 20, 40, 80))


# Classes
class ForumRows(QInputDialog):
	""" The dialog that takes the link of a forum, and the rows. """
	checked = Signal(object, object)
	""" The server and the forum of a link the bot answers for. """
	refused = Signal(str, str)
	""" A link the bot cannot answer at, and why. """

	def __init__(self, tray: QSystemTrayIcon) -> None:
		super().__init__()
		self.tray = tray
		self.resize(520, self.height())
		self.textValueSelected.connect(self.check)
		self.checked.connect(self.add)
		self.refused.connect(self.ask)

	def sections(self) -> list[list[Row]]:
		servers: list[Row] = [self.server(guild) for guild in settings.load()]
		common: list[Row] = [
			Entry(tr("Add a forum", "Ajouter un forum"), "\ue710", self.ask_copied),
			Entry(tr("Edit the prompt", "Modifier le prompt"), "\ue70f", edit_prompt),
		]
		return [servers, common] if servers else [common]

	def server(self, guild: Guild) -> Submenu:
		def save(key: str, value: str) -> None:
			settings.change(guild.id, key, value)

		versions = catalog.versions()
		models = tuple((model, f"{model.title()} {versions.get(model, '')}".rstrip()) for model in MODELS)
		named = tuple((account.name, account.name) for account in Pool.load().accounts if account.engine == "claude")
		accounts = (("", tr("Default", "Par défaut")), *named)
		modes = (
			(Mode.OFF, tr("Off", "Désactivé")), (Mode.PASSIVE, tr("Passive", "Passif")), (Mode.ACTIVE, tr("Active", "Actif")),
		)
		return Submenu(guild.name, "\ue902", [
			[
				picker(save, tr("Mode", "Mode"), "\ue7b3", "mode", guild.mode, modes),
				picker(save, tr("Replies per hour", "Réponses par heure"), "\ue916", "hourly", str(guild.hourly), HOURLY),
			],
			[
				picker(save, tr("Account", "Compte"), "\ue77b", "account", guild.account, accounts),
				picker(save, tr("Model", "Modèle"), "\ue99a", "model", guild.model, models),
				picker(save, tr("Effort", "Effort"), "\ue9d9", "effort", guild.effort, EFFORT_CHOICES[1:]),
			],
			[Entry(removing(forum), "\ue74d", lambda forum=forum: settings.remove(guild.id, forum.id)) for forum in guild.forums],
		])

	def hints(self) -> dict[str, str]:
		return {
			tr("Add a forum", "Ajouter un forum"): tr(
				"Lets Claire answer in a forum, from its link. Anyone can call her there: she asks you before she acts for them.",
				"Laisse Claire répondre dans un forum, à partir de son lien. Tous peuvent l'y appeler : elle te demande avant d'agir.",
			),
			tr("Edit the prompt", "Modifier le prompt"): tr(
				"Opens the text added to her instructions in every forum, which those who write there can make her tell.",
				"Ouvre le texte ajouté à ses consignes dans tous les forums, que ceux qui y écrivent peuvent lui faire dire.",
			),
			tr("Mode", "Mode"): tr(
				"Passive, she answers who mentions her or answers her. Active, she also reads each post after 30 s of calm.",
				"Passif, elle répond à qui la mentionne ou lui répond. Actif, elle lit aussi chaque post après 30 s de calme.",
			),
			tr("Replies per hour", "Réponses par heure"): tr(
				"The most replies in this server. A call over it is answered later.",
				"Le plus de réponses dans ce serveur. Un appel de trop reçoit sa réponse plus tard.",
			),
			tr("Account", "Compte"): tr(
				"The Claude account new posts start on. The model knows its e-mail address and its organization's instructions.",
				"Le compte Claude des nouveaux posts. Le modèle connaît son adresse e-mail et les consignes de son organisation.",
			),
		} | {
			removing(forum): tr("She answers there no more.", "Elle n'y répond plus.")
			for guild in settings.load() for forum in guild.forums
		}

	def ask_copied(self) -> None:
		copied = QGuiApplication.clipboard().text()
		self.ask(copied if settings.linked(copied) else "", "")

	@Slot(str, str)
	def ask(self, link: str, refusal: str) -> None:
		self.setWindowTitle(tr("Add a forum", "Ajouter un forum"))
		self.setLabelText("\n".join(filter(None, [
			refusal, tr("The link of the forum (right-click, Copy Link):", "Le lien du forum (clic droit, Copier le lien) :"),
		])))
		self.setTextValue(link)
		self.open()
		self.activateWindow()

	@Slot(str)
	def check(self, link: str) -> None:
		def checking() -> None:
			try:
				self.checked.emit(*SERVICE.ask(lambda bot: bot.forum(link)))
			except RefusedError as error:
				self.refused.emit(link, str(error))

		threading.Thread(target=checking, name="discord-forum", daemon=True).start()

	@Slot(object, object)
	def add(self, guild: Guild, forum: Forum) -> None:
		settings.add(guild, forum)
		self.tray.showMessage(guild.name, tr(
			f"Claire answers in the forum {forum.name} from now on.", f"Claire répond désormais dans le forum {forum.name}.",
		))


# Functions
def removing(forum: Forum) -> str:
	return tr(f"Remove {forum.name}", f"Retirer {forum.name}")


def edit_prompt() -> None:
	FORUM_PROMPT.parent.mkdir(parents=True, exist_ok=True)
	FORUM_PROMPT.touch()
	open_file(FORUM_PROMPT)

