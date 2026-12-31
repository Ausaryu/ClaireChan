""" The files a session of the hub's machine sends on Discord. """
# Imports
from pathlib import Path
from typing import TYPE_CHECKING

from clairechan.discord_bot.private_names import PRIVATE_NAME
from clairechan.discord_bot.refusals import RefusedError
from clairechan.hub.discord import choices

if TYPE_CHECKING:
	from clairechan.hub.discord.service import DiscordService


# Functions
def local_files(service: DiscordService, paths: list[str], machine: str) -> list[tuple[str, bytes]]:
	""" The names and contents of the files at `paths`, never one that may hold a key or a password. """
	if paths and machine != "server":
		raise RefusedError("Only a session that runs on the server sends files: write the text alone, or have the user drop the file.")
	if len(paths) > choices.FILES:
		raise RefusedError(f"A message has at most {choices.FILES} files.")
	files: list[tuple[str, bytes]] = []
	for given in paths:
		path = Path(given)
		if not path.is_absolute() or not path.is_file():
			raise RefusedError(f"Give the whole path of a file: {given}")
		if is_private(service, path):
			raise RefusedError(f"{given} may hold passwords or keys, so it is never sent.")
		if path.stat().st_size > choices.FILES_BYTES:
			raise RefusedError("These files weigh more than 8 MB.")
		files.append((path.name, path.read_bytes()))
	if sum(len(data) for _, data in files) > choices.FILES_BYTES:
		raise RefusedError("These files weigh more than 8 MB.")
	return files


def is_private(service: DiscordService, path: Path) -> bool:
	""" Whether a file has the name of a secret, or lies in the folder of the hub, with the token of the bot and the logins.

	Where a link leads counts too. What Discord gave the bot may go back there.
	"""
	real = path.resolve()
	if any(PRIVATE_NAME.fullmatch(part) for part in (*path.parts, *real.parts)):
		return True
	if real.is_relative_to((service.kept.folder / "files").resolve()):
		return False
	own = service.hub.store.path.parent
	# A second name of the same file, which no link tells of
	token = service.kept.folder / "token"
	return real.is_relative_to(own.resolve()) or (token.exists() and real.samefile(token))

