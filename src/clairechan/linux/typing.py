""" Keys pressed and text typed in the window in front, through a keyboard of her own the kernel shows the desktop.

Wayland gives a program no other way in. The user needs the right to write to `/dev/uinput`.
"""
# Imports
import fcntl
import logging
import os
import struct
import sys
import threading
import time
import unicodedata
from functools import cache

from clairechan.linux import keys as key_codes, x11

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
DEVICE: str = "/dev/uinput"
SET_EVENT, SET_KEY, SETUP, CREATE = 0x40045564, 0x40045565, 0x405C5503, 0x5501
SYNC, KEY = 0, 1
KNOWN_S: float = 0.5
""" How long the desktop takes to know a new keyboard. """
KEY_S: float = 0.004
SHIFT, ALT_GR = 42, 100
""" Their numbers in the kernel, as are those of `press`. """
BY_LEVEL: tuple[tuple[int, ...], ...] = ((), (SHIFT,), (ALT_GR,), (SHIFT, ALT_GR))
DEAD: dict[str, str] = {
	"\u0300": "dead_grave", "\u0301": "dead_acute", "\u0302": "dead_circumflex", "\u0303": "dead_tilde", "\u0308": "dead_diaeresis",
	"\u0327": "dead_cedilla",
}
""" The key that puts each accent on the next letter. """
PLAIN: dict[int, str] = str.maketrans({
	"\u2019": "'", "\u2018": "'", "\u201c": '"', "\u201d": '"', "\u2026": "...", "\u00a0": " ", "\u202f": " ",
})
""" What replaces a sign no key of the layout gives. """
LOCK: threading.Lock = threading.Lock()
type Stroke = tuple[int, tuple[int, ...]]
""" A key, with those held meanwhile. """


# Functions
@cache
def keyboard() -> int:
	""" The keyboard, made once.

	Raises:
		OSError: The user may not make one.
	"""
	assert sys.platform != "win32"
	device = os.open(DEVICE, os.O_WRONLY | os.O_NONBLOCK)
	fcntl.ioctl(device, SET_EVENT, KEY)
	for code in range(1, 249):
		fcntl.ioctl(device, SET_KEY, code)
	fcntl.ioctl(device, SETUP, struct.pack("<HHHH80sI", 3, 0x1209, 0xC1A1, 1, b"ClaireChan", 0))
	fcntl.ioctl(device, CREATE)
	time.sleep(KNOWN_S)
	return device


def emit(code: int, *, down: bool) -> None:
	event = struct.pack("<qqHHi", 0, 0, KEY, code, int(down)) + struct.pack("<qqHHi", 0, 0, SYNC, 0, 0)
	os.write(keyboard(), event)
	time.sleep(KEY_S)


def strike(stroke: Stroke) -> None:
	code, held = stroke
	for key in (*held, code):
		emit(key, down=True)
	for key in (code, *reversed(held)):
		emit(key, down=False)


def layout() -> dict[int, Stroke]:
	""" The key that gives each keysym, with the fewest held.

	Raises:
		OSError: No X server tells the layout, not even XWayland.
	"""
	if x11.display() is None:
		raise OSError("no X display tells the layout of the keyboard")
	group, found = x11.group(), dict[int, Stroke]()
	table = {code: x11.keysyms(code, group) for code in range(x11.FIRST_KEYCODE, x11.KEYCODES)}
	for level, held in enumerate(BY_LEVEL):
		for code, symbols in table.items():
			if symbols[level]:
				found.setdefault(symbols[level], (code - x11.FIRST_KEYCODE, held))
	return found


def strokes(text: str, known: dict[int, Stroke]) -> list[Stroke]:
	""" The keys that write a text, an accent the layout has no letter for being typed before its letter. """
	xkb = x11.libraries()[1]
	by_letter = {chr(point): stroke for symbol, stroke in reversed(known.items()) if (point := xkb.xkb_keysym_to_utf32(symbol)) >= 32}
	by_letter |= {"\n": (28, ()), "\t": (15, ())}
	typed: list[Stroke] = []
	for letter in text.replace("\r\n", "\n"):
		if letter in by_letter:
			typed.append(by_letter[letter])
			continue
		base, *accents = unicodedata.normalize("NFD", letter)
		dead = [known.get(int(xkb.xkb_keysym_from_name(DEAD.get(accent, "").encode(), 0))) for accent in accents]
		if base in by_letter and base != letter:
			typed += [each for each in dead if each] + [by_letter[base]]
		else:
			typed += [by_letter[each] for each in letter.translate(PLAIN) if each in by_letter]
	return typed


def write(text: str) -> bool:
	""" Types a text in the window in front, and says whether it could. """
	with LOCK:
		try:
			for stroke in strokes(text, layout()):
				strike(stroke)
		except OSError as error:
			LOG.warning("Nothing typed: %s", error)
			return False
	return True


def press(*keys: int) -> bool:
	""" Presses keys together, given by their virtual key codes, and says whether it could. """
	try:
		known = {symbol: stroke[0] for symbol, stroke in layout().items()}
	except OSError as error:
		LOG.warning("No key pressed: %s", error)
		return False

	symbol = x11.libraries()[1].xkb_keysym_from_name
	names = [key_codes.SIDES[key][0] if key in key_codes.SIDES else key_codes.NAMED.get(key, "") for key in keys]
	codes = [known.get(int(symbol(name.encode(), 0))) for name in names]
	found = [code for code in codes if code is not None]
	if len(found) != len(keys):
		return False
	with LOCK:
		try:
			strike((found[-1], tuple(found[:-1])))
		except OSError as error:
			LOG.warning("No key pressed: %s", error)
			return False
	return True

