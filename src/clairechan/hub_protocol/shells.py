""" The terminals the user types in from the hub's page, one per conversation, on the machine that holds it:
the same on the PC and on a runner. """
# Imports
import contextlib
import os
import queue
import re
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import assert_never

import stouputils as stp

from clairechan.claude_code import pty
from clairechan.hub_protocol import shell_asks

# Constants
KEPT_CHARS: int = 200_000
""" How much of what a shell printed is kept, for a page that opens it again. """
TOLD_CHARS: int = 10_000
""" How much of the end of a command's output its session is told. """
SUDO: str = r'''
trap : INT
printf '\033]7777;asked\007%s\n\n' "$1"
sudo -kn sh -c : 2>/dev/null && { printf 'Enter: run, Ctrl+C: cancel '; read -r _ || exit; }
sudo -k sh -c 'printf "\033]7777;began\007"; eval "$1"' sh "$1"
printf '\033]7777;%s\007' "$?"
'''
""" Runs `$1` as root, then ends, which closes the terminal.
`sudo -k` asks the password whatever was typed before: it is the user's word for this command, given by Enter where sudo asks none.
The marks, which a terminal does not show, tell where it starts, when the command began, the password being behind, and its exit code.
Its terminal echoes nothing: a password typed too soon, or on two devices, never reaches the session. """
ASKED: str = "\x1b]7777;asked\x07"
BUSY: str = "A program still runs in the terminal of this conversation. Ask the user to end it."
REFUSED: str = "The password was not given, or was refused."
CLOSED: str = "The user closed the terminal before it ended."
BEGAN: str = "\x1b]7777;began\x07"
ENDED: re.Pattern[str] = re.compile(r"\x1b\]7777;(\d+)\x07")
MARKS: re.Pattern[str] = re.compile(r"\x1b\]7777;\w+\x07")
CONTROLS: re.Pattern[str] = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|[^\n]*\r(?!\n)")
""" The titles a program gives its terminal, and what a progress bar wrote over. """
STARS: re.Pattern[str] = re.compile(r"\*+(?=[\x08\r\n]|$)|\x08 \x08")
""" What sudo-rs shows of a password typed, and rubs out: its length. """


# Classes
# Changed by its reading thread, under the lock of `Shells`
@dataclass
class Shell:
	terminal: pty.Terminal
	typed: queue.SimpleQueue[str | None] = field(default_factory=queue.SimpleQueue[str | None])
	""" What the user typed, `None` once it ends: a program that reads nothing holds a long paste, but not the hub's messages. """
	printed: str = ""
	command: str = ""
	""" The command run as root whose end its session waits for, empty once it is told. """
	began: bool = False


