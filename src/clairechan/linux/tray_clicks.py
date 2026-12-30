""" Where the tray icon was last clicked. The panel sends it with the click, and Qt drops it, so the session bus is watched. """
# Imports
import logging
import threading

from jeepney import DBusAddress, HeaderFields, MessageType

from clairechan.linux import bus

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
MONITOR: DBusAddress = DBusAddress("/org/freedesktop/DBus", "org.freedesktop.DBus", "org.freedesktop.DBus.Monitoring")
CLICKS: str = "type='method_call',interface='org.kde.StatusNotifierItem',member='Activate'"
LAST: list[tuple[int, int]] = []
""" The top left of the icon last clicked, once one was. The clicks on every app's icon count: the last one before ours opens is on ours. """


# Functions
def watch() -> None:
	""" Follows the clicks on tray icons on a thread, for as long as the process lasts. """
	threading.Thread(target=follow, daemon=True).start()


def follow() -> None:
	try:
		with bus.session_bus() as connection:
			bus.call(connection, MONITOR, "BecomeMonitor", "asu", [CLICKS], 0)
			while True:
				message = connection.receive()
				header = message.header
				if header.message_type is MessageType.method_call and header.fields.get(HeaderFields.member) == "Activate":
					body: tuple[object, ...] = message.body
					match body:
						case (int() as x, int() as y):
							LAST[:] = [(x, y)]
	except Exception as error:  # noqa: BLE001 # her menu then opens at the end of the panel
		LOG.warning("The clicks on her tray icon are not followed: %r", error)
