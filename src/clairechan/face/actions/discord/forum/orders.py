""" What she does on this PC for a forum: whose word is enough, and what the user is asked on the PC for anyone else.

The session that answers others has no tool: it can only name one file or one command at the end of its answer.
ClaireChan shows it on the PC, and carries it out itself after a yes. Nothing written on Discord can answer.
"""
# Imports
import asyncio
import re
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

import discord
import stouputils as stp

from clairechan.claude_code import NO_WINDOW, environment
from clairechan.conversations.permission import mask_text
from clairechan.face.actions.discord.history import Message
from clairechan.face.actions.discord.service import SERVICE

# Constants
FILE: str = "file"
ORDER: re.Pattern[str] = re.compile(r"^\[(file|run)\][ \t]+(\S.*?)[ \t]*$\n?", re.MULTILINE)
ORDER_CHARS: int = 1000
""" The longest call shown, as the user must see all of what they allow. """
ANSWER_S: float = 600.0
""" How long the user has to answer on the PC: the user wants no answer to be a no. """
RUN_S: float = 120.0
OUTPUT_CHARS: int = 20_000
SHELL_NAME: str = "PowerShell" if sys.platform == "win32" else "Bash"
SHELL: tuple[str, ...] = (
	("powershell", "-NoProfile", "-NonInteractive", "-OutputFormat", "Text", "-Command") if sys.platform == "win32"
	else ("bash", "--noprofile", "--norc", "-c")
)
""" Not `-EncodedCommand` for PowerShell, which mixes the errors and the progress with the output as XML. """
SHELL_ENCODING: str = "oem" if sys.platform == "win32" else "utf-8"


# Classes
@dataclass(frozen=True)
class Order:
	kind: str
	""" `file` to post one, `run` for a command of `SHELL`. """
	what: str


@dataclass(frozen=True)
class Request:
	""" An order that waits for the user, with where it comes from. """
	server: str
	forum: str
	post: str
	authors: str
	order: Order
	answer: Callable[[bool], object]
	""" Called on any thread, only its first answer counting. """


class Desk:
	""" Asks the user on the PC, one request at a time, so that nobody fills the screen with them. """

	def __init__(self) -> None:
		self.asking = False

	async def agreed(self, room: discord.Thread, callers: Sequence[Message], order: Order) -> bool:
		""" Whether the user said yes on the PC, False without an answer. """
		if self.asking or not is_shown_whole(order):
			return False
		loop = asyncio.get_running_loop()
		found = loop.create_future()

		def settle(answer: bool) -> None:  # noqa: FBT001
			if not found.done():
				found.set_result(answer)

		request = Request(
			room.guild.name, room.parent.name if room.parent else "", room.name,
			", ".join(dict.fromkeys(f"{message.name} ({message.author})" for message in callers)), order,
			lambda allowed: loop.call_soon_threadsafe(settle, allowed),
		)
		self.asking = True
		try:
			SERVICE.asked.emit(request)
			with SERVICE.doing(room.id, "waits"):
				async with asyncio.timeout(ANSWER_S):
					return await found
		except TimeoutError:
			return False
		finally:
			self.asking = False
			SERVICE.dropped.emit(request)


# Functions
async def owner(client: discord.Client) -> int:
	""" The Discord id of who owns the application of the bot, as Discord tells it, 0 when it tells none. """
	application = await client.application_info()
	return (application.team.owner_id or 0) if application.team else application.owner.id


def is_from(user: int, me: int, calls: Sequence[Message], messages: Sequence[Message]) -> bool:
	""" Whether a turn is that of `user` alone: they wrote every call, and nobody but her wrote since the first one. """
	return bool(user and calls) and all(
		message.author == user and not message.bot
		for message in [*calls, *messages] if message.id >= calls[0].id and message.author != me
	)


def taken(answer: str) -> tuple[str, list[Order]]:
	""" An answer without its orders, and those.

	>>> taken("Here it is.\\n[file] C:\\\\a b.png\\n")
	('Here it is.', [Order(kind='file', what='C:\\\\a b.png')])
	>>> taken("Write `[file] x` alone")
	('Write `[file] x` alone', [])
	"""
	return ORDER.sub("", answer).strip(), [Order(found[1], found[2]) for found in ORDER.finditer(answer)]


def is_shown_whole(order: Order) -> bool:
	""" Whether the user can see all of an order: neither too long, nor with a character that hides or turns others around.

	>>> is_shown_whole(Order("run", "Get-Date")), is_shown_whole(Order("run", "Get-Date \\u202e x"))
	(True, False)
	"""
	return len(order.what) <= ORDER_CHARS and order.what.isprintable()


async def run(command: str) -> str:
	""" What a command of `SHELL` the user allowed prints, without what looks like a secret. """
	process = await asyncio.create_subprocess_exec(
		*SHELL, command, cwd=Path.home(), env=environment(),
		stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=NO_WINDOW,
	)
	try:
		async with asyncio.timeout(RUN_S):
			output, _ = await process.communicate()
	except TimeoutError:
		return f"Stopped after {RUN_S:.0f} s"
	finally:
		if process.returncode is None:
			await asyncio.to_thread(stp.kill_process_tree, process.pid)
			await process.wait()
	return mask_text(output.decode(SHELL_ENCODING, errors="replace"))[:OUTPUT_CHARS]

