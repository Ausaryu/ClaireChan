""" Plays an interactive `claude` in a pseudo-terminal: the screen a test gives it, then its prompt box and what is typed there. """
# Imports
import queue
from typing import ClassVar, Self

from clairechan.claude_code import terminal, typist

# Constants
BOX: str = f"\x1b[2J\x1b[H{terminal.RULE * 3}{{}}{terminal.RULE * 3}\r\n{{}} {{}}\r\n{terminal.RULE * 9}\r\n"


# Classes
class FakeTerminal:
	""" Keeps in `keys` all that is written to it, and in `sent` the texts its box took. """

	def __init__(self, missed: int = 0) -> None:
		self.output: queue.Queue[str | None] = queue.Queue()
		self.keys: list[str] = []
		self.sent: list[str] = []
		self.box: str | None = None
		self.missed = missed
		""" How many Enters it misses, as a busy Claude Code does. """

	def show_box(self, held: str = "") -> None:
		""" Draws its box, only its last rows when it is tall. """
		self.box = held
		rows = held.split("\n")
		more = f" ^ {len(rows) - 20} more " if len(rows) > 20 else ""
		self.output.put(BOX.format(more, " " if more else ">", "\r\n".join(rows[-20:])))

	def read(self, _size: int) -> str:
		if (text := self.output.get()) is None:
			raise EOFError
		return text

	def write(self, text: str) -> None:
		self.keys.append(text)
		if self.box is None or text == terminal.ESCAPE:
			return
		if text == terminal.ENTER and self.missed:
			self.missed -= 1
		elif text == terminal.ENTER:
			self.sent.append(self.box)
			self.show_box()
		elif text.startswith("\x1b[200~"):
			self.show_box(f"{typist.PASTED}1 +59 lines]")
			self.box = typist.UNTYPED.sub("", text)
		elif text == typist.CLEAR:
			self.show_box("\n".join(self.box.split("\n")[:-20]))
		else:
			self.show_box(self.box + text)

	def close(self, *, force: bool = False) -> None:
		self.output.put(None)


class FakePty(FakeTerminal):
	""" Stands in for the class the app runs `claude --remote-control` with. """
	spawned: ClassVar[list[FakePty]] = []

	def __init__(self, argv: list[str]) -> None:
		super().__init__()
		self.argv = argv
		self.alive = True
		self.pid = 0

	@classmethod
	def spawn(cls, argv: list[str], **_options: object) -> Self:
		pty = cls(argv)
		cls.spawned.append(pty)
		return pty

	def isalive(self) -> bool:
		return self.alive

	def read(self, size: int) -> str:
		try:
			return super().read(size)
		except EOFError:
			self.alive = False
			raise

	def close(self, *, force: bool = False) -> None:
		self.alive = False

