""" Starting the app as the user signs in. """
# Imports
import os
import sys
from pathlib import Path

if sys.platform == "win32":
	import winreg
else:
	from clairechan.linux import programs

# Constants
RUN_KEY: str = r"Software\Microsoft\Windows\CurrentVersion\Run"
""" Registry key, under HKEY_CURRENT_USER, of the programs Windows starts at logon. """
START_LABEL: str = "Start with Windows" if sys.platform == "win32" else "Start with the session"
ICON: Path = Path(__file__).parents[2] / "hub" / "static" / "icon-192.png"
LAUNCHER: Path = Path(sys.prefix) / "Scripts" / "clairechan.exe"
""" Entry point that `uv sync` installs in the project environment, which starts the app in the background. """


# Functions
def starts_with_windows() -> bool:
	""" Whether Windows starts her at sign-in, the `Run` key being absent from a profile where nothing ever asked for it. """
	if sys.platform != "win32":
		return programs.AUTOSTART.exists()
	try:
		with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
			winreg.QueryValueEx(key, "ClaireChan")
	except FileNotFoundError:
		return False
	return True


def start_with_windows(enabled: bool) -> None:  # noqa: FBT001 # a switch row's callback, which receives its state by position
	if sys.platform != "win32":
		if enabled:
			programs.write_launcher(ICON, programs.AUTOSTART)
		else:
			programs.AUTOSTART.unlink(missing_ok=True)
		return
	with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, access=winreg.KEY_SET_VALUE) as key:
		if enabled:
			winreg.SetValueEx(key, "ClaireChan", 0, winreg.REG_SZ, f'"{LAUNCHER}"')
		else:
			winreg.DeleteValue(key, "ClaireChan")


def open_file(path: Path) -> None:
	""" Opens a file or a folder in the user's program for it. """
	if sys.platform == "win32":
		os.startfile(path)
	else:
		programs.open_file(path)

