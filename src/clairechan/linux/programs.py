""" The programs of the desktop, by their launchers, hers among them. """
# Imports
import configparser
import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

# Constants
APP_ID: str = "io.github.clairechan.ClaireChan"
""" The name of her launcher, by which the desktop knows her windows and keeps her shortcuts. """
DATA: Path = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
AUTOSTART: Path = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "autostart" / f"{APP_ID}.desktop"
LAUNCHER: Path = DATA / "applications" / f"{APP_ID}.desktop"
COMMAND: Path = Path(sys.prefix) / "bin" / "clairechan"
ENTRY: str = "Desktop Entry"


# Functions
def folders() -> list[Path]:
	shared = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
	return [each / "applications" for each in (DATA, *map(Path, shared.split(":")))]


def installed(places: list[Path]) -> Iterator[tuple[str, Path]]:
	""" Each program the menu shows with its name, in the user's language and in English. """
	language = os.environ.get("LANG", "")[:2]
	for launcher in (each for place in places for each in place.rglob("*.desktop")):
		entry = configparser.ConfigParser(interpolation=None, strict=False)
		try:
			entry.read(launcher, encoding="utf-8")
			held = entry[ENTRY]
		except (OSError, KeyError, UnicodeDecodeError, configparser.Error):
			continue
		if held.get("NoDisplay", "").lower() != "true" and held.get("Hidden", "").lower() != "true":
			for name in dict.fromkeys((held.get(f"Name[{language}]"), held.get("Name"))):
				if name:
					yield name, launcher


def launch(name: str, places: list[Path] | None = None) -> str:
	""" Opens the program whose name holds `name`, the closest one, and returns its name, empty when there is none. """
	found = sorted((each for each in installed(places or folders()) if name.lower() in each[0].lower()), key=lambda each: len(each[0]))
	if not found:
		return ""
	run(["gio", "launch", str(found[0][1])])
	return found[0][0]


def open_file(path: Path) -> None:
	run(["xdg-open", str(path)])


def run(command: list[str]) -> None:
	subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def write_launcher(icon: Path, path: Path = LAUNCHER) -> None:
	""" Writes her launcher, in the menu of the desktop or among what it starts at sign-in, unless it is there as it should be. """
	text = (
		f"[{ENTRY}]\nType=Application\nName=ClaireChan\nComment=Claire, a voice assistant for Claude Code\n"
		f'Exec="{COMMAND}"\nIcon={icon}\nTerminal=false\nCategories=Utility;\nStartupWMClass={APP_ID}\n'
	)
	if not path.exists() or path.read_text(encoding="utf-8") != text:
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_text(text, encoding="utf-8")

