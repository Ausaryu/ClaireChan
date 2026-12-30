""" A pseudo-terminal a program runs in, winpty's on Windows. """
# Imports
import sys
from collections.abc import Mapping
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

	def spawn(argv: list[str], env: Mapping[str, str], lines: int, columns: int, cwd: str | None = None) -> Terminal:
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

		def __init__(self, argv: list[str], env: Mapping[str, str], lines: int, columns: int, cwd: str | None) -> None:
			self.decoder = codecs.getincrementaldecoder("utf-8")("replace")
			self.closed, self.closing = False, threading.Lock()
			self.master, slave = pty.openpty()
			self.setwinsize(lines, columns)
			try:
				# `setsid` gives it the terminal: code run here between a fork and its program may freeze a process with threads
				self.process = subprocess.Popen(
					["setsid", "--ctty", *argv], stdin=slave, stdout=slave, stderr=slave, env=dict(env), cwd=cwd,
				)
			except OSError:
				os.close(self.master)
				raise
			finally:
				os.close(slave)
			self.pid = self.process.pid

		def setwinsize(self, rows: int, cols: int) -> None:
			fcntl.ioctl(self.master, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

		def isalive(self) -> bool:
			return self.process.poll() is None

		def read(self, size: int) -> str:
			try:
				read = os.read(self.master, size)
			except OSError as error:
				raise EOFError from error
			if not read:
				raise EOFError
			return self.decoder.decode(read)

		def write(self, text: str) -> object:
			return os.write(self.master, text.encode())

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
				self.process.wait()
				os.close(self.master)

	def spawn(argv: list[str], env: Mapping[str, str], lines: int, columns: int, cwd: str | None = None) -> Terminal:
		return Opened(argv, env, lines, columns, cwd)


# Functions
def release(ended: Terminal) -> None:
	""" Frees a terminal whose program ended, or ends it. """
	# pywinpty's close() does nothing once isalive() saw the end, which leaves its sockets to the garbage collector
	if sys.platform == "win32":
		ended.closed = False
	ended.close(force=True)

