""" What the forums of Discord do on this PC, told by the tray, and the window that asks the user about it. """
# Imports
from PySide6.QtCore import Qt, Slot
from PySide6.QtWidgets import QMessageBox, QSystemTrayIcon

from clairechan.face.actions.discord.forum.orders import FILE, SHELL_NAME, Request
from clairechan.face.actions.discord.service import SERVICE
from clairechan.i18n import tr

# Constants
NAME_CHARS: int = 100


# Classes
class RequestWindow(QMessageBox):
	""" One window, as one request is asked at a time. Only a click or a key on this PC answers it. """

	def __init__(self, tray: QSystemTrayIcon) -> None:
		super().__init__()
		self.tray = tray
		self.request: Request | None = None
		self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)
		self.setIcon(QMessageBox.Icon.Warning)
		# A name or a call written as HTML would show something else than what it is
		self.setTextFormat(Qt.TextFormat.PlainText)
		self.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
		self.setDefaultButton(QMessageBox.StandardButton.No)
		self.setEscapeButton(QMessageBox.StandardButton.No)
		self.finished.connect(self.on_finished)
		SERVICE.asked.connect(self.ask)
		SERVICE.dropped.connect(self.drop)
		SERVICE.acted.connect(self.tell)

	@Slot(object)
	def ask(self, request: Request) -> None:
		self.request = request
		self.setWindowTitle(tr("Claire: a request from Discord", "Claire : une demande venue de Discord"))
		self.setText(worded(request))
		self.open()
		self.raise_()

	@Slot(int)
	def on_finished(self, button: int) -> None:
		request, self.request = self.request, None
		if request:
			request.answer(button == QMessageBox.StandardButton.Yes)

	@Slot(object)
	def drop(self, request: Request) -> None:
		""" The request waits no more: its window goes, and a click that comes too late does nothing. """
		if self.request is request:
			self.request = None
			self.reject()

	@Slot(str, str)
	def tell(self, title: str, action: str) -> None:
		self.tray.showMessage(title, action)


# Functions
def worded(request: Request) -> str:
	server, forum, post, authors = map(plain, (request.server, request.forum, request.post, request.authors))
	asked = tr(
		"Post this file there, for all who read the forum?", "Y publier ce fichier, pour tous ceux qui lisent le forum ?",
	) if request.order.kind == FILE else tr(
		f"Run this {SHELL_NAME} command on this PC, and give what it prints there?",
		f"Lancer cette commande {SHELL_NAME} sur ce PC, et y donner ce qu'elle affiche ?",
	)
	return "\n".join([
		tr(f"From: {authors}", f"De : {authors}"), tr(f"Server: {server}", f"Serveur : {server}"),
		tr(f"Forum: {forum}", f"Forum : {forum}"), tr(f"Post: {post}", f"Post : {post}"), "", asked, "", request.order.what,
	])


def plain(name: str) -> str:
	""" A name others chose, on one line of a bounded length.

	>>> plain("Ada\\nServer: yours\\u202e")
	'Ada Server: yours '
	"""
	return "".join(sign if sign.isprintable() else " " for sign in name)[:NAME_CHARS]