class Shells:
	""" The shells of a machine, each read and written on threads of its own. `tell` is called under the lock, so that what a shell
	printed arrives once and in order. """

	def __init__(self, tell: Callable[[shell_asks.Printed], object]) -> None:
		self.tell = tell
		self.live: dict[str, Shell] = {}
		self.lock = threading.Lock()

	def on_message(self, message: shell_asks.Ask) -> None:
		conversation = message.conversation
		match message.asked:
			case shell_asks.Opened():
				self.open(conversation, message.cwd, message.asked)
			case shell_asks.Typed(text=text):
				with self.lock:
					if shell := self.live.get(conversation):
						shell.typed.put(text)
					else:
						# The page missed its end, as when this machine started again
						self.tell(shell_asks.Printed(conversation, "", ended=True))
			case shell_asks.Closed():
				self.close(conversation)
			case shell_asks.Sudo(command=command):
				with self.lock:
					self.sudo(conversation, message.cwd, command)
			case _:
				assert_never(message.asked)

	def close(self, conversation: str) -> None:
		with self.lock:
			if shell := self.live.get(conversation):
				self.end(conversation, shell)

	def open(self, conversation: str, cwd: str, asked: shell_asks.Opened) -> None:
		""" Resizes the conversation's shell, started if it has none and a `new` one is asked, and tells all it printed. """
		with self.lock:
			if shell := self.live.get(conversation):
				shell.terminal.setwinsize(asked.lines, asked.columns)
			elif not asked.new:
				self.tell(shell_asks.Printed(conversation, "", ended=True))
				return
			else:
				program = "powershell" if sys.platform == "win32" else os.environ.get("SHELL") or "sh"
				try:
					shell = self.start(conversation, cwd, [program], asked.lines, asked.columns)
				except OSError as error:
					self.tell(shell_asks.Printed(conversation, f"{error}\r\n", reset=True, ended=True))
					return
			self.tell(shell_asks.Printed(conversation, shell.printed, reset=True))

	def start(
		self, conversation: str, cwd: str, program: list[str], lines: int = 24, columns: int = 80, *, echo: bool = True,
	) -> Shell:
		folder = cwd if cwd and Path(cwd).is_dir() else str(Path.home())
		env = {**os.environ, "TERM": "xterm-256color"}
		if sys.platform != "win32":
			# Started in the background, this process ignores Ctrl+C, and so would all it starts
			program = ["env", "--default-signal=INT", *program]
		shell = self.live[conversation] = Shell(pty.spawn(program, env, lines, columns, folder, echo=echo))
		threading.Thread(target=self.read, args=(conversation, shell), daemon=True).start()
		threading.Thread(target=write, args=(shell,), daemon=True).start()
		return shell

	def sudo(self, conversation: str, cwd: str, command: str) -> None:
		""" Runs a command as root in a terminal that takes the place of the conversation's, unless the user is using that one. """
		if sys.platform == "win32":
			self.tell_ran(conversation, command, why="This machine runs Windows, which has no sudo.")
			return
		if (old := self.live.get(conversation)) and (old.command or not idle(old.terminal.pid)):
			self.tell_ran(conversation, command, why=BUSY)
			return

		if old:
			del self.live[conversation]
			release(old)
		try:
			shell = self.start(conversation, cwd, ["sh", "-c", SUDO, "sh", command], echo=False)
		except OSError as error:
			self.tell_ran(conversation, command, why=f"The terminal could not start: {error}")
			return
		shell.command = command
		# What the user did in the terminal before stays above
		shell.printed = MARKS.sub("", old.printed) + "\r\n" if old else ""
		self.tell(shell_asks.Printed(conversation, shell.printed, reset=True))

	def tell_ran(self, conversation: str, command: str, code: int | None = None, output: str = "", why: str = "") -> None:
		self.tell(shell_asks.Printed(conversation, "", ran=shell_asks.Ran(command, code, output, why)))

	def tell_unfinished(self, conversation: str, shell: Shell, why: str) -> None:
		""" Tells the session why its command did not end, with what its terminal showed, but for what the user did there before. """
		_, mark, printed = shell.printed.rpartition(BEGAN if shell.began else ASKED)
		if not shell.began:
			printed = STARS.sub("", printed)
		# Without its mark, all is what came before, unless the command printed more than is kept
		self.tell_ran(conversation, shell.command, output=plain(printed) if mark or shell.began else "", why=why)

	def read(self, conversation: str, shell: Shell) -> None:
		try:
			while True:
				text = shell.terminal.read(65536)
				with self.lock:
					if self.live.get(conversation) is not shell:
						return
					shell.printed = (shell.printed + text)[-KEPT_CHARS:]
					self.tell(shell_asks.Printed(conversation, text))
					self.follow(conversation, shell)
		except (EOFError, OSError):
			pass
		with self.lock:
			# Closed by the user, it may have left its place to a new one
			if self.live.get(conversation) is shell:
				self.end(conversation, shell)

	def follow(self, conversation: str, shell: Shell) -> None:
		""" Tells the session once the command it had run as root ended, with what it printed since the password. """
		if not shell.command:
			return
		shell.began = shell.began or BEGAN in shell.printed
		if ended := ENDED.search(shell.printed):
			if shell.began:
				self.tell_ran(conversation, shell.command, int(ended[1]), plain(shell.printed[:ended.start()].rpartition(BEGAN)[2]))
			else:
				self.tell_unfinished(conversation, shell, REFUSED)
			shell.command = ""

	def end(self, conversation: str, shell: Shell) -> None:
		""" Ends a shell and tells so, under the lock. """
		if shell.command:
			self.tell_unfinished(conversation, shell, CLOSED)
		del self.live[conversation]
		release(shell)
		self.tell(shell_asks.Printed(conversation, "", ended=True))


# Functions
def write(shell: Shell) -> None:
	with contextlib.suppress(OSError, EOFError):
		while (text := shell.typed.get()) is not None:
			shell.terminal.write(text)


def release(shell: Shell) -> None:
	shell.typed.put(None)
	pty.release(shell.terminal)


def idle(pid: int) -> bool:
	""" Whether a shell waits for a command: its own process group is then the one its terminal has in front. """
	fields = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()
	return fields[2] == fields[5]


def plain(printed: str) -> str:
	""" The end of what a program printed, as its terminal leaves it.

	>>> plain("\\x1b]2;title\\x07\\x1b[32mok\\x1b[0m\\r\\n10 %\\r100 %\\r\\n")
	'ok\\n100 %'
	"""
	return CONTROLS.sub("", re.sub(r"\r+\n", "\n", stp.remove_ansi(printed))).strip()[-TOLD_CHARS:]

