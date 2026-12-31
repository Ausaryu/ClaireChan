""" What X tells of the keyboard and of the window in front, XWayland's being the desktop's own for the windows that go through it. """
# Imports
import ctypes
import threading
from functools import cache

# Constants
FIRST_KEYCODE, KEYCODES = 8, 256
""" X numbers a key 8 above what the kernel does. """
LEVELS: int = 4
""" A key alone, with Shift, with AltGr, and with both. """
XKB_CORE_KEYBOARD: int = 0x100
ANY_TYPE: int = 0
LOCK: threading.Lock = threading.Lock()
""" A connection to X is used by a thread at a time. """
IGNORE_ERRORS = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)(lambda *_: 0)
""" Xlib ends the process on an error otherwise, such as a window that closed while it was looked at. """


# Classes
class KeyboardState(ctypes.Structure):
	""" The start of `XkbStateRec`, which is 18 bytes long. """
	_fields_ = (("group", ctypes.c_ubyte), ("locked_group", ctypes.c_ubyte), ("rest", ctypes.c_ubyte * 30))


# Functions
@cache
def libraries() -> tuple[ctypes.CDLL, ctypes.CDLL]:
	xlib, xkb = ctypes.CDLL("libX11.so.6"), ctypes.CDLL("libxkbcommon.so.0")
	xlib.XOpenDisplay.restype = ctypes.c_void_p
	xlib.XkbKeycodeToKeysym.restype = ctypes.c_ulong
	xlib.XkbKeycodeToKeysym.argtypes = (ctypes.c_void_p, ctypes.c_ubyte, ctypes.c_uint, ctypes.c_uint)
	xlib.XkbGetState.argtypes = (ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p)
	xlib.XQueryKeymap.argtypes = (ctypes.c_void_p, ctypes.c_char_p)
	xlib.XDefaultRootWindow.argtypes = (ctypes.c_void_p,)
	xlib.XDefaultRootWindow.restype = ctypes.c_ulong
	xlib.XInternAtom.argtypes = (ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int)
	xlib.XInternAtom.restype = ctypes.c_ulong
	xlib.XFree.argtypes = (ctypes.c_void_p,)
	xlib.XGetWindowProperty.argtypes = (
		ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_long, ctypes.c_long, ctypes.c_int, ctypes.c_ulong,
		*[ctypes.c_void_p] * 5,
	)
	xkb.xkb_keysym_to_utf32.restype = ctypes.c_uint32
	xkb.xkb_keysym_from_name.argtypes = (ctypes.c_char_p, ctypes.c_int)
	xkb.xkb_keysym_from_name.restype = ctypes.c_uint32
	xlib.XSetErrorHandler(IGNORE_ERRORS)
	return xlib, xkb


@cache
def display() -> int | None:
	opened: int | None = libraries()[0].XOpenDisplay(None)
	return opened


def group() -> int:
	""" The layout in use among those of the keyboard. """
	if display() is None:
		return 0
	state = KeyboardState()
	with LOCK:
		libraries()[0].XkbGetState(display(), XKB_CORE_KEYBOARD, ctypes.byref(state))
	return state.group


def keysyms(keycode: int, layout: int) -> list[int]:
	""" What a key gives at each of its levels. """
	with LOCK:
		return [int(libraries()[0].XkbKeycodeToKeysym(display(), keycode, layout, level)) for level in range(LEVELS)]


def keycodes_down() -> list[int]:
	""" The keys down, which XWayland knows only while one of its own windows has the focus. """
	if display() is None:
		return []
	keys = ctypes.create_string_buffer(KEYCODES // 8)
	with LOCK:
		libraries()[0].XQueryKeymap(display(), keys)
	return [code for code in range(FIRST_KEYCODE, KEYCODES) if keys.raw[code // 8] >> (code % 8) & 1]


def full_screen() -> bool:
	""" Whether the window in front is a full screen one. A window that does not go through X is not seen, but games do. """
	if display() is None:
		return False
	with LOCK:
		root = libraries()[0].XDefaultRootWindow(display())
		front = numbers(root, b"_NET_ACTIVE_WINDOW")
		full = libraries()[0].XInternAtom(display(), b"_NET_WM_STATE_FULLSCREEN", 0)
		return bool(front and front[0]) and full in numbers(front[0], b"_NET_WM_STATE")


def numbers(window: int, name: bytes) -> list[int]:
	""" A property of a window, a list of atoms or of windows. """
	xlib = libraries()[0]
	kind, count, left = ctypes.c_ulong(), ctypes.c_ulong(), ctypes.c_ulong()
	size, data = ctypes.c_int(), ctypes.POINTER(ctypes.c_ulong)()
	xlib.XGetWindowProperty(
		display(), window, xlib.XInternAtom(display(), name, 0), 0, 64, 0, ANY_TYPE,
		ctypes.byref(kind), ctypes.byref(size), ctypes.byref(count), ctypes.byref(left), ctypes.byref(data),
	)
	if not data:
		return []
	found = [int(data[index]) for index in range(count.value)] if size.value == 32 else []
	xlib.XFree(data)
	return found

