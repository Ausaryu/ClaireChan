""" The menu of a message the user sent, by right click, hover button, keyboard or long press, and Fork and Rewind from it. """
# Imports
import json
from collections.abc import Generator
from contextlib import contextmanager

import pytest
import stouputils as stp
from pwa_pages import Devtools
from stouputils.typing import JsonDict
from test_pwa_gestures import Gestures, driven
from waiting import eventually

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser
TEXT: str = "https://example.com is the old site: build it again, keeping every page"
SENT: list[JsonDict] = [
	{"id": 1, "kind": "prompt", "text": TEXT, "at": 1},
	{"id": 2, "kind": "reply", "text": "Done.", "at": 2},
]
MENU: str = "document.querySelector('dialog.sheet[open]')"
ENTRIES: list[str] = ["Copy", "Send again", "Take back", "Fork conversation from here", "Rewind to here"]
MESSAGE: str = "document.querySelector('.msg.mine .fold')"
BUTTON: str = "document.querySelector('.msg.mine .message-more')"
FILES: list[JsonDict] = [
	{"path": "D:/site/index.html", "action": "restore"}, {"path": "D:/site/new.css", "action": "delete"},
	{"path": "D:/site/shared.js", "action": "kept"},
]
HUB: str = """
window.__calls = [];
const fetched = window.fetch;
const json = (body, status = 200) => new Response(JSON.stringify(body), { status });
const fork = { id: "c2", title: "Missions (fork)", runner: "pc", account: "", updated: 3, cwd: "", session: "s2", child: "" };
const note = { id: 5, kind: "branched", from: "c1", title: "Missions", rewound: false, at: 5 };
window.fetch = async (url, init = {}) => {
	const path = decodeURIComponent(String(url).replaceAll("+", " "));
	if (path.includes("/c2/events")) return json([note]);
	if (!/\\/(fork|rewind)\\b/.test(path)) return fetched(url, init);
	window.__calls.push(`${init.method || "GET"} ${path}`);
	if (path.includes("/fork")) return json(fork);
	return window.__refusal ? json({ error: window.__refusal }, 409) : json({ exact: window.__exact, files: window.__files });
};
"""
""" The hub's answers to a fork and a rewind, `__files`, `__exact` and `__refusal` telling what a rewind finds. """


# Functions
@contextmanager
def thread(chrome: Devtools, *, touch: bool = False, files: list[JsonDict] = FILES, exact: bool = True) -> Generator[Gestures]:
	with driven(chrome, SENT, ".msg.mine", touch=touch) as page:
		page.run(f"{HUB}; window.__files = {json.dumps(files)}; window.__exact = {json.dumps(exact)};")
		yield page


def entries(page: Gestures) -> list[str]:
	found = page.run(f"[...({MENU}?.querySelectorAll('button') ?? [])].map((row) => row.textContent)")
	assert stp.is_generic_instance(found, list[str])
	return found


