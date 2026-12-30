""" What she listed of a window, and whether the user lets her act on it, the same on Windows and on Linux. """
# Imports
import re
import time
from dataclasses import dataclass

from clairechan.conversations.permission import ACTING_TOOLS
from clairechan.face.actions.desktop.consent import APPROVAL_S, NEVER, level
from clairechan.i18n import tr

# Constants
ELEMENTS: dict[str, Element] = {}
""" What the last `read_window` listed, by the number it gave. """
JUDGED: dict[str, Element | None] = {}
""" What `permission` found under each number it judged, which `usable` must find again: another conversation reads a window and
the numbers change meaning between the question and the action. """
APPROVED: dict[str, float] = {}
""" When the user's yes to acting in an application, by its program, runs out. """
SENSITIVE: re.Pattern[str] = re.compile(
	r"\b(?:send|submit|pay|buy|purchase|checkout|order|confirm|delete|remove|erase|publish|post|transfer|password|sign in|log in"
	r"|envoyer|valider|payer|acheter|commander|confirmer|supprimer|effacer|publier|virement|mot de passe|connexion|se connecter)\b",
	re.IGNORECASE,
)
""" Names of elements she asks about every time, whatever the application and the yes she already has. """


# Classes
@dataclass(frozen=True)
class Element:
	""" Something `read_window` listed, which `press` and `fill` act on by its number. """
	control: object
	app: str
	""" File name of its application's program, in lower case. """
	label: str
	""" Its type, name and value, as listed. """


class RefusedError(Exception):
	""" Why she cannot do what the tool asks, told to the session as the tool's answer. """


# Functions
def permission(tool: str, tool_input: dict[str, object], name: str = "Claire") -> str | None:
	""" Why the session must ask the user before this tool call: her first action in an application since the app started.
	`name` is her name, which the reason starts with. """
	if tool not in ACTING_TOOLS:
		return None
	number = str(tool_input.get("element"))
	found = JUDGED[number] = ELEMENTS.get(number)

	if not found:
		return None
	if SENSITIVE.search(found.label):
		return f"{name} acts on a sensitive element in {found.app}: {found.label}"
	if APPROVED.get(found.app, 0.0) > time.monotonic():
		return None
	return f"{name} acts in {found.app} for the first time in {round(APPROVAL_S / 60)} min: {found.label}"


def usable(element: str) -> Element:
	""" The element `read_window` listed under this number, once the user lets her act in its application. """
	found = ELEMENTS.get(element)
	if element in JUDGED and JUDGED.pop(element) is not found:
		raise RefusedError(tr(
			"Another window was read since I was allowed this: read the window again.",
			"Une autre fenêtre a été lue depuis mon autorisation : relis la fenêtre.",
		))
	if not found:
		raise RefusedError(tr("No element has this number: read the window again.", "Aucun élément n'a ce numéro, relis la fenêtre."))
	if found.app in NEVER or level(found.app) != "act":
		raise RefusedError(tr(f"The user lets me only read {found.app}.", f"L'utilisateur me laisse seulement lire {found.app}."))
	if APPROVED.get(found.app, 0.0) <= time.monotonic():
		APPROVED[found.app] = time.monotonic() + APPROVAL_S
	return found

