""" The windows of the user's applications, read and used through UI Automation without ever taking the focus from a game.

Firefox and the classic Windows fields leave the focus where it is.
An action in any other application brings its window to the front, as UI Automation gives the application that right,
so it waits until the user is away from keyboard and mouse.
"""
# Imports
import ctypes
import functools
import re
import subprocess
import time
from _ctypes import COMError
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from ctypes import windll, wintypes
from pathlib import Path

import psutil
import uiautomation as auto
from PySide6.QtGui import QImage

from clairechan.conversations.permission import ACTING_TOOLS
from clairechan.face.actions.desktop.consent import APPROVED, access, executable, question, usable
from clairechan.face.actions.desktop.elements import ELEMENTS, Element, beyond, changes, listing, tabs
from clairechan.face.actions.desktop.presence import full_screen, idle_s, window_pid
from clairechan.face.actions.report import Picture
from clairechan.i18n import tr
from clairechan.paths import CAPTURES

# Constants
COM: ThreadPoolExecutor = ThreadPoolExecutor(max_workers=1, initializer=auto.InitializeUIAutomationInCurrentThread)
""" UI Automation's objects only work on the thread that made them, so every call goes through this one. """
JUDGED: dict[str, tuple[str, str]] = {}
""" The turn and the application of each element number or address `permission` judged, without which nothing is done. """
FIREFOX: str = "firefox.exe"
WEB_ADDRESS: re.Pattern[str] = re.compile(r"https?://\S+")
""" What `open_page` takes, never an option of Firefox's command line nor a file of the PC. """
TAB_WAIT_S: float = 3.0
CAPTURE: Path = CAPTURES / "window.png"
""" Where `look_window` draws a window. """
QUIET_S: float = 3.0
""" How long the user leaves keyboard and mouse alone before she does something that brings a window to the front. """
QUIET_WAIT_S: float = 20.0
""" How long she waits for that, within the 30 s a tool call has. """
WM_SETTEXT: int = 0x000C
WINDOW_VISITOR = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
""" The callback `EnumWindows` takes. """
PW_RENDERFULLCONTENT: int = 2
""" Has `PrintWindow` draw what Chromium and Firefox render with the GPU, which it leaves black otherwise. """


# Classes
class RefusedError(Exception):
	""" Why she cannot do what the tool asks, told to the session as the tool's answer. """


# Functions
def com[**P, R](function: Callable[P, R]) -> Callable[P, R | str]:
	""" Runs the tool on `COM`, and answers why it did nothing when it is RefusedError or its element is gone. """
	@functools.wraps(function)
	def run(*args: P.args, **kwargs: P.kwargs) -> R | str:
		try:
			return COM.submit(function, *args, **kwargs).result()
		except RefusedError as refusal:
			return str(refusal)
		except COMError as error:
			return tr(f"It failed ({error}): read the window again.", f"Ça a échoué ({error}) : relis la fenêtre.")
	return run


def list_windows() -> str:
	""" The visible windows the config lets her use, found through Win32: UI Automation waits a minute for a stuck program. """
	handles: list[int] = []

	def visit(handle: int, _: int) -> bool:
		handles.append(handle)
		return True

	windll.user32.EnumWindows(WINDOW_VISITOR(visit), 0)
	windows = [
		(handle, title, *access(window_pid(handle)))
		for handle in handles if auto.IsWindowVisible(handle) and (title := auto.GetWindowText(handle))
	]
	lines = [f"{handle}: {title} ({app})" for handle, title, app, open_to_her in windows if open_to_her]
	return "\n".join(lines) or tr(
		"No window of an application I may use is open.", "Aucune fenêtre d'une application que je peux utiliser n'est ouverte.",
	)


@com
def read_window(window: str) -> str:
	control, app = open_window(window)
	return listing(control, app)


@com
def read_element(element: str) -> str:
	control = listed(element).control
	value = control.GetPattern(auto.PatternId.ValuePattern)
	return value.Value if isinstance(value, auto.ValuePattern) and value.Value else control.Name


