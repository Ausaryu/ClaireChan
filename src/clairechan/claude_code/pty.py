""" A pseudo-terminal a program runs in, winpty's on Windows. """
# Imports
import sys
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from typing import Protocol

from clairechan.claude_code import terminal


# Classes
class Terminal(Protocol):
	""" What Claire uses of one. """
	pid: int
	closed: bool

	def isalive(self) -> bool: ...

	def read(self, size: int, /) -> str:
		""" What the program printed, waited for. Raises `EOFError` once it ended. """
		...

	def write(self, text: str, /) -> object: ...

	def setwinsize(self, rows: int, cols: int, /) -> object: ...

	def close(self, *, force: bool) -> None: ...


if sys.platform == "win32":
	from winpty import PtyProcess

	def spawn(
		argv: list[str], env: Mapping[str, str], lines: int, columns: int, cwd: str | None = None, *, echo: bool = True,
	) -> Terminal:
		if not echo:
			raise NotImplementedError("the console of Windows leaves the echo to its programs")
		return PtyProcess.spawn([*terminal.UTF8, *argv], cwd=cwd, env=dict(env), dimensions=(lines, columns))
else:
	import codecs
	import fcntl
	import os
	import pty
	import struct
	import subprocess
	import termios
	import threading

	class Opened:
		""" The program on the other end of `master`, in a session of its own whose terminal it is. """

		def __init__(self, argv: list[str], env: Mapping[str, str], size: tuple[int, int], cwd: str | None, *, echo: bool) -> None:
			self.decoder = codecs.getincrementaldecoder("utf-8")("replace")
			self.closed, self.closing = False, threading.Lock()
			self.master, slave = pty.openpty()
			try:
				self.setwinsize(*size)
				if not echo:
					modes = termios.tcgetattr(slave)
					modes[3] &= ~termios.ECHO
					termios.tcsetattr(slave, termios.TCSANOW, modes)
				# `setsid` gives it the terminal: code run here between a fork and its program may freeze a process with threads
				self.process = subprocess.Popen(
					["setsid", "--ctty", *argv], stdin=slave, stdout=slave, stderr=slave, env=dict(env), cwd=cwd,
				)
			except Exception:
				os.close(self.master)
				raise
			finally:
				os.close(slave)
			self.pid = self.process.pid

		@contextmanager
		def held(self) -> Generator[int]:
			""" A copy of `master`, which another thread may close meanwhile, its number then going to another file. """
			with self.closing:
				if self.master < 0:
					raise EOFError
				master = os.dup(self.master)
			try:
				yield master
			finally:
				os.close(master)

		def setwinsize(self, rows: int, cols: int) -> None:
			fcntl.ioctl(self.master, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

		def isalive(self) -> bool:
			return self.process.poll() is None

		def read(self, size: int) -> str:
			try:
				with self.held() as master:
					read = os.read(master, size)
			except OSError as error:
				raise EOFError from error
			if not read:
				raise EOFError
			return self.decoder.decode(read)

		def write(self, text: str) -> object:
			with self.held() as master:
				return os.write(master, text.encode())

		def close(self, *, force: bool) -> None:
			with self.closing:
				if self.closed:
					return
				self.closed = True
			if self.isalive():
				if force:
					self.process.kill()
				else:
					self.process.terminate()
			# Read meanwhile, as a program may write its last words before it ends
			self.process.wait()
			with self.closing:
				os.close(self.master)
				self.master = -1

	def spawn(
		argv: list[str], env: Mapping[str, str], lines: int, columns: int, cwd: str | None = None, *, echo: bool = True,
	) -> Terminal:
		return Opened(argv, env, (lines, columns), cwd, echo=echo)


# Functions
def release(ended: Terminal) -> None:
	""" Frees a terminal whose program ended, or ends it. """
	# pywinpty's close() does nothing once isalive() saw the end, which leaves its sockets to the garbage collector
	if sys.platform == "win32":
		ended.closed = False
	ended.close(force=True)

