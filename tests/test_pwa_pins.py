""" The conversations pinned at the top of the list, on a PC and on a phone, in a headless Chrome. """
# Imports
import time

import pytest
from pwa_pages import Devtools
from test_pwa_gestures import Gestures, tell
from test_pwa_interface import box, chrome, drawer_of_days, hub_page, row
from waiting import eventually

# Constants
__all__ = ["chrome"]
pytestmark: pytest.MarkDecorator = pytest.mark.browser
LISTED: str = "[...document.getElementById('list').children].map((node) => node.querySelector('.label, span').textContent)"
""" The headings and the titles of the list, from its top. """
SENT: str = "(window.__sent || []).filter((each) => each.kind === 'pin')"
HEADER: str = "document.getElementById('pin')"


# Functions
def change(page: Gestures, number: int, *, child: str = "", top_at: float = 0) -> None:
	tell(page, {
		"kind": "conversation", "id": f"c{number}", "title": f"Plan {number}", "runner": "pc", "account": "",
		"updated": int(time.time()) - number, "cwd": "", "session": f"s{number}", "child": child, "top_at": top_at,
	})


def test_a_row_is_pinned_under_the_mouse_and_unpinned_from_its_header(chrome: Devtools) -> None:
	with hub_page(chrome, {}, touch=False) as page:
		change(page, 2)
		change(page, 3)
		pin = f"{row(3)}.parentElement.querySelector('.row-pin')"
		assert not page.run(f"{pin}.checkVisibility()")
		x, y = page.middle(row(3))
		page.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
		eventually(lambda: page.run(f"{pin}.checkVisibility()"), "the pin under the mouse")
		assert box(page, f"{row(3)}.querySelector('.meta')")["right"] <= box(page, pin)["left"]
		page.press(pin)
		assert page.run(SENT) == [{"kind": "pin", "conversation": "c3", "on": True}]

		change(page, 3, top_at=20)
		page.press(row(3))
		eventually(lambda: page.run(f"{HEADER}.ariaLabel") == "Unpin the conversation", "the conversation to open")
		assert page.run(f"{HEADER}.ariaPressed") == "true"
		page.press(HEADER)
		assert page.run(f"{SENT}.at(-1)") == {"kind": "pin", "conversation": "c3", "on": False}


def test_pinned_conversations_and_sister_sessions_stay_above_the_days_in_the_order_they_were_pinned(chrome: Devtools) -> None:
	with hub_page(chrome, {}, touch=False) as page:
		change(page, 2)
		change(page, 3, top_at=20)
		change(page, 4, child="running", top_at=10)
		assert page.run(LISTED) == ["Pinned", "Plan 4", "Plan 3", "Today", "Plan 2", "Jan 1", "Missions"]
		assert "Plan 4" not in str(page.run("document.getElementById('children').textContent"))


def test_a_phone_pins_a_row_dragged_right_which_the_deletion_of_its_day_then_spares(chrome: Devtools) -> None:
	with drawer_of_days(chrome) as phone:
		x, y = map(round, phone.middle(row(2)))
		phone.swipe((x - 60, y), (x + 100, y))
		phone.press("document.querySelector('.swipe-row.revealed .row-actions button')")
		assert phone.run(SENT) == [{"kind": "pin", "conversation": "c2", "on": True}]
		change(phone, 2, top_at=10)
		assert phone.run(LISTED) == ["Pinned", "Plan 2", "Today", "Plan 3", "Yesterday", "Plan 4", "Jan 1", "Missions"]

		phone.press("document.querySelector('#list .day button')")
		warned = str(phone.run("document.querySelector('dialog.bulk[open]').textContent"))
		assert "Plan 3" in warned and "Plan 2" not in warned