@com
def scroll(element: str, direction: str) -> str:
	found = listed(element)
	target = beyond(found, down=direction == "down")
	item = target.GetPattern(auto.PatternId.ScrollItemPattern) if target else None
	if not isinstance(item, auto.ScrollItemPattern):
		raise RefusedError(tr("Its column of the page ends there.", "Sa colonne de la page s'arrête là."))
	if found.control.FrameworkId == "Gecko":
		item.ScrollIntoView(waitTime=0)
	else:
		in_front(item.ScrollIntoView)
	return changes(found.window, found.app)


@com
def open_page(address: str) -> str:
	if not WEB_ADDRESS.fullmatch(address):
		raise RefusedError(tr("Give a whole address, starting with https://.", "Donne une adresse entière, qui commence par https://."))
	approve(address, FIREFOX)
	control, app = open_window(FIREFOX)
	before = tabs(control)
	program = psutil.Process(control.ProcessId).exe()
	keeping_front(lambda: subprocess.run([program, "-url-background", address], check=True, timeout=10))

	deadline = time.monotonic() + TAB_WAIT_S
	while not (new := [tab for runtime_id, tab in tabs(control).items() if runtime_id not in before]):
		if time.monotonic() > deadline:
			raise RefusedError(tr("No new tab shows in its front window.", "Aucun nouvel onglet dans sa fenêtre de devant."))
		time.sleep(0.1)
	new[-1].GetLegacyIAccessiblePattern().DoDefaultAction(waitTime=0)
	return changes(control.NativeWindowHandle, app)


@com
def look_window(window: str) -> Picture:
	control, _app = open_window(window)
	hwnd = control.NativeWindowHandle
	if windll.user32.IsIconic(hwnd):
		raise RefusedError(tr("The window is minimized, so it draws nothing.", "La fenêtre est réduite, elle ne dessine rien."))
	draw(hwnd).save(str(CAPTURE))
	return Picture(said=tr(f"Drawn in {CAPTURE}.", f"Dessinée dans {CAPTURE}."), path=CAPTURE)


@com
def press(element: str) -> str:
	found = allowed(element)
	done = tr(f"Pressed {found.label}.", f"J'ai appuyé sur {found.label}.")
	if found.control.FrameworkId == "Gecko":
		found.control.GetLegacyIAccessiblePattern().DoDefaultAction(waitTime=0)
	else:
		in_front(lambda: press_now(found.control))
	return f"{done}\n{changes(found.window, found.app)}"


@com
def fill(element: str, text: str) -> str:
	found = allowed(element)
	done = tr(f"Wrote into {found.label}.", f"J'ai écrit dans {found.label}.")
	hwnd = found.control.NativeWindowHandle
	value = found.control.GetPattern(auto.PatternId.ValuePattern)
	if hwnd and (found.control.ClassName == "Edit" or found.control.ClassName.startswith("RichEdit")):
		windll.user32.SendMessageW(hwnd, WM_SETTEXT, 0, text)
	elif not isinstance(value, auto.ValuePattern):
		raise RefusedError(tr(f"{found.label} takes no text.", f"{found.label} ne prend pas de texte."))
	elif found.control.FrameworkId == "Gecko":
		# UI Automation's own pattern takes the focus first, for the same write
		found.control.GetLegacyIAccessiblePattern().SetValue(text, waitTime=0)
	else:
		in_front(lambda: value.SetValue(text))
	return f"{done}\n{changes(found.window, found.app)}"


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


def open_window(window: str) -> tuple[auto.Control, str]:
	""" The window `list_windows` gave this id, or the frontmost one of this program, and its application. """
	if window.isdigit():
		control = auto.ControlFromHandle(int(window))
	else:
		program = window.lower().removesuffix(".exe") + ".exe"
		control = next((w for w in auto.GetRootControl().GetChildren() if w.Name and executable(w.ProcessId) == program), None)
	if not control:
		raise RefusedError(tr("No such window is open: list them.", "Aucune fenêtre de ce nom n'est ouverte : liste-les."))

	app, open_to_her = access(control.ProcessId)
	if not open_to_her:
		raise RefusedError(tr(f"The user did not open {app} to me.", f"L'utilisateur ne m'a pas ouvert {app}."))
	return control, app


