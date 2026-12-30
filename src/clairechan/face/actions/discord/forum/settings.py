""" The forums she answers in, and how she does in each server: what the menu changes and the bot reads again at each message. """
# Imports
import re
import time
from enum import StrEnum
from pathlib import Path

import msgspec
import stouputils as stp

from clairechan.face.actions.discord.reading import EPOCH_MS
from clairechan.paths import APP_DATA

# Constants
FILE: Path = APP_DATA / "discord" / "forums.json"
PROMPT: Path = APP_DATA / "discord" / "forum_prompt.txt"
""" What the user adds to the prompt of every server. """
LINK: re.Pattern[str] = re.compile(r"https://(?:(?:ptb|canary)\.)?discord(?:app)?\.com/channels/(\d+)/(\d+)/?")


# Classes
class Mode(StrEnum):
	OFF = "off"
	PASSIVE = "passive"
	""" She answers who calls her. """
	ACTIVE = "active"
	""" She also reads each post once it is calm, and chooses whether to answer. """


class Forum(msgspec.Struct, frozen=True):
	id: int
	name: str
	since: int
	""" The id a message had when the forum was added: she answers nothing older. """


class Guild(msgspec.Struct, frozen=True):
	""" A server with the forums she answers in. """
	id: int
	name: str
	forums: tuple[Forum, ...] = ()
	mode: Mode = Mode.PASSIVE
	account: str = ""
	""" The Claude account she answers on, the first one when empty. """
	model: str = "sonnet"
	effort: str = "medium"
	hourly: int = 20
	""" The most replies in an hour. """
	acts: bool = False
	""" Whether she acts on this PC, at the word of its owner or, for others, after a yes on the PC. """


# Functions
def load() -> list[Guild]:
	return msgspec.json.decode(FILE.read_bytes(), type=list[Guild]) if FILE.exists() else []


def save(changed: Guild) -> None:
	""" Puts a server in place of the one with its id, and drops one without a forum left. Only the menu calls it. """
	kept = {guild.id: guild for guild in load()} | {changed.id: changed}
	stp.json_dump(msgspec.to_builtins([guild for guild in kept.values() if guild.forums]), FILE)


def change(guild: int, key: str, value: str) -> None:
	""" Changes one setting of a server, as the menu gives it, on top of those changed since the menu opened. """
	for known in load():
		if known.id == guild:
			save(msgspec.convert(msgspec.to_builtins(known) | {key: value}, Guild, strict=False))


def add(server: Guild, forum: Forum) -> None:
	""" Lets her in a forum. Its server keeps the settings it had. """
	guild = next((guild for guild in load() if guild.id == server.id), server)
	others = tuple(known for known in guild.forums if known.id != forum.id)
	save(msgspec.structs.replace(guild, name=server.name, forums=(*others, forum)))


def remove(guild: int, forum: int) -> None:
	for known in load():
		if known.id == guild:
			save(msgspec.structs.replace(known, forums=tuple(kept for kept in known.forums if kept.id != forum)))


def of_forum(forum: int) -> tuple[Guild, Forum] | None:
	""" A forum she may answer in, with its server, None for any other channel. """
	return next(((guild, known) for guild in load() for known in guild.forums if known.id == forum), None)


def acts(forum: int) -> bool:
	""" Whether she may act on this PC for a forum as the menu has it now. """
	return bool(place := of_forum(forum)) and place[0].acts


def linked(link: str) -> tuple[int, int] | None:
	""" The server and the channel of what *Copy Link* gives.

	>>> linked(" https://discord.com/channels/12/34 "), linked("https://discord.com/channels/12/34/56"), linked("https://example.com/12/34")
	((12, 34), None, None)
	"""
	found = LINK.fullmatch(link.strip())
	return (int(found[1]), int(found[2])) if found else None


def id_at(at: float) -> int:
	""" The id a message sent at this time has, or the first one after it.

	>>> id_at(EPOCH_MS / 1000 + 1) >> 22
	1000
	"""
	return (int(at * 1000) - EPOCH_MS) << 22


def id_now() -> int:
	return id_at(time.time())


def local_prompt() -> str:
	return PROMPT.read_text(encoding="utf-8").strip() if PROMPT.exists() else ""

