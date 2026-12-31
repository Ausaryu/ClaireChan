""" The keys of the shortcuts, by the virtual key codes of Windows the config holds, and by the names Linux gives them. """
# Imports
from functools import cache

from clairechan.linux import x11

# Constants
MODIFIERS: dict[int, tuple[str, str]] = {
	0x11: ("CTRL", "Ctrl"), 0x10: ("SHIFT", "Shift"), 0x12: ("ALT", "Alt"), 0x5B: ("LOGO", "Super"),
}
""" What the portal and she call each modifier. """
SIDES: dict[int, tuple[str, ...]] = {
	0x11: ("Control_L", "Control_R"), 0x10: ("Shift_L", "Shift_R"), 0x12: ("Alt_L", "Alt_R", "Meta_L"), 0x5B: ("Super_L", "Super_R"),
}
NAMED: dict[int, str] = {
	0x08: "BackSpace", 0x09: "Tab", 0x0D: "Return", 0x13: "Pause", 0x14: "Caps_Lock", 0x1B: "Escape", 0x20: "space",
	0x21: "Prior", 0x22: "Next", 0x23: "End", 0x24: "Home", 0x25: "Left", 0x26: "Up", 0x27: "Right", 0x28: "Down",
	0x2C: "Print", 0x2D: "Insert", 0x2E: "Delete", 0x5D: "Menu", 0x6A: "KP_Multiply", 0x6B: "KP_Add", 0x6D: "KP_Subtract",
	0x6E: "KP_Decimal", 0x6F: "KP_Divide", 0x90: "Num_Lock", 0x91: "Scroll_Lock",
	0xAD: "XF86AudioMute", 0xAE: "XF86AudioLowerVolume", 0xAF: "XF86AudioRaiseVolume", 0xB0: "XF86AudioNext",
	0xB1: "XF86AudioPrev", 0xB3: "XF86AudioPlay",
	**{0x30 + digit: str(digit) for digit in range(10)}, **{0x60 + digit: f"KP_{digit}" for digit in range(10)},
	**{code: chr(code).lower() for code in range(0x41, 0x5B)}, **{0x6F + number: f"F{number}" for number in range(1, 25)},
}
""" The keysym of each other key. """


# Functions
def trigger(keys: tuple[int, ...]) -> str:
	""" The shortcut as the portal writes one, empty when the desktop can hold none: it takes one key besides the modifiers.

	>>> trigger((0x11, 0x82)), trigger((0x20,)), trigger((0x11, 0x10)), trigger((0x41, 0x42))
	('CTRL+F19', 'space', '', '')
	"""
	others = [NAMED[key] for key in keys if key in NAMED]
	if len(others) != 1:
		return ""
	return "+".join([*(MODIFIERS[key][0] for key in sorted(keys) if key in MODIFIERS), *others])


def name(key: int) -> str:
	"""
	>>> name(0x11), name(0x82), name(0x41), name(0x21)
	('Ctrl', 'F19', 'A', 'Prior')
	"""
	if key in MODIFIERS:
		return MODIFIERS[key][1]
	named = NAMED.get(key, f"0x{key:02X}")
	return named if key not in NAMED or named[0].isupper() else named.title()


@cache
def by_keysym() -> dict[int, int]:
	named = {key: (keysym,) for key, keysym in NAMED.items()} | SIDES
	symbol = x11.libraries()[1].xkb_keysym_from_name
	return {int(symbol(each.encode(), 0)): key for key, names in named.items() for each in names}


def down() -> tuple[int, ...]:
	""" The keys down, while one of her windows has the focus. """
	layout, codes = x11.group(), x11.keycodes_down()
	# The digits of a French keyboard come with Shift
	found = [next((by_keysym()[each] for each in x11.keysyms(code, layout)[:2] if each in by_keysym()), None) for code in codes]
	return tuple(sorted({key for key in found if key is not None}))

