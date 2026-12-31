""" What she listed of the windows, and whether the user lets her act on it, the same on Windows and on Linux. """
# Imports
import itertools
from dataclasses import dataclass

from clairechan.conversations.permission import ACTING_TOOLS
from clairechan.face.actions.desktop.consent import APPROVED, question, usable
from clairechan.i18n import tr

# Constants
ELEMENTS: dict[str, Element] = {}
""" What the last read of each window listed, by the number it gave. """
NUMBERS: itertools.count[int] = itertools.count(1)
""" Never gives a number twice: another conversation may read a window between the question and the action. """
JUDGED: dict[str, tuple[str, str]] = {}
""" The turn and the application of each element number or address `permission` judged, without which nothing is done. """
FIREFOX: str = "firefox.exe"


# Classes
@dataclass(frozen=True)
class Element:
	""" Something a window shows, which `press` and `fill` act on by its number. """
	control: object
	app: str
	""" File name of its application's program, in lower case. """
	label: str
	""" Its type, name and value, as listed. """


class RefusedError(Exception):
	""" Why she cannot do what the tool asks, told to the session as the tool's answer. """


# Functions
def permission(tool: str, tool_input: dict[str, object], task: str, name: str = "Claire") -> str | None:
	""" Why the session must ask the user before this tool call: the first action of a turn in an application, or a sensitive one.

	Args:
		task: What names the turn, empty when nothing does, and the user is then asked each time.
		name: Her name, which the reason starts with.
	"""
	if tool not in ACTING_TOOLS:
		return None
	if tool.endswith("open_page"):
		target = label = str(tool_input.get("address"))
		app = FIREFOX
	elif found := ELEMENTS.get(target := str(tool_input.get("element"))):
		app, label = found.app, found.label
	else:
		return None

	JUDGED[target] = task, app
	return question(task, app, label, name)


def approve(target: str, app: str) -> None:
	""" Lets one action through on what `permission` judged, and records the yes that covers the rest of the turn. """
	judged = JUDGED.pop(target, None)
	if not judged or not usable(app):
		raise RefusedError(tr(f"The user did not let me act in {app}.", f"L'utilisateur ne me laisse pas agir dans {app}."))
	APPROVED.add(judged)


def listed[E: Element](element: str, kind: type[E]) -> E:
	""" What the last read of a window listed under this number, `kind` being the elements of this system. """
	if not isinstance(found := ELEMENTS.get(element), kind):
		raise RefusedError(tr("No element has this number: read the window again.", "Aucun élément n'a ce numéro, relis la fenêtre."))
	return found


def allowed[E: Element](element: str, kind: type[E]) -> E:
	""" The element under this number, for a call `permission` judged and the user accepted if they had to. """
	found = listed(element, kind)
	approve(element, found.app)
	return found

