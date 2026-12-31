""" Where a file dropped into the hub's page lies, and showing one in the file manager. """
# Imports
import os
import subprocess
import time
import xml.etree.ElementTree as ElementTree
from collections.abc import Callable, Iterator
from pathlib import Path
from urllib.parse import unquote, urlsplit

from jeepney import DBusAddress
from stouputils.typing import is_generic_instance

from clairechan.linux.bus import ask

# Constants
MANAGER: DBusAddress = DBusAddress("/org/freedesktop/FileManager1", "org.freedesktop.FileManager1", "org.freedesktop.FileManager1")
PROPERTIES: DBusAddress = MANAGER.with_interface("org.freedesktop.DBus.Properties")
RECENT: Path = Path.home() / ".local" / "share" / "recently-used.xbel"
SEARCH_S: float = 6.0
""" How long the home folder is searched, well within what a user waits for after a drop. """
SKIPPED: frozenset[str] = frozenset({"node_modules", "__pycache__", "snap"})


# Functions
def shown() -> list[Path]:
	""" The folders a drag starts from: those the file manager shows, where it tells, then the desktop and the downloads. """
	told = ask(PROPERTIES, "Get", "ss", MANAGER.interface, "OpenLocations")
	places = told[0] if told else None
	opened = places[1] if is_generic_instance(places, tuple[str, list[str]]) else []
	folders = [each for uri in opened if (each := local(uri))]
	return list(dict.fromkeys([*folders, *(user_folder(name) for name in ("DESKTOP", "DOWNLOAD")), Path.home()]))


def roots() -> list[Path]:
	""" The home folder, then the disks the user opened. """
	home = Path.home()
	return [each for each in (home, Path("/run/media") / home.name, Path("/media") / home.name, Path("/mnt")) if each.is_dir()]


def recent(book: Path = RECENT) -> list[Path]:
	""" The files the user's programs opened lately, the last ones first. """
	try:
		marks = ElementTree.parse(book).getroot().findall("bookmark")
	except (OSError, ElementTree.ParseError):
		return []
	marks.sort(key=lambda mark: mark.get("modified", ""), reverse=True)
	return [path for mark in marks if (path := local(mark.get("href", "")))]


def local(uri: str) -> Path | None:
	"""
	>>> local("file:///home/me/un%20plan.pdf"), local("sftp://host/plan.pdf")
	(PosixPath('/home/me/un plan.pdf'), None)
	"""
	parts = urlsplit(uri)
	return Path(unquote(parts.path)) if parts.scheme == "file" else None


def user_folder(name: str) -> Path:
	try:
		told = subprocess.run(["xdg-user-dir", name], capture_output=True, text=True, check=False).stdout.strip()
	except OSError:
		told = ""
	return Path(told) if told else Path.home()


def searched(found: Callable[[Path], bool], root: Path, limit_s: float = SEARCH_S) -> Path | None:
	""" The first file or folder below `root` that `found` takes, the nearest ones first, hidden folders left out. """
	deadline = time.monotonic() + limit_s
	for path in below(root):
		if found(path):
			return path
		if time.monotonic() > deadline:
			return None
	return None


def below(root: Path) -> Iterator[Path]:
	level = [str(root)]
	while level:
		deeper: list[str] = []
		for folder in level:
			try:
				entries = list(os.scandir(folder))
			except OSError:
				continue
			for entry in entries:
				yield Path(entry.path)
				if entry.name[0] != "." and entry.name not in SKIPPED and entry.is_dir(follow_symlinks=False):
					deeper.append(entry.path)
		level = deeper


def reveal(path: Path) -> bool:
	""" Has the file manager show a file, selected. """
	return ask(MANAGER, "ShowItems", "ass", [path.as_uri()], "") is not None

