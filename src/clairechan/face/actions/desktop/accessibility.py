""" The windows of the user's applications on Linux, read and used through AT-SPI, which never takes the focus. """
# Imports
import contextlib
import functools
import time
from collections.abc import Callable, Generator, Iterator
from dataclasses import dataclass

from jeepney import DBusAddress, DBusErrorResponse
from jeepney.io.blocking import DBusConnection, open_dbus_connection
from stouputils.typing import is_generic_instance

from clairechan.face.actions.desktop import approval
from clairechan.face.actions.desktop.approval import ELEMENTS, NUMBERS, RefusedError, allowed
from clairechan.face.actions.desktop.consent import access
from clairechan.i18n import tr
from clairechan.linux.bus import ask, call

# Constants
REGISTRY: tuple[str, str] = ("org.a11y.atspi.Registry", "/org/a11y/atspi/accessible/root")
ACCESSIBLE: str = "org.a11y.atspi.Accessible"
SHOWING: int = 1 << 25
""" The state of what is on screen, scrolled away content left out. """
ANSWER_S: float = 2.0
READ_S: float = 12.0
""" How long a window is read, within the 30 s a tool call has. """
SETTLE_S: float = 0.8
""" How long a window has to show what an action started, before it is read again. """
MAX_LINES: int = 600
MAX_TEXT: int = 200
ACTED_ON: frozenset[str] = frozenset({
	"push button", "button", "toggle button", "check box", "radio button", "combo box", "entry", "password text", "link", "list item",
	"menu item", "check menu item", "radio menu item", "page tab", "tree item", "spin button", "slider", "switch",
})
""" Roles listed even without a name, as she may act on them. """
FIELDS: frozenset[str] = frozenset({"entry", "password text", "text", "combo box", "spin button", "terminal"})
BARE: int = 5
""" Fewer elements than this in a window means its application keeps its content to itself. """
type Node = tuple[str, str]
""" An accessible: the connection of its application, and its path there. """


# Classes
@dataclass(frozen=True)
class Element(approval.Element):
	control: Node
	window: Node


# Functions
@contextlib.contextmanager
def accessible_bus() -> Generator[DBusConnection]:
	told = ask(DBusAddress("/org/a11y/bus", "org.a11y.Bus", "org.a11y.Bus"), "GetAddress")
	if not told:
		raise RefusedError(tr("This desktop tells nothing of its windows.", "Ce bureau ne dit rien de ses fenêtres."))
	connection = open_dbus_connection(str(told[0]))
	try:
		yield connection
	finally:
		connection.close()


def answered[**P](function: Callable[P, str]) -> Callable[P, str]:
	""" Has a tool answer why it did nothing when it is refused or its element is gone. """
	@functools.wraps(function)
	def run(*args: P.args, **kwargs: P.kwargs) -> str:
		try:
			return function(*args, **kwargs)
		except RefusedError as refusal:
			return str(refusal)
		except (OSError, TimeoutError, DBusErrorResponse) as error:
			return tr(f"It failed ({error}): read the window again.", f"Ça a échoué ({error}) : relis la fenêtre.")
	return run


def on(
	connection: DBusConnection, node: Node, method: str, interface: str = ACCESSIBLE, signature: str = "", *values: object,
) -> object:
	return call(connection, DBusAddress(node[1], node[0], interface), method, signature, *values, wait_s=ANSWER_S)[0]


def children(connection: DBusConnection, node: Node) -> list[Node]:
	try:
		found = on(connection, node, "GetChildren")
	except (TimeoutError, DBusErrorResponse):
		return []
	return found if is_generic_instance(found, list[Node]) else []


def name_of(connection: DBusConnection, node: Node) -> str:
	try:
		told = on(connection, node, "Get", "org.freedesktop.DBus.Properties", "ss", ACCESSIBLE, "Name")
	except (TimeoutError, DBusErrorResponse):
		return ""
	return str(told[1]).strip()[:MAX_TEXT] if is_generic_instance(told, tuple[str, object]) else ""


def windows(connection: DBusConnection) -> Iterator[tuple[str, Node, str]]:
	""" Each window she may use: its number, where it is and its application. """
	bus = DBusAddress("/org/freedesktop/DBus", "org.freedesktop.DBus", "org.freedesktop.DBus")
	for application in children(connection, REGISTRY):
		try:
			(pid,) = call(connection, bus, "GetConnectionUnixProcessID", "s", application[0], wait_s=ANSWER_S)
		except (TimeoutError, DBusErrorResponse):
			continue
		app, open_to_her = access(int(str(pid)))
		if open_to_her:
			for place, window in enumerate(children(connection, application), 1):
				yield f"{pid}{place:02d}", window, app


@answered
def list_windows() -> str:
	""" The windows the config lets her use. """
	with accessible_bus() as connection:
		lines = [f"{number}: {name_of(connection, window)} ({app})" for number, window, app in windows(connection)]
	return "\n".join(lines) or tr(
		"No window of an application I may use is open.", "Aucune fenêtre d'une application que je peux utiliser n'est ouverte.",
	)


