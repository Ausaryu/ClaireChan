""" Whether the user is there, as GNOME tells it. """
# Imports
from jeepney import DBusAddress

from clairechan.linux.bus import ask

# Constants
IDLE: DBusAddress = DBusAddress("/org/gnome/Mutter/IdleMonitor/Core", "org.gnome.Mutter.IdleMonitor", "org.gnome.Mutter.IdleMonitor")


# Functions
def idle_s() -> float:
	""" Seconds since the user last pressed a key or moved the mouse, 0 on a desktop that does not tell. """
	told = ask(IDLE, "GetIdletime")
	return told[0] / 1000 if told and isinstance(told[0], int) else 0.0