def draw(hwnd: int) -> QImage:
	""" What the window shows, even behind other windows. """
	rect = wintypes.RECT()
	windll.user32.GetWindowRect(hwnd, ctypes.byref(rect))
	# Typed handles: `uiautomation` has some of these calls give 64-bit ones, which a bare int argument cannot take
	screen = wintypes.HDC(windll.user32.GetDC(0))
	memory = wintypes.HDC(windll.gdi32.CreateCompatibleDC(screen))
	bitmap = wintypes.HBITMAP(windll.gdi32.CreateCompatibleBitmap(screen, rect.right - rect.left, rect.bottom - rect.top))
	windll.gdi32.SelectObject(memory, bitmap)
	windll.user32.PrintWindow(hwnd, memory, PW_RENDERFULLCONTENT)
	image = QImage.fromHBITMAP(bitmap.value or 0)
	windll.gdi32.DeleteObject(bitmap)
	windll.gdi32.DeleteDC(memory)
	windll.user32.ReleaseDC(0, screen)
	return image


def allowed(element: str) -> Element:
	""" The element `read_window` listed under this number, for a call `permission` judged and the user accepted if they had to. """
	found = listed(element)
	approve(element, found.app)
	return found


def listed(element: str) -> Element:
	if not (found := ELEMENTS.get(element)):
		raise RefusedError(tr("No element has this number: read the window again.", "Aucun élément n'a ce numéro, relis la fenêtre."))
	return found


def approve(target: str, app: str) -> None:
	""" Lets one action through on what `permission` judged, and records the yes that covers the rest of the turn. """
	judged = JUDGED.pop(target, None)
	if not judged or not usable(app):
		raise RefusedError(tr(f"The user did not let me act in {app}.", f"L'utilisateur ne me laisse pas agir dans {app}."))
	APPROVED.add(judged)


def in_front(act: Callable[[], object]) -> None:
	""" Does what brings a window to the front, then gives the user their window back.

	It waits until they leave keyboard and mouse alone, with nothing full screen, in an application of the config, never a game.
	"""
	deadline = time.monotonic() + QUIET_WAIT_S
	while idle_s() < QUIET_S or full_screen() or not access(window_pid(windll.user32.GetForegroundWindow()))[1]:
		if time.monotonic() > deadline:
			raise RefusedError(tr(
				"Not done, so as not to disturb the user: they kept using the keyboard or mouse, "
				"or were in a full screen application or one the config does not list, such as a game.",
				"Pas fait, pour ne pas déranger l'utilisateur : il utilisait le clavier ou la souris, "
				"ou était dans une application en plein écran ou absente de la config, comme un jeu.",
			))
		time.sleep(0.2)
	keeping_front(act)


def keeping_front(act: Callable[[], object]) -> None:
	""" Gives the user their window back when the action has put another in front. """
	previous = windll.user32.GetForegroundWindow()
	act()
	if windll.user32.GetForegroundWindow() != previous and (window := auto.ControlFromHandle(previous)):
		window.SetFocus()


def press_now(control: auto.Control) -> None:
	""" Presses the element through the first pattern it has of those a click would use, a gone element having none. """
	if isinstance(invoke := control.GetPattern(auto.PatternId.InvokePattern), auto.InvokePattern):
		invoke.Invoke()
	elif isinstance(toggle := control.GetPattern(auto.PatternId.TogglePattern), auto.TogglePattern):
		toggle.Toggle()
	elif isinstance(item := control.GetPattern(auto.PatternId.SelectionItemPattern), auto.SelectionItemPattern):
		item.Select()
	elif isinstance(expand := control.GetPattern(auto.PatternId.ExpandCollapsePattern), auto.ExpandCollapsePattern):
		expand.Collapse() if expand.ExpandCollapseState == auto.ExpandCollapseState.Expanded else expand.Expand()
	elif legacy := control.GetLegacyIAccessiblePattern():
		legacy.DoDefaultAction()
	else:
		raise RefusedError(tr("This element is gone: read the window again.", "Cet élément n'existe plus, relis la fenêtre."))

