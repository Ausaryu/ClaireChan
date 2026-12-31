""" The programs installed on the computer, found through the Start menu shortcuts. """
# Imports
import os
import sys
from pathlib import Path

from clairechan.i18n import tr

# Constants
START_MENUS: tuple[Path, ...] = (
	Path(os.environ.get("PROGRAMDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
	Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
)
""" Where the installers put their shortcuts, for every user and for the current one. """


# Functions
def launch(name: str) -> str:
	""" Opens the program whose Start menu shortcut has `name` in its own, the closest name first. """
	if sys.platform != "win32":
		from clairechan.linux import programs
		opened = programs.launch(name)
		return tr(f"Opening {opened}.", f"J'ouvre {opened}.") if opened else missing(name)
	wanted = name.lower()
	links = (link for menu in START_MENUS for link in menu.rglob("*.lnk") if wanted in link.stem.lower())
	shortcuts = sorted(links, key=lambda link: len(link.stem))
	if not shortcuts:
		return missing(name)
	os.startfile(shortcuts[0])
	return tr(f"Opening {shortcuts[0].stem}.", f"J'ouvre {shortcuts[0].stem}.")


def missing(name: str) -> str:
	return tr(f"I can't find a program called {name}.", f"Je ne trouve pas de programme {name}.")

