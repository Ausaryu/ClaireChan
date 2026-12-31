""" Which applications she may use, when the user is asked first, and the program of a process. """
# Imports
import ctypes
import os
import re
import sys
from ctypes import wintypes
from pathlib import Path

from clairechan.config import Config
from clairechan.i18n import tr

# Constants
NEVER: frozenset[str] = frozenset({
	"windowsterminal.exe", "openconsole.exe", "conhost.exe", "cmd.exe", "powershell.exe", "pwsh.exe",
	"gnome-terminal-server.exe", "ptyxis.exe", "ptyxis-agent.exe", "kgx.exe", "konsole.exe", "xterm.exe", "kitty.exe", "alacritty.exe",
	"foot.exe", "wezterm-gui.exe", "ghostty.exe", "tilix.exe", "terminator.exe", "xfce4-terminal.exe", "warp-terminal.exe",
})
""" Terminals, which would give her a shell outside Claude Code's permissions, whatever the config says. """
SENSITIVE: re.Pattern[str] = re.compile(
	r"\b(?:send|submit|pay|buy|purchase|checkout|order|confirm|delete|remove|erase|publish|post|transfer|password|sign in|log in"
	r"|envoyer|valider|payer|acheter|commander|confirmer|supprimer|effacer|publier|virement|mot de passe|connexion|se connecter)\b",
	re.IGNORECASE,
)
""" Names of elements she asks about every time, whatever the application and the yes she already has. """
APPROVED: set[tuple[str, str]] = set()
""" The turns the user let act in an application, each with that application. """
PROCESS_QUERY_LIMITED_INFORMATION: int = 0x1000


# Functions
def access(pid: int) -> tuple[str, bool]:
	""" The file name of the process's program in lower case, and whether she may use it. """
	app = executable(pid)
	return app, pid != os.getpid() and usable(app)


def usable(app: str) -> bool:
	return bool(Config.load().apps.get(app)) and app not in NEVER


def question(task: str, app: str, label: str, name: str) -> str | None:
	""" What the user is asked before the turn `task` acts on this element, None when their yes to the application covers it. """
	if SENSITIVE.search(label):
		return tr(
			f"{name} acts on a sensitive element in {app}: {label}",
			f"{name} agit sur un élément sensible dans {app} : {label}",
		)
	if task and (task, app) in APPROVED:
		return None
	return tr(
		f"{name} wants to act in {app} until the end of this task, starting with: {label}",
		f"{name} veut agir dans {app} jusqu'à la fin de cette tâche, en commençant par : {label}",
	)


def executable(pid: int) -> str:
	""" The program of a process as the config names it, ending in `.exe` on Linux too. """
	if sys.platform != "win32":
		try:
			return f"{Path(f'/proc/{pid}/exe').readlink().name.lower().removesuffix('-bin')}.exe"
		except OSError:
			return ""
	from ctypes import windll
	process = windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid)
	path = ctypes.create_unicode_buffer(1024)
	windll.kernel32.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(wintypes.DWORD(len(path))))
	windll.kernel32.CloseHandle(process)
	return Path(path.value).name.lower()

