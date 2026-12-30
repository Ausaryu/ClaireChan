""" The title of a conversation edited in its place, in the header and in the list, in a headless Chrome. """
# Imports
import pytest
from pwa_pages import Devtools
from test_pwa_gestures import Gestures
from test_pwa_interface import chrome, hub_page, row
from test_pwa_pins import change
from waiting import eventually

# Constants
__all__ = ["chrome"]
pytestmark: pytest.MarkDecorator = pytest.mark.browser
FIELD: str = "document.querySelector('.retitle')"
SENT: str = "(window.__sent || []).filter((each) => each.kind === 'rename')"
HEADER: str = "document.getElementById('title')"


# Functions
def double_click(page: Gestures, node: str) -> None:
	x, y = page.middle(node)
	for count in (1, 2):
		for kind in ("mousePressed", "mouseReleased"):
			page.call("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, "button": "left", "clickCount": count})
	page.frames()
	assert page.run(f"document.activeElement === {FIELD} && getSelection().toString() === {FIELD}.value")


def escape(page: Gestures) -> None:
	for kind in ("keyDown", "keyUp"):
		page.call("Input.dispatchKeyEvent", {"type": kind, "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27})
	page.frames()


def test_a_double_click_on_a_row_edits_its_title_which_the_messages_of_the_hub_leave_alone(chrome: Devtools) -> None:
	with hub_page(chrome, {}, touch=False) as page:
		change(page, 2)
		change(page, 3)
		double_click(page, row(3))
		page.type("My")
		change(page, 2)
		page.type(" name")
		assert page.run(f"{FIELD}.closest('#list') && {FIELD}.value") == "My name"
		page.enter()
		assert page.run(SENT) == [{"kind": "rename", "conversation": "c3", "title": "My name"}]
		assert not page.run(f"!!{FIELD}")
		assert page.run("document.querySelector('#list .current .label').textContent") == "My name"
		assert page.run(f"{HEADER}.textContent") == "My name"


def test_a_double_click_on_the_header_edits_its_title_which_escape_gives_back(chrome: Devtools) -> None:
	with hub_page(chrome, {}, touch=False) as page:
		change(page, 2)
		page.press(row(2))
		double_click(page, HEADER)
		page.type("Dropped")
		escape(page)
		assert not page.run(f"!!{FIELD}") and page.run(f"{HEADER}.checkVisibility() && {HEADER}.textContent") == "Plan 2"
		assert page.run(SENT) == []


@pytest.mark.parametrize("place", ["list", "header"])
def test_a_click_on_another_conversation_keeps_the_title_typed_and_opens_it(chrome: Devtools, place: str) -> None:
	with hub_page(chrome, {}, touch=False) as page:
		change(page, 2)
		change(page, 3)
		page.press(row(3))
		double_click(page, HEADER if place == "header" else row(3))
		page.type("Kept")
		page.press(row(2))
		eventually(lambda: page.run(f"{HEADER}.checkVisibility() && {HEADER}.textContent") == "Plan 2", "the other conversation")
		eventually(lambda: page.run(SENT) == [{"kind": "rename", "conversation": "c3", "title": "Kept"}], "the new title")
		assert not page.run(f"!!{FIELD}")

