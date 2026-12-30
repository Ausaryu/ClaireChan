""" The elements of a window, read through UI Automation, and the number each one keeps for as long as it reads the same. """
# Imports
import functools
import itertools
import time
from ctypes import windll
from dataclasses import dataclass
from typing import TYPE_CHECKING

import comtypes.client
import uiautomation as auto

from clairechan.i18n import tr

if TYPE_CHECKING:
	from comtypes.gen.UIAutomationClient import IUIAutomation, IUIAutomationCondition, IUIAutomationElement

# Constants
ELEMENTS: dict[str, Element] = {}
""" What the last read of each window listed, by the number it gave. """
NUMBERS: itertools.count[int] = itertools.count(1)
""" Never gives a number twice: another conversation may read a window between the question and the action. """
BROWSERS: tuple[str, ...] = ("Chrome_WidgetWin_1", "MozillaWindowClass")
""" Window classes of Chromium and Electron (Edge, VS Code, Discord), and of Firefox, which build a page once asked, in about 3 s. """
AWAKE: set[int] = set()
""" Processes already asked for their elements. """
ASLEEP_BELOW: int = 50
""" Fewer elements than this in such a window means it has not built its page yet, which shows hundreds. """
WAKE_S: float = 4.0
WAKE_POLL_S: float = 0.5
SETTLE_S: float = 6.0
""" How long a window has to finish what an action started, within the 30 s a tool call has. """
SETTLE_POLL_S: float = 0.4
LOADING: str = "stop-button"
""" Automation id of the button Firefox shows in place of Reload while a page loads. """
SHOWN: tuple[int, ...] = (
	auto.PropertyId.ControlTypeProperty, auto.PropertyId.NameProperty, auto.PropertyId.ValueValueProperty,
	auto.PropertyId.AutomationIdProperty, auto.PropertyId.BoundingRectangleProperty,
)
""" Properties read in the same request as the elements: one call each would take seconds. """
DESCENDANTS: int = 4
""" `TreeScope_Descendants`. """
LISTED_TYPES: frozenset[str] = frozenset({
	"Button", "CheckBox", "ComboBox", "Edit", "Hyperlink", "ListItem", "MenuItem", "RadioButton", "TabItem", "TreeItem",
})
""" Types of element listed even without a name, as she may act on them. """
MAX_LINES: int = 600
MAX_TEXT: int = 200
""" Letters of a name or a value kept in the listing. """
SCROLL_PART: float = 0.4
""" How far a scroll aims, in window heights: Firefox centers what it brings on screen, so past one half it skips lines. """


# Classes
@dataclass(frozen=True)
class Element:
	""" Something a window shows, which `press` and `fill` act on by its number. """
	control: auto.Control
	app: str
	""" File name of its application's program, in lower case. """
	label: str
	""" Its type, name and value, as listed. """
	window: int = 0
	""" Handle of the window that shows it. """
	runtime_id: tuple[int, ...] = ()
	""" What UI Automation tells it by for as long as it exists. """


# Functions
def listing(control: auto.Control, app: str) -> str:
	""" The window's title and its elements, numbered for `press` and `fill`. """
	if control.ProcessId not in AWAKE and control.ClassName in BROWSERS:
		wake(control)
	AWAKE.add(control.ProcessId)
	return "\n".join([f"{control.Name} ({app})", *lines(number_elements(control, app))])


def changes(window: int, app: str) -> str:
	""" What an action changed in the window since it was last read, once it has settled. """
	control = auto.ControlFromHandle(window) if windll.user32.IsWindow(window) else None
	if not control:
		return tr("Its window is closed.", "Sa fenêtre est fermée.")

	before = {number for number, element in ELEMENTS.items() if element.window == window}
	settle(control)
	after = number_elements(control, app)
	new = {number: label for number, label in after.items() if number not in before}
	gone = len(before - after.keys())
	if not new and not gone:
		return tr("Nothing changed in the window so far.", "Rien n'a changé dans la fenêtre pour l'instant.")

	heading = tr(f"New in {control.Name}, {gone} elements gone:", f"Nouveau dans {control.Name}, {gone} éléments partis :")
	return "\n".join([heading, *lines(new)])


def lines(numbered: dict[str, str]) -> list[str]:
	listed = [f"[{number}] {label}" for number, label in numbered.items()]
	return listed if len(listed) < MAX_LINES else [*listed, tr("And more, not listed.", "Et d'autres, non listés.")]


def number_elements(control: auto.Control, app: str) -> dict[str, str]:
	""" The label of each element the window shows, `MAX_LINES` at most, by its number, which `ELEMENTS` then knows it by. """
	window = control.NativeWindowHandle
	known: dict[tuple[tuple[int, ...], str], str] = {}
	for number, element in list(ELEMENTS.items()):
		if element.window == window or not windll.user32.IsWindow(element.window):
			known[element.runtime_id, element.label] = number
			del ELEMENTS[number]

	numbered: dict[str, str] = {}
	for shown in on_screen(control):
		if (label := describe(shown)) and not in_closed_menu(shown):
			runtime_id = tuple(shown.GetRuntimeId())
			number = known.pop((runtime_id, label), None) or str(next(NUMBERS))
			ELEMENTS[number] = Element(auto.Control(element=shown), app, label, window, runtime_id)
			numbered[number] = label
		if len(numbered) == MAX_LINES:
			break
	return numbered