def right_click(page: Gestures, node: str) -> None:
	x, y = page.middle(node)
	for kind in ("mousePressed", "mouseReleased"):
		page.call("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, "button": "right", "clickCount": 1})
	page.frames()


def choose(page: Gestures, label: str) -> None:
	page.press(f"[...{MENU}.querySelectorAll('button')].find((row) => row.textContent === '{label}')")


def button(page: Gestures, label: str) -> str:
	""" The button of the dialog of a rewind that says `label`. """
	return f"[...document.querySelectorAll('dialog.question-dialog button')].find((each) => each.textContent === '{label}')"


def offered(page: Gestures, label: str) -> None:
	""" Waits for the dialog of a rewind to offer `label`, once it read what the rewind changes. """
	eventually(lambda: page.run(f"!!{button(page, label)}"), f"the choice {label}")


def calls(page: Gestures) -> list[str]:
	found = page.run("window.__calls")
	assert stp.is_generic_instance(found, list[str])
	return found


def composer(page: Gestures) -> object:
	return page.run("document.getElementById('text').value")


def test_a_right_click_on_a_sent_message_opens_its_menu_at_the_pointer(chrome: Devtools) -> None:
	with thread(chrome) as page:
		x, y = page.middle(MESSAGE)
		right_click(page, MESSAGE)
		assert entries(page) == ENTRIES
		box = page.run(f"(() => {{ const box = {MENU}.getBoundingClientRect(); return [box.x, box.y, box.right, innerWidth]; }})()")
		assert stp.is_generic_instance(box, list[int | float])
		left, top, right, width = box
		assert (abs(top - y) < 2, left <= x <= right <= width) == (True, True)

		page.press("document.querySelector('header')")
		assert entries(page) == []


def test_the_browser_keeps_its_menu_on_a_link_and_on_selected_text(chrome: Devtools) -> None:
	with thread(chrome) as page:
		page.run("addEventListener('contextmenu', (event) => (window.__kept = !event.defaultPrevented))")
		right_click(page, "document.querySelector('.msg.mine a')")
		assert (page.run("window.__kept"), entries(page)) == (True, [])

		page.run(f"getSelection().selectAllChildren({MESSAGE})")
		right_click(page, MESSAGE)
		assert (page.run("window.__kept"), entries(page)) == (True, [])

		page.run("getSelection().removeAllRanges()")
		right_click(page, "document.querySelector('.msg.hers')")
		assert (page.run("window.__kept"), entries(page)) == (True, [])


def test_the_button_of_a_sent_message_shows_under_the_mouse_and_opens_its_menu(chrome: Devtools) -> None:
	with thread(chrome) as page:
		opacity = f"getComputedStyle({BUTTON}).opacity"
		page.hover(None)
		assert page.run(opacity) == "0"

		page.hover(MESSAGE)
		assert page.run(opacity) == "1"

		page.press(BUTTON)
		assert entries(page) == ENTRIES


def test_the_menu_of_a_message_opens_and_closes_by_the_keyboard(chrome: Devtools) -> None:
	with thread(chrome) as page:
		page.run(f"{BUTTON}.focus({{ focusVisible: true }})")
		assert page.run(f"getComputedStyle({BUTTON}).opacity") == "1"
		page.enter()
		assert (entries(page), page.run("document.activeElement.textContent")) == (ENTRIES, "Copy")

		escape: JsonDict = {"key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27}
		for kind in ("keyDown", "keyUp"):
			page.call("Input.dispatchKeyEvent", {"type": kind} | escape)
		eventually(lambda: entries(page) == [], "the menu to close")


def test_a_long_press_on_a_phone_offers_fork_and_rewind_too(chrome: Devtools) -> None:
	with thread(chrome, touch=True) as phone:
		x, y = phone.middle(MESSAGE)
		phone.call("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
		eventually(lambda: entries(phone) == ENTRIES, "the sheet of the message")
		phone.release()
		assert phone.run(f"getComputedStyle({BUTTON}).display") == "none"


def test_a_fork_opens_the_new_conversation_with_the_message_to_write_on_from(chrome: Devtools) -> None:
	with thread(chrome) as page:
		right_click(page, MESSAGE)
		choose(page, "Fork conversation from here")
		eventually(lambda: composer(page) == TEXT, "the message in the composer")
		assert calls(page) == ["POST /api/conversations/c1/fork?event=1&title=Missions (fork)"]
		note = "document.querySelector('#thread .moved')?.textContent"
		eventually(lambda: "Forked from Missions" in str(page.run(note)), "where it was forked from")
		assert not page.run("document.querySelector('dialog[open]')")


def test_a_rewind_tells_the_files_it_changes_and_leaves_the_choice(chrome: Devtools) -> None:
	with thread(chrome) as page:
		right_click(page, MESSAGE)
		choose(page, "Rewind to here")
		offered(page, "Restore code and conversation")
		shown =page.run("[...document.querySelectorAll('.rewind-files li')].map((each) => each.textContent)")
		assert shown == [
			"D:/site/index.html: goes back", "D:/site/new.css: gets deleted", "D:/site/shared.js: left as it is, changed since",
		]
		assert composer(page) == ""

		page.press(button(page, "Cancel"))
		assert not page.run("document.querySelector('dialog[open]')")
		assert calls(page) == ["GET /api/conversations/c1/rewind?event=1"]


@pytest.mark.parametrize(("label", "files"), [("Restore code and conversation", "true"), ("Restore conversation", "false")])
def test_a_rewind_takes_the_message_back_into_the_composer(chrome: Devtools, label: str, files: str) -> None:
	with thread(chrome) as page:
		right_click(page, MESSAGE)
		choose(page, "Rewind to here")
		offered(page, label)
		page.press(button(page, label))
		eventually(lambda: composer(page) == TEXT, "the message in the composer")
		assert calls(page)[1] == f"POST /api/conversations/c1/rewind?event=1&title=Missions (before rewind)&files={files}"
		assert not page.run("document.querySelector('dialog[open]')")


def test_a_rewind_says_when_no_file_goes_back_and_when_the_history_is_told_as_text(chrome: Devtools) -> None:
	with thread(chrome, files=[], exact=False) as page:
		right_click(page, MESSAGE)
		choose(page, "Rewind to here")
		offered(page, "Restore conversation")
		assert not page.run(f"!!{button(page, 'Restore code and conversation')}")
		text = str(page.run("document.querySelector('dialog.question-dialog').textContent"))
		assert ("told the history as text" in text, "What commands changed stays" in text) == (True, True)


def test_a_rewind_the_hub_refuses_says_why(chrome: Devtools) -> None:
	with thread(chrome) as page:
		page.run("window.__refusal = 'It runs a turn: rewind once done.'")
		right_click(page, MESSAGE)
		choose(page, "Rewind to here")
		eventually(lambda: "rewind once done" in str(page.run("document.getElementById('thread').textContent")), "why")
		assert not page.run("document.querySelector('dialog[open]')")

