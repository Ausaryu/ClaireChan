""" The files a message may take out of the PC: never one that may hold a key or a password. """
# Imports
import os
import re
import sys
from pathlib import Path

import msgspec

from clairechan.face.actions.discord.service import RefusedError
from clairechan.i18n import tr
from clairechan.paths import APP_DATA, CAPTURES

# Constants
FILES: int = 10
FILES_BYTES: int = 8 * 1024 * 1024
""" The most the files of a message weigh together, under the limit of a server without boosts. """
PLAIN_PATH: re.Pattern[str] = re.compile(
	r"[A-Za-z]:[\\/][^:*?\"<>|]+" if sys.platform == "win32" else r"/(?!/|(?:proc|sys|dev|run|etc|root)(?:/|$)).+",
)
""" A file of a drive of this PC: neither a network share, to which Windows would sign in, nor a device, nor a hidden stream.
On Linux, nor what tells of the system and its processes, whose environment holds the tokens. """
PRIVATE_NAME: re.Pattern[str] = re.compile(
	r"\.(?:env|envrc|npmrc|pypirc|netrc|git-credentials)(?:\..*)?|\.(?:ssh|gnupg|aws|azure|kube|docker|git|claude.*|codex.*)"
	r"|id_(?:rsa|dsa|ecdsa|ed25519).*|.*\.(?:env|pem|key|pfx|p12|ppk|kdbx|jks|keystore|ovpn|rdp)|.*(?:credential|secret|password|passwd).*",
	re.IGNORECASE,
)
""" The names of the files and folders that hold keys and passwords, never sent whatever the user is asked. """


# Functions
def attachments(given: str | None) -> list[str]:
	try:
		return msgspec.json.decode(given or "[]", type=list[str])
	except msgspec.DecodeError as error:
		raise RefusedError(tr("`attachments` is a list of paths.", "`attachments` est une liste de chemins.")) from error


def read_files(paths: list[str]) -> list[tuple[str, bytes]]:
	""" The name and the content of the files to send, each read once, after its path was checked. """
	if len(paths) > FILES:
		raise RefusedError(tr(f"A message has at most {FILES} files.", f"Un message a au plus {FILES} fichiers."))
	files: list[tuple[str, bytes]] = []
	left = FILES_BYTES
	for text in paths:
		path = sendable(text)
		try:
			with path.open("rb") as file:
				data = file.read(left + 1)
		except OSError as error:
			raise RefusedError(tr(f"{path} cannot be read.", f"{path} est illisible.")) from error
		left -= len(data)
		if left < 0:
			raise RefusedError(tr("These files weigh more than 8 MB.", "Ces fichiers pèsent plus de 8 Mo."))
		files.append((path.name, data))
	return files


def sendable(text: str) -> Path:
	""" The path of a file that may leave the PC.

	>>> sendable("//server/share/notes.txt")
	Traceback (most recent call last):
	...
	clairechan.face.actions.discord.service.RefusedError: Give the whole path of a file of this PC: //server/share/notes.txt
	"""
	if not PLAIN_PATH.fullmatch(text):
		raise RefusedError(tr(
			f"Give the whole path of a file of this PC: {text}", f"Donne le chemin entier d'un fichier de ce PC : {text}",
		))
	try:
		path = Path(text).resolve(strict=True)
	except OSError as error:
		raise RefusedError(tr(f"{text} does not exist.", f"{text} n'existe pas.")) from error
	# A link or a junction would show the user another file than the one sent
	if os.path.normcase(path) != os.path.normcase(os.path.normpath(text)):
		raise RefusedError(tr(f"{text} leads to {path}: give that path.", f"{text} mène à {path} : donne ce chemin."))

	# A picture the user pasted to her is theirs to send, though it lies in her folder
	pasted = path.parent == CAPTURES.resolve() and path.name.startswith("pasted-")
	if not pasted and (of_programs(path) or path.is_relative_to(APP_DATA) or any(PRIVATE_NAME.fullmatch(part) for part in path.parts)):
		raise RefusedError(tr(
			f"{path} may hold passwords or keys, so it is never sent.",
			f"{path} peut contenir des mots de passe ou des clés, il n'est jamais envoyé.",
		))
	return path


def of_programs(path: Path) -> bool:
	""" Whether it lies where the programs of the user keep their data: `AppData`, or a hidden folder of their home on Linux. """
	home = Path.home()
	if sys.platform == "win32":
		return path.is_relative_to(home / "AppData") and not path.is_relative_to(home / "AppData" / "Local" / "Temp")
	return path.is_relative_to(home) and any(part.startswith(".") for part in path.relative_to(home).parts)