def settle(control: auto.Control) -> None:
	""" Waits until the window loads nothing and shows as many elements twice in a row, `SETTLE_S` at most. """
	deadline = time.monotonic() + SETTLE_S
	previous = -1
	while time.monotonic() < deadline:
		time.sleep(SETTLE_POLL_S)
		elements = on_screen(control)
		loading = any(element.CachedAutomationId == LOADING for element in elements)
		if len(elements) == previous and not loading:
			return
		previous = len(elements)


def wake(control: auto.Control) -> None:
	""" Waits until a window of `BROWSERS` that has not built its page yet has built it, `WAKE_S` at most. """
	deadline = time.monotonic() + WAKE_S
	first = previous = len(on_screen(control))
	while first < ASLEEP_BELOW and time.monotonic() < deadline:
		time.sleep(WAKE_POLL_S)
		count = len(on_screen(control))
		if count == previous > first:
			return
		previous = count


def on_screen(control: auto.Control) -> list[IUIAutomationElement]:
	""" The window's elements shown on screen. """
	uia = automation()
	shown = uia.CreatePropertyCondition(auto.PropertyId.IsOffscreenProperty, value=False)
	return inside(uia.ElementFromHandle(control.NativeWindowHandle), shown)


def beyond(element: Element, *, down: bool) -> auto.Control | None:
	""" What to bring on screen to scroll the element's column of its page, None when it ends there. """
	if not (window := auto.ControlFromHandle(element.window)):
		return None
	pages = [shown for shown in on_screen(window) if shown.CachedControlType == auto.ControlType.DocumentControl]
	offscreen = automation().CreatePropertyCondition(auto.PropertyId.IsOffscreenProperty, value=True)

	box = element.control.BoundingRectangle
	hidden: dict[int, IUIAutomationElement] = {}
	for other in itertools.chain.from_iterable(inside(page, offscreen) for page in pages):
		area = other.CachedBoundingRectangle
		distance = area.bottom - box.bottom if down else box.top - area.top
		if distance > 0 and area.left < box.right and box.left < area.right:
			hidden[distance] = other
	if not hidden:
		return None

	reach = window.BoundingRectangle.height() * SCROLL_PART
	near = [distance for distance in hidden if distance <= reach]
	return auto.Control(element=hidden[max(near) if near else min(hidden)])


def inside(element: IUIAutomationElement, condition: IUIAutomationCondition) -> list[IUIAutomationElement]:
	""" The element's descendants that meet the condition, in tree order, with their properties of `SHOWN` already read. """
	request = automation().CreateCacheRequest()
	for property_id in SHOWN:
		request.AddProperty(property_id)
	found = element.FindAllBuildCache(DESCENDANTS, condition, request)
	return [found.GetElement(index) for index in range(found.Length)]


def in_closed_menu(element: IUIAutomationElement) -> bool:
	""" Whether it is an entry of a closed menu, which Firefox tells as shown though the menu is not. """
	if element.CachedControlType != auto.ControlType.MenuItemControl:
		return False
	parent = automation().ControlViewWalker.GetParentElement(element)
	return bool(parent and parent.CurrentIsOffscreen)


def tabs(control: auto.Control) -> dict[tuple[int, ...], auto.Control]:
	""" The tabs of the window by their runtime id, those a full tab bar has scrolled out included. """
	uia = automation()
	is_tab = uia.CreatePropertyCondition(auto.PropertyId.ControlTypeProperty, auto.ControlType.TabItemControl)
	found = uia.ElementFromHandle(control.NativeWindowHandle).FindAll(DESCENDANTS, is_tab)
	return {tuple(tab.GetRuntimeId()): auto.Control(element=tab) for tab in map(found.GetElement, range(found.Length))}


@functools.cache
def automation() -> IUIAutomation:
	""" UI Automation's own interface, for the requests that `uiautomation` leaves out. """
	comtypes.client.GetModule("UIAutomationCore.dll")
	from comtypes.gen.UIAutomationClient import CUIAutomation, IUIAutomation
	return comtypes.client.CreateObject(CUIAutomation, interface=IUIAutomation)


def describe(element: IUIAutomationElement) -> str:
	""" Its type, name and value as listed, empty for a container with nothing to say. """
	kind = auto.ControlTypeNames[element.CachedControlType].removesuffix("Control")
	name = element.CachedName.strip()[:MAX_TEXT]
	value = element.GetCachedPropertyValue(auto.PropertyId.ValueValueProperty) if kind in ("Edit", "ComboBox") else ""
	text = value[:MAX_TEXT] if isinstance(value, str) else ""
	if not (name or text or kind in LISTED_TYPES):
		return ""
	return f'{kind} "{name}"' + (f' = "{text}"' if text else "")

