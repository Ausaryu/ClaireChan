""" The terminal of a conversation in the page: the panel beside it, what it asks of the machine and what it shows. """
# Imports
import json

import pytest
from pwa_pages import QUESTIONS_MOCK, Devtools
from stouputils.typing import JsonDict
from test_pwa_addresses import MOCK, pick
from test_pwa_gestures import Gestures, tell
from test_pwa_interface import box, hub_page
from waiting import eventually

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser
PANEL: str = "document.getElementById('shell-panel')"
GRIP: str = "document.getElementById('shell-grip')"
SHOWN: str = "JSON.stringify(['shell-panel', 'context'].filter((id) => !document.getElementById(id).hidden))"
ROWS: str = "document.querySelector('#shell-screen .xterm-rows').innerText"


# Functions
def asked(page: Gestures) -> list[JsonDict]:
	return [each["asked"] for each in json.loads(str(page.run("JSON.stringify(window.__sent || [])"))) if each["kind"] == "shell"]


def click(page: Gestures, name: str) -> None:
	page.run(f"document.getElementById('{name}').click()")


def test_the_terminal_takes_the_place_of_the_context_and_grows_by_its_edge(chrome: Devtools) -> None:
	with hub_page(chrome, {}, mock=QUESTIONS_MOCK) as page:
		page.call("Emulation.setDeviceMetricsOverride", {"width": 1400, "height": 800, "deviceScaleFactor": 1, "mobile": False})
		eventually(lambda: page.run(SHOWN) == '["context"]', "the context, open where it fits")
		click(page, "shell")
		assert page.run(SHOWN) == '["shell-panel"]'
		eventually(lambda: [each["kind"] for each in asked(page)] == ["open"], "the terminal to be asked")
		tell(page, {"kind": "shell", "conversation": "c1", "text": "Password: ", "reset": True, "ended": False})
		eventually(lambda: "Password:" in str(page.run(ROWS)), "what it printed")
		page.call("Input.insertText", {"text": "secret"})
		eventually(lambda: {"kind": "type", "text": "secret"} in asked(page), "what is typed to be sent")

		assert asked(page)[0]["new"], "one starts as the user asks for it"
		grip, columns = box(page, GRIP), asked(page)[0]["columns"]
		left, width = grip["left"] + 3, box(page, PANEL)["width"]
		for kind, x in (("mousePressed", left), ("mouseMoved", left - 60), ("mouseReleased", left - 60)):
			page.call("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": 300, "button": "left", "buttons": 1, "clickCount": 1})
		assert box(page, PANEL)["width"] == width + 60
		eventually(lambda: asked(page)[-1].get("columns", 0) > columns, "the wider terminal to be asked")
		assert not asked(page)[-1]["new"], "a password typed as its terminal ends reaches no other"

		click(page, "toggle-context")
		assert page.run(SHOWN) == '["context"]'
		click(page, "shell")
		click(page, "shell")
		assert {"kind": "close"} not in asked(page), "hiding it leaves it running"
		click(page, "shell")
		click(page, "close-shell")
		assert "shell-panel" not in str(page.run(SHOWN))
		assert {"kind": "close"} in asked(page)
		assert page.run("window.__errors") == []


@pytest.mark.parametrize(("width", "height"), [(390, 844), (900, 1100)])
def test_the_terminal_covers_the_right_of_a_narrow_page(chrome: Devtools, width: int, height: int) -> None:
	with hub_page(chrome, {}, mock=QUESTIONS_MOCK) as page:
		page.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": True})
		before = box(page, "document.querySelector('.app > .main')")
		click(page, "shell")
		eventually(lambda: asked(page), "the terminal to be asked")
		eventually(lambda: box(page, PANEL)["right"] == (width if width == 390 else width - 60), "the panel at the right")
		assert box(page, "document.querySelector('.app > .main')") == before
		assert box(page, "document.getElementById('close-shell')")["right"] <= width


def test_the_terminal_opens_by_itself_when_a_command_waits_for_the_password_and_takes_the_keyboard(chrome: Devtools) -> None:
	with hub_page(chrome, {}, mock=QUESTIONS_MOCK) as page:
		tell(page, {"kind": "shell_asked", "conversation": "c1"})
		assert "shell-panel" in str(page.run(SHOWN))
		eventually(lambda: page.run("document.activeElement.className") == "xterm-helper-textarea", "the focus in the terminal")

		click(page, "close-shell")
		page.run("document.getElementById('text').value = 'Et le menu'")
		page.run("document.getElementById('text').focus()")
		tell(page, {"kind": "shell_asked", "conversation": "c1"})
		assert "shell-panel" in str(page.run(SHOWN))
		assert page.run("document.activeElement.id") == "text"


def test_each_conversation_keeps_its_own_terminal_open(chrome: Devtools) -> None:
	with hub_page(chrome, {}, mock=MOCK) as page:
		page.call("Emulation.setDeviceMetricsOverride", {"width": 1400, "height": 800, "deviceScaleFactor": 1, "mobile": False})
		click(page, "shell")
		tell(page, {"kind": "shell_asked", "conversation": "c2"})
		for title, conversation in (("Report", "c2"), ("Missions", "c1"), ("Report", "c2")):
			page.run("window.__sent = []")
			pick(page, title)
			eventually(lambda: asked(page), "the terminal to be asked")
			sent = json.loads(str(page.run("JSON.stringify(window.__sent)")))
			assert {each["conversation"] for each in sent if each["kind"] == "shell"} == {conversation}
			tell(page, {"kind": "shell", "conversation": conversation, "text": f"in {title}", "reset": True, "ended": False})
			eventually(lambda name=title: str(page.run(ROWS)).split("\n")[0].strip() == f"in {name}", "its own terminal")

		click(page, "close-shell")
		pick(page, "Missions")
		assert "shell-panel" in str(page.run(SHOWN))
		pick(page, "Report")
		assert "shell-panel" not in str(page.run(SHOWN))


def test_a_terminal_that_ended_leaves_the_page_and_starts_anew_when_opened_again(chrome: Devtools) -> None:
	with hub_page(chrome, {}, mock=MOCK) as page:
		over = {"kind": "shell", "text": "", "reset": False, "ended": True}
		for conversation in ("c1", "c2"):
			tell(page, {"kind": "shell_asked", "conversation": conversation})
			tell(page, over | {"conversation": conversation})
		assert "shell-panel" not in str(page.run(SHOWN))
		pick(page, "Report")
		assert "shell-panel" not in str(page.run(SHOWN))

		click(page, "shell")
		tell(page, over | {"conversation": "c2", "text": "Not connected.", "reset": True})
		eventually(lambda: "Not connected." in str(page.run(ROWS)), "why there is none")

