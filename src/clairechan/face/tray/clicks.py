""" What a click on the tray icon opens: her menu, by the icon. """
# Imports
import sys
from collections.abc import Callable
from functools import partial

from PySide6.QtCore import QPoint, QRect, QSize, QTimer
from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

if sys.platform != "win32":
	from clairechan.linux import tray_clicks

# Constants
ICON_PX: int = 24
""" The side of an icon in the panel, about. """
TOLD_MS: int = 50
""" How long the watch of the session bus may take to tell where a click was, after Qt told of the click. """


# Functions
def wire(tray: QSystemTrayIcon, toggle_by: Callable[[QRect], None], quit_app: Callable[[], None]) -> None:
	""" Has a left or a right click on `tray` open her menu with `toggle_by`, by the icon. """
	toggle = partial(toggle_menu, tray, toggle_by)

	def on_activated(reason: QSystemTrayIcon.ActivationReason) -> None:
		if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.Context):
			if sys.platform == "win32":
				toggle()
			else:
				QTimer.singleShot(TOLD_MS, tray, toggle)

	tray.activated.connect(on_activated)
	if sys.platform != "win32":
		# Without a menu of its own, a tray that asks for one on a click loads it forever
		menu = QMenu()
		menu.addAction("Menu", toggle)
		menu.addAction("Quit", quit_app)
		tray.setContextMenu(menu)
		tray.destroyed.connect(menu.deleteLater)
		tray_clicks.watch()


def toggle_menu(tray: QSystemTrayIcon, toggle_by: Callable[[QRect], None]) -> None:
	""" Opens the menu by the icon, or closes it, where Qt tells no place for the icon. """
	icon = tray.geometry()
	if not icon.isValid():
		if sys.platform == "win32":
			icon = QRect(QCursor.pos(), QSize(1, 1))
		elif tray_clicks.LAST:
			icon = QRect(QPoint(*tray_clicks.LAST[0]), QSize(ICON_PX, ICON_PX))
		else:
			icon = QRect(panel_end(), QSize(1, 1))
	toggle_by(icon)


def panel_end() -> QPoint:
	""" The right end of the main screen's panel, where tray icons sit. Wayland tells neither the icon's place nor the cursor's
	over the panel.
	"""
	screen = QGuiApplication.primaryScreen()
	whole, free = screen.geometry(), screen.availableGeometry()
	return QPoint(free.right(), free.top() if free.top() > whole.top() else free.bottom())
