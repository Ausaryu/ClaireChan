""" The files of Discord saved on the PC when the user asks for it: never opened, run nor extracted, as anyone may have sent them. """
# Imports
import http.client
import ntpath
import re
import shutil
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from PySide6.QtCore import QStandardPaths

from clairechan.discord_bot.history import Attached
from clairechan.discord_bot.refusals import RefusedError
from clairechan.face.actions.discord.reading import described, found, told
from clairechan.face.actions.discord.sending import Arguments, number, refusing
from clairechan.face.actions.discord.service import SERVICE
from clairechan.i18n import tr

# Constants
DOWNLOADS: Path = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation))
BYTES: int = 100 * 1024 * 1024
""" The largest file saved. """
SAVED_S: float = 75.0
""" How long a file may take, link included, within the 90 s a tool call has. """
STALLED_S: float = 10.0
PIECE: int = 256 * 1024
AGENT: str = "ClaireChan"
""" What the download says it is: Discord refuses the name `urllib` gives itself. """
STEM_CHARS: int = 80
SUFFIX_CHARS: int = 20
FROM_THE_INTERNET: str = "[ZoneTransfer]\nZoneId=3\n"
""" What a browser writes beside a file it saved, for Windows to warn before it runs and Office to open it protected. """
UNOPENED: str = (
	"Saved, neither opened nor checked. Give the user its path. Never open, run or extract it unless they ask for that very thing."
)


# Functions
@refusing
def download(arguments: Arguments) -> str:
	until = time.monotonic() + SAVED_S
	message, file = found(number(arguments, "message"), number(arguments, "attachment"))
	if file.size > BYTES:
		raise RefusedError(tr("This file weighs more than 100 MB.", "Ce fichier pèse plus de 100 Mo."))
	link, _ = SERVICE.ask(lambda bot: bot.attachment(message, file.id, read=False))
	return told(attachment=described(file), path=str(saved(file, link, until)), advice=UNOPENED)


def saved(file: Attached, link: str, until: float) -> Path:
	""" Writes a file in a new folder of the user's downloads, which goes away with what it holds when anything fails. """
	try:
		folder = Path(tempfile.mkdtemp(prefix=time.strftime("discord-%Y-%m-%d-"), dir=DOWNLOADS))
	except OSError as error:
		raise RefusedError(tr(f"Nothing can be written in {DOWNLOADS}.", f"Impossible d'écrire dans {DOWNLOADS}.")) from error
	try:
		path = folder / safe_name(file.name, file.id)
		# The mark comes first, so that the file is never there without it, and a mode that creates the file would erase it
		if sys.platform == "win32":
			Path(f"{path}:Zone.Identifier").write_text(FROM_THE_INTERNET, encoding="ascii")
		else:
			path.touch()
		fetch(link, path, file.size, until)
	except BaseException as error:
		shutil.rmtree(folder, ignore_errors=True)
		if isinstance(error, OSError | http.client.HTTPException):
			raise RefusedError(tr(
				"The file could not be downloaded, and nothing was kept.",
				"Le fichier n'a pas pu être téléchargé, rien n'a été gardé.",
			)) from error
		raise
	return path


def fetch(link: str, path: Path, size: int, until: float) -> None:
	request = urllib.request.Request(link, headers={"User-Agent": AGENT})
	left = size
	with urllib.request.urlopen(request, timeout=STALLED_S) as response, path.open("r+b") as file:
		# `read1` gives what came, where `read` would wait for a whole piece however slowly it drips
		while piece := response.read1(PIECE):
			left -= len(piece)
			if left < 0:
				break
			if time.monotonic() > until:
				raise RefusedError(tr(
					"The file takes too long to download, and nothing was kept.",
					"Le fichier est trop long à télécharger, rien n'a été gardé.",
				))
			file.write(piece)
	if left:
		raise RefusedError(tr(
			"The file does not have the size Discord tells, so nothing was kept.",
			"Le fichier n'a pas la taille annoncée par Discord, rien n'a été gardé.",
		))


def safe_name(name: str, number: int) -> str:
	""" The name a file is saved under, whatever its sender wrote.

	It holds no folder, no hidden stream, no device of Windows, and no character that would show another extension than its own.

	>>> safe_name("../../report.pdf", 1), safe_name("C:\\\\Windows\\\\a.zip", 1), safe_name("a.txt:hidden.exe", 1)
	('report.pdf', 'a.zip', 'a.txt_hidden.exe')
	>>> safe_name("nul.txt", 1), safe_name("photo\\u202egpj.exe. ", 1), safe_name("..", 1), safe_name("", 1)
	('_nul.txt', 'photo_gpj.exe', '1', '1')
	>>> safe_name("a" * 300 + ".tar", 1) == "a" * 80 + ".tar"
	True
	"""
	last = re.split(r"[\\/]", name)[-1]
	plain = Path("".join(char if char.isprintable() and char not in '<>:"|?*' else "_" for char in last).strip(". "))
	short = f"{plain.stem[:STEM_CHARS]}{plain.suffix[:SUFFIX_CHARS]}".strip(". ") or str(number)
	return f"_{short}" if ntpath.isreserved(short) else short

