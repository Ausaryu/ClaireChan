""" The icons of her menu on Linux, whose desktop has them as files in place of the characters of Windows' icon font. """
# Imports
import sys
from functools import cache

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QImage, QPainter

# Constants
NAMES: dict[str, str] = {
	"\ue73e": "object-select", "\ue70d": "pan-down", "\ue76c": "pan-end", "\ue77b": "avatar-default",
	"\ue720": "audio-input-microphone", "\ue7f5": "audio-speakers", "\ue71d": "applications-utilities",
	"\ue99a": "applications-science", "\ue8a7": "send-to", "\ue9d2": "power-profile-balanced", "\ue8bd": "user-available",
	"\uec4a": "power-profile-performance", "\ue9d9": "network-cellular-signal-excellent",
	"\ue771": "applications-graphics", "\ue767": "audio-volume-high", "\ue1d6": "audio-input-microphone",
	"\ue716": "system-users", "\ue765": "input-keyboard", "\ue713": "applications-system", "\ue7e8": "system-shutdown",
	"\ue799": "zoom-in", "\ue8d2": "font-x-generic", "\ue9a6": "object-flip-horizontal", "\ue9a7": "object-flip-vertical",
	"\ue916": "preferences-system-time", "\ue7f4": "video-display", "\ue8d6": "audio-x-generic",
	"\ue8c1": "preferences-desktop-locale", "\uea8f": "preferences-system-notifications", "\ue8f2": "user-available",
	"\ue7ba": "dialog-warning", "\ue774": "preferences-desktop-locale", "\ue950": "media-flash", "\ue8ac": "document-edit",
	"\ue711": "window-close", "\ue962": "input-mouse", "\ue8c6": "edit-cut", "\ue8a5": "text-x-generic",
	"\ue838": "folder-open", "\ue770": "computer", "\ue8b7": "folder", "\ue943": "system-run", "\ue968": "network-server",
	"\ue762": "view-list", "\ue7ad": "view-refresh",
	"\ue946": "dialog-information", "\ue823": "preferences-system-time", "\ue8d7": "security-high", "\ue74d": "user-trash",
	"\ue70f": "document-edit", "\ue710": "list-add", "\ue7b3": "view-reveal", "\ue7ef": "system-run", "\ue902": "system-users",
}
""" The icon of the desktop that shows what each character of `Segoe MDL2 Assets` does. """


# Functions
def use_fonts() -> None:
	""" Has the font of the desktop stand in for Windows' own. """
	if sys.platform == "win32":
		return
	QFont.insertSubstitution("Segoe UI", QFontDatabase.systemFont(QFontDatabase.SystemFont.GeneralFont).family())


def paint(painter: QPainter, character: str, place: QRectF) -> None:
	""" Paints an icon in the color of the painter's pen. """
	size = place.width()
	painter.drawImage(place, drawn(character, painter.pen().color().rgba(), round(size * painter.device().devicePixelRatio())))


@cache
def drawn(character: str, color: int, size: int) -> QImage:
	image = QImage(QSize(size, size), QImage.Format.Format_ARGB32_Premultiplied)
	image.fill(Qt.GlobalColor.transparent)
	painter = QPainter(image)
	# The themes of the other desktops may lack some
	name = f"{NAMES.get(character, 'applications-system')}-symbolic"
	QIcon.fromTheme(name, QIcon.fromTheme("applications-system-symbolic")).paint(painter, image.rect())
	painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
	painter.fillRect(image.rect(), QColor.fromRgba(color))
	painter.end()
	return image

