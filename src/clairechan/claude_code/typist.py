""" Types texts into the prompt box of an interactive `claude`, one at a time, each until the box shows that it was sent.
Keys written while there is no box answer a dialog, and a busy Claude Code misses an Enter that comes before it drew the text. """
# Imports
import re
import time
import unicodedata
from collections import deque
from collections.abc import Iterable

from clairechan.claude_code import terminal

# Constants
STEP_S: float = 0.05
""" How often `Typist.step` is called. """
PIECE: int = 300
""" How many characters are typed at once: some 800 are a paste, which the model may not take for the user's own words. """
LONGEST: int = 10_000
""" The longest text that is typed, which takes 3 s. A longer one is pasted. """
TALLEST: int = 30
""" The most rows a typed text takes in the box, which grows until the rule over it leaves a screen of 50. A taller one is pasted. """
ROW: int = 190
""" How many characters a row of the box holds, on a screen of 200 columns. """
PASTE: str = "\x1b[200~{}\x1b[201~"
PASTED: str = "[Pasted text #"
""" Starts what the box shows in place of a long paste. """
CLEAR: str = "\x15" * 40
""" Ctrl+U, which empties the last line of the box, then removes it. Some 90 at once do nothing. """
STARTS: tuple[str, ...] = ("!", "?")
""" What a text cannot start with: the box runs a shell command, or shows the shortcuts. """
UNTYPED: re.Pattern[str] = re.compile(r"\x1b\[20[01]~|[\x00-\x08\x0b-\x1f\x7f]")
""" The marks of a paste, and the characters that are keys. """
START: int = 40
""" How many characters of a text tell it from another. """

CLEARED_S: float = 0.2
""" How long the box must stay the same after `CLEAR` to be empty. """
DRAWN_S: float = 5.0
""" How long what was typed may take to show before the text is typed again. """
TRIES: int = 2
""" How many times a text is typed before it is sent although the box shows something else. """
SETTLE_S: float = 0.1
""" Pause between the end of a text and Enter. """
AGAIN_S: float = 1.0
""" How long after an Enter another one is pressed on a text the box still holds. """
GONE_S: float = 0.3
""" How long the box must be seen without the text, as the screen may be read while it is drawn again. """


# Classes
class Typist:
	""" Types the texts it is given. Each `step` says which keys to write.

	>>> typist, box = Typist(["Range."]), f"{terminal.RULE * 3}\\n> {{}}\\n{terminal.RULE * 3}"
	>>> [typist.step(screen) for screen in ("Do you trust this folder?", box.format(""))] == ["", CLEAR]
	True
	"""

	def __init__(self, texts: Iterable[str] = ()) -> None:
		self.waiting: deque[str] = deque(texts)
		""" The texts to type, the first one being typed. """
		self.begin()

	def begin(self, tries: int = 0) -> None:
		""" Nothing of the first text is typed yet. """
		self.tries = tries
		self.cleared: str | None = None
		""" What the box held when it was last cleared: a turn stopped early leaves its prompt there. """
		self.pieces: deque[str] | None = None
		self.typed = ""
		self.entered = False
		self.key_at = self.seen_at = 0.0

	def step(self, screen: str) -> str:
		""" The keys to write now, none while there is something to wait for. """
		since = time.monotonic() - self.key_at
		if not self.waiting:
			return ""
		if (box := terminal.prompt_box(screen)) is None:
			# A command such as `/model` opens a dialog in place of the box
			if self.entered and self.waiting[0].startswith("/") and since > GONE_S:
				self.go_on()
			return ""

		if self.entered:
			return self.sent(box, since)
		if self.pieces is None:
			return self.clear(box, since)

		if self.typed and not self.drawn(box) and self.tries < TRIES:
			if since > DRAWN_S:
				self.begin(self.tries + 1)
			return ""
		if self.pieces:
			self.typed += self.pieces[0]
			return self.key(self.pieces.popleft())
		if since < SETTLE_S:
			return ""
		self.entered, self.seen_at = True, time.monotonic()
		return self.key(terminal.ENTER)

	def clear(self, box: str, since: float) -> str:
		if box != self.cleared:
			self.cleared = box
			return self.key(CLEAR)
		if since > CLEARED_S:
			self.pieces = deque(pieces(self.waiting[0]))
		return ""

	def sent(self, box: str, since: float) -> str:
		""" Presses Enter again on a text the box holds, and goes on to the next one once it does not. """
		start = plain(self.typed)[:START]
		if self.drawn(box) or (start and plain(box).startswith(start)):
			self.seen_at = time.monotonic()
			return self.key(terminal.ENTER) if since > AGAIN_S else ""
		if time.monotonic() - self.seen_at > GONE_S:
			self.go_on()
		return ""

	def go_on(self) -> None:
		self.waiting.popleft()
		self.begin()

	def drawn(self, box: str) -> bool:
		""" Whether the box shows what was typed to its end, only the last rows of a tall text. """
		shown = plain(box)
		return PASTED in box or (bool(shown) and plain(self.typed).endswith(shown))

	def key(self, keys: str) -> str:
		self.key_at = time.monotonic()
		return keys

	def drop(self) -> None:
		self.waiting.clear()
		self.begin()


# Functions
def pieces(text: str) -> list[str]:
	""" What to write for the text, one piece after the other.

	>>> pieces("!important\\r\\n"), pieces("Range D:\\\\"), [len(piece) for piece in pieces("a" * 700)]
	([' !important'], ['Range D:\\\\ '], [300, 300, 100])
	>>> [pieces(text) == [PASTE.format(text)] for text in ("a\\tb", "a\\n" * 30 + "b", "a\\n" * 29 + "b")]
	[True, True, False]
	"""
	text = UNTYPED.sub("", "\n".join(text.splitlines()))
	if text.startswith(STARTS):
		text = f" {text}"
	# Enter after a backslash starts a new line
	if text.endswith("\\"):
		text += " "
	# A tab completes the name of a file
	if "\t" in text or len(text) > LONGEST or sum(1 + len(line) // ROW for line in text.split("\n")) > TALLEST:
		return [PASTE.format(text)]
	return [text[at:at + PIECE] for at in range(0, len(text), PIECE)]


def plain(text: str) -> str:
	""" What a text and the lines a box draws it on have in common: its letters and digits, all it holds when it has none.

	>>> plain("Range \\u00e7a :\\n  1. d'abord") == plain("Range c\\u0327a : 1. d'abord  "), plain(" ?!  ")
	(True, '?!')
	"""
	text = unicodedata.normalize("NFC", UNTYPED.sub("", text))
	return "".join(filter(str.isalnum, text)) or "".join(text.split())

