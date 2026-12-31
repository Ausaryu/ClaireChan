""" A picture of a screen, which the desktop takes once the user let her, as Wayland shows no program the others' windows. """
# Imports
import secrets
import shutil
from pathlib import Path

from jeepney import DBusAddress, DBusErrorResponse, MatchRule, message_bus
from PySide6.QtCore import QRect
from PySide6.QtGui import QGuiApplication, QImage, QScreen

from clairechan.linux.bus import call, session_bus
from clairechan.linux.files import local
from clairechan.linux.shortcuts import DESKTOP, OBJECT, answered, register

# Constants
SCREENSHOT: DBusAddress = DBusAddress(OBJECT, DESKTOP, "org.freedesktop.portal.Screenshot")
WAIT_S: float = 25.0
""" How long the user has to agree the first time, within the 30 s a tool call has. """


# Functions
def capture(screen: QScreen, path: Path) -> bool:
	""" Saves what a screen shows, and says whether the desktop let her. """
	# Read first, as a screen may be unplugged while the user is asked
	place, places = screen.geometry(), [each.geometry() for each in QGuiApplication.screens()]
	try:
		with session_bus() as connection:
			call(connection, message_bus, "AddMatch", "s", MatchRule(type="signal", sender=DESKTOP).serialise())
			register(connection)
			options = {"interactive": ("b", False), "handle_token": ("s", secrets.token_hex(8))}
			told = answered(connection, SCREENSHOT, "Screenshot", "sa{sv}", "", options, wait_s=WAIT_S)
	except (OSError, TimeoutError, DBusErrorResponse):
		return False

	taken = local(str(told["uri"][1]))
	if taken is None:
		return False
	part = placed(place, places, QImage(str(taken)))
	if len(places) == 1:
		shutil.move(taken, path)
		return True
	taken.unlink(missing_ok=True)
	return part.save(str(path))


def placed(screen: QRect, screens: list[QRect], whole: QImage) -> QImage:
	""" The part of a picture of all the screens that is one of them. """
	bounds = QRect()
	for each in screens:
		bounds = bounds.united(each)
	scale = whole.width() / max(1, bounds.width())
	corner = screen.topLeft() - bounds.topLeft()
	return whole.copy(*(round(each * scale) for each in (corner.x(), corner.y(), screen.width(), screen.height())))