@answered
def read_window(window: str) -> str:
	program = window.lower().removesuffix(".exe") + ".exe"
	with accessible_bus() as connection:
		found = next((each for each in windows(connection) if window == each[0] or program == each[2]), None)
		if found is None:
			raise RefusedError(tr(
				"No such window is open, or the user did not open it to me: list them.",
				"Aucune fenêtre de ce nom n'est ouverte, ou l'utilisateur ne me l'a pas ouverte : liste-les.",
			))
		_, node, app = found
		numbered = number_elements(connection, node, app)
		lines = [f"{name_of(connection, node)} ({app})", *listed(numbered)]
	if len(numbered) < BARE:
		lines.append(tr(
			"It shows little: such an application may need the accessibility of the desktop on "
			"(gsettings set org.gnome.desktop.interface toolkit-accessibility true), then to start again.",
			"Elle montre peu de chose : ce genre d'application peut avoir besoin de l'accessibilité du bureau "
			"(gsettings set org.gnome.desktop.interface toolkit-accessibility true), puis d'être relancée.",
		))
	return "\n".join(lines)


def listed(numbered: dict[str, str]) -> list[str]:
	return [f"[{number}] {label}" for number, label in numbered.items()]


def number_elements(connection: DBusConnection, window: Node, app: str) -> dict[str, str]:
	""" The label of each element the window shows, `MAX_LINES` at most, by its number, which `ELEMENTS` then knows it by.
	An element keeps its number for as long as it reads the same. """
	known: dict[tuple[Node, str], str] = {}
	for number, element in list(ELEMENTS.items()):
		if isinstance(element, Element) and element.window == window:
			known[element.control, element.label] = number
			del ELEMENTS[number]

	numbered: dict[str, str] = {}
	deadline = time.monotonic() + READ_S
	for node in on_screen(connection, window):
		if label := describe(connection, node):
			number = known.pop((node, label), None) or str(next(NUMBERS))
			ELEMENTS[number] = Element(node, app, label, window)
			numbered[number] = label
		if len(numbered) == MAX_LINES or time.monotonic() > deadline:
			break
	return numbered


def changes(connection: DBusConnection, window: Node, app: str) -> str:
	""" What an action changed in the window since it was last read. """
	before = {number for number, element in ELEMENTS.items() if isinstance(element, Element) and element.window == window}
	time.sleep(SETTLE_S)
	after = number_elements(connection, window, app)
	new = {number: label for number, label in after.items() if number not in before}
	gone = len(before - after.keys())
	if not new and not gone:
		return tr("Nothing changed in the window so far.", "Rien n'a changé dans la fenêtre pour l'instant.")
	heading = tr(f"New in the window, {gone} elements gone:", f"Nouveau dans la fenêtre, {gone} éléments partis :")
	return "\n".join([heading, *listed(new)])


def on_screen(connection: DBusConnection, node: Node) -> Iterator[Node]:
	""" What is shown below an element, in tree order. """
	waiting = children(connection, node)[::-1]
	while waiting:
		each = waiting.pop()
		try:
			state = on(connection, each, "GetState")
		except (TimeoutError, DBusErrorResponse):
			continue
		if is_generic_instance(state, list[int]) and state and state[0] & SHOWING:
			yield each
			waiting += children(connection, each)[::-1]


def describe(connection: DBusConnection, node: Node) -> str:
	""" Its role, name and value as listed, empty for a container with nothing to say. """
	try:
		role = str(on(connection, node, "GetRoleName"))
	except (TimeoutError, DBusErrorResponse):
		return ""

	name = name_of(connection, node)
	text = ""
	if role in FIELDS and role != "password text":
		with contextlib.suppress(TimeoutError, DBusErrorResponse):
			text = str(on(connection, node, "GetText", "org.a11y.atspi.Text", "ii", 0, MAX_TEXT)).strip()
	if not (name or text or role in ACTED_ON):
		return ""
	return f'{role} "{name}"' + (f' = "{text}"' if text else "")


@answered
def press(element: str) -> str:
	found = allowed(element, Element)
	with accessible_bus() as connection:
		if not on(connection, found.control, "DoAction", "org.a11y.atspi.Action", "i", 0):
			raise RefusedError(tr(f"{found.label} does nothing when pressed.", f"{found.label} ne fait rien quand on appuie dessus."))
		done = tr(f"Pressed {found.label}.", f"J'ai appuyé sur {found.label}.")
		return f"{done}\n{changes(connection, found.window, found.app)}"


@answered
def fill(element: str, text: str) -> str:
	found = allowed(element, Element)
	with accessible_bus() as connection:
		try:
			written = on(connection, found.control, "SetTextContents", "org.a11y.atspi.EditableText", "s", text)
		except DBusErrorResponse:
			written = False
		if not written:
			raise RefusedError(tr(f"{found.label} takes no text.", f"{found.label} ne prend pas de texte."))
		done = tr(f"Wrote into {found.label}.", f"J'ai écrit dans {found.label}.")
		return f"{done}\n{changes(connection, found.window, found.app)}"

