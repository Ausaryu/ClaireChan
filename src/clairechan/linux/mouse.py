""" The side buttons of the mice, held from any window, which the shortcuts of the desktop do not take.

Their state is read from `/dev/input`, where only the mice are opened to the user, by `deploy/70-clairechan-mouse.rules`.
A keyboard that is open to them already, by a rule of another program, is asked for its Ctrl keys and for no other.
"""
# Imports
import fcntl
import logging
import os
import sys
import threading
import time
from functools import cache
from pathlib import Path

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
DEVICES: Path = Path("/dev/input")
ABOUT: Path = Path("/sys/class/input")
SCAN_S: float = 5.0
""" How late a mouse plugged in is seen. """
BUTTONS: dict[int, int] = {0x05: 0x113, 0x06: 0x114, 0x88: 0x115, 0x89: 0x116, 0x8A: 0x117}
""" The Linux code of each button past the third, by its virtual key: Windows has two, and leaves the codes of the others unused. """
CTRL_CODES: tuple[int, int] = (29, 97)
READ: tuple[int, ...] = (*BUTTONS.values(), *CTRL_CODES)
STATE_BYTES: int = 96
""" One bit for each key and button Linux knows. """
READ_STATE: int = 2 << 30 | STATE_BYTES << 16 | ord("E") << 8 | 0x18
""" EVIOCGKEY, which gives what is down now. """


# Classes
class Mice:
	""" The devices that have side buttons or a Ctrl key, opened as they are first asked about. """

	def __init__(self) -> None:
		self.lock = threading.Lock()
		self.opened: dict[str, int] = {}
		self.scanned_at = float("-inf")
		self.warned = False

	def down(self) -> frozenset[int]:
		""" The codes among `READ` that are down on any of the devices. """
		with self.lock:
			if time.monotonic() - self.scanned_at >= SCAN_S:
				self.scan()
			return frozenset(code for name in list(self.opened) for code in self.read(name))

	def read(self, name: str) -> list[int]:
		assert sys.platform != "win32"
		state = bytearray(STATE_BYTES)
		try:
			fcntl.ioctl(self.opened[name], READ_STATE, state)
		except OSError:
			# Unplugged
			os.close(self.opened.pop(name))
			return []
		return [code for code in READ if state[code // 8] >> code % 8 & 1]

	def scan(self) -> None:
		assert sys.platform != "win32"
		self.scanned_at = time.monotonic()
		closed = False
		for device in DEVICES.glob("event*"):
			if device.name in self.opened or not (codes := offered(device.name)):
				continue
			try:
				self.opened[device.name] = os.open(device, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
			except OSError:
				closed = closed or not codes.isdisjoint(BUTTONS.values())
		if closed and not self.warned:
			self.warned = True
			LOG.warning("A mouse is closed to her: its side buttons need deploy/70-clairechan-mouse.rules, see docs/configuration.md")


# Functions
@cache
def mice() -> Mice:
	return Mice()


def offered(name: str) -> frozenset[int]:
	""" The codes among `READ` a device has. """
	try:
		return codes_of((ABOUT / name / "device" / "capabilities" / "key").read_text(encoding="ascii"))
	except OSError:
		return frozenset()


def codes_of(capabilities: str) -> frozenset[int]:
	""" The codes among `READ` in what the kernel writes of a device: words of 64 bits, the highest first.

	>>> sorted(codes_of("ff0000 0 0 0 0")) == sorted(BUTTONS.values()), sorted(codes_of("70000 0 0 0 0")), sorted(codes_of("20000000"))
	(True, [], [29])
	"""
	words = [int(word, 16) for word in reversed(capabilities.split())]
	return frozenset(code for code in READ if code // 64 < len(words) and words[code // 64] >> code % 64 & 1)


def held(buttons: tuple[int, ...]) -> bool:
	""" Whether all these virtual keys, each of `BUTTONS`, are down. """
	down = mice().down()
	return all(BUTTONS[button] in down for button in buttons)


def buttons_down() -> tuple[int, ...]:
	down = mice().down()
	return tuple(button for button, code in BUTTONS.items() if code in down)


def ctrl_down() -> bool:
	return not mice().down().isdisjoint(CTRL_CODES)

