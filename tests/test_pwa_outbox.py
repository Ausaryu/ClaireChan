""" What the user sends from the page stays on the device until the hub has it, in a headless Chrome whose network is cut. """
# Imports
from collections.abc import Generator
from contextlib import contextmanager

import pytest
import stouputils as stp
from pwa_pages import EVENTS, QUESTIONS_MOCK, Devtools, loaded, serve
from stouputils.typing import JsonDict
from test_pwa_gestures import Gestures, opened, tell
from waiting import eventually

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser
MOCK: str = QUESTIONS_MOCK + """
// "up", "down" for a hub out of reach, or "mute" for a connection that died without a word, kept over a reload
const net = () => localStorage.getItem("net") || "up";
window.__lost = [];
window.WebSocket = class {
	static OPEN = 1;
	static CLOSED = 3;
	readyState = 0;
	constructor() {
		window.__socket = this;
		setTimeout(() => {
			if (net() === "down") return this.drop();
			this.readyState = 1;
			this.onopen?.();
			this.onmessage?.({ data: JSON.stringify(hello) });
			window.__greeted = true;
		}, 20);
	}
	drop() {
		this.readyState = 3;
		this.onclose?.({ code: 1006 });
	}
	send(line) {
		if (net() === "up") take(this, line);
		else window.__lost.push(JSON.parse(line));
	}
	close() { this.readyState = 3; }
};
"""
PROMPTS: str = "window.__sent.filter((item) => item.kind === 'prompt').map((item) => [item.conversation, item.text])"
WAITING: str = "[...document.querySelectorAll('.msg.queued')].map((node) => node.innerText.split('\\n')[0])"
UNSENT: str = "Not on the hub yet: goes out by itself"


# Functions
@contextmanager
def hub_page(chrome: Devtools, address: str = "/c/c1") -> Generator[Gestures]:
	server = serve(dict(EVENTS), MOCK)
	with opened(chrome, server, touch=True) as page:
		loaded(page, f"http://127.0.0.1:{server.server_port}{address}")
		greeted(page)
		yield page
		assert page.run("window.__errors") == []


def greeted(page: Gestures) -> None:
	eventually(lambda: page.run("Boolean(window.__greeted)"), "the hub to greet the page")


def network(page: Gestures, state: str) -> None:
	page.run(f"localStorage.setItem('net', {state!r}); if ({state!r} === 'down') window.__socket.drop()")


def write(page: Gestures, *texts: str) -> None:
	for text in texts:
		page.run(f"document.getElementById('text').value = {text!r}; document.getElementById('composer').requestSubmit()")


def shows(page: Gestures, script: str, wanted: object) -> None:
	try:
		eventually(lambda: page.run(script) == wanted, f"the page to give {wanted}")
	except AssertionError as error:
		raise AssertionError(f"{error}: it gives {page.run(script)}, errors: {page.run('window.__errors')}") from None


@pytest.mark.parametrize("closed", [False, True])
def test_what_was_written_offline_goes_in_order_once_the_hub_is_back_even_from_a_page_closed_since(
	chrome: Devtools, *, closed: bool,
) -> None:
	with hub_page(chrome) as page:
		network(page, "down")
		write(page, "One.", "Two.", "Three.")
		shows(page, WAITING, [UNSENT] * 3)
		if closed:
			page.call("Page.reload")
			shows(page, WAITING, [UNSENT] * 3)
		assert page.run(PROMPTS) == []

		network(page, "up")
		shows(page, PROMPTS, [["c1", "One."], ["c1", "Two."], ["c1", "Three."]])
		shows(page, WAITING, [])
		# What the hub has does not go again with the next page
		page.call("Page.reload")
		greeted(page)
		write(page, "Four.")
		shows(page, PROMPTS, [["c1", "Four."]])


def test_a_connection_that_died_without_a_word_is_opened_again_and_brings_the_same_message(chrome: Devtools) -> None:
	with hub_page(chrome) as page:
		network(page, "mute")
		write(page, "One.")
		shows(page, "window.__lost.filter((item) => item.kind === 'prompt').length", 1)
		page.run("localStorage.setItem('net', 'up')")
		page.call("Emulation.setVirtualTimePolicy", {"policy": "pauseIfNetworkFetchesPending"})
		shows(page, PROMPTS, [["c1", "One."]])
		assert page.run("window.__ids[0] === window.__lost.find((item) => item.kind === 'prompt').id")


def test_the_messages_that_open_a_conversation_offline_all_go_to_the_same_one(chrome: Devtools) -> None:
	with hub_page(chrome, "/") as page:
		page.run("document.getElementById('new').click()")
		network(page, "down")
		write(page, "One.", "Two.", "Three.")
		shows(page, WAITING, [UNSENT] * 3)
		# The first one taken back leaves the next one to open the conversation
		page.run("document.querySelector('.msg.queued .actions button').click()")
		shows(page, WAITING, [UNSENT] * 2)
		network(page, "up")
		shows(page, PROMPTS, [["", "Two."], ["c2", "Three."]])


def test_a_message_says_why_it_waits_and_one_cut_twice_that_the_user_sends_it(chrome: Devtools) -> None:
	item: JsonDict = {"id": 7, "prompt": "p7", "text": "One.", "images": [], "at": 5}
	with hub_page(chrome) as page:
		for state, why, shown in (
			("waiting", "The sister session waits for a permission.", "Not taken by the session yet, tried again by itself: "),
			("paused", "Its session stopped twice before it answered.", "On hold: its session stopped twice before it answered"),
		):
			tell(page, {"kind": "queue", "conversation": "c1", "items": [item | {"state": state, "why": why}], "busy": False})
			labels = page.run(WAITING)
			assert stp.is_generic_instance(labels, list[str])
			assert [label[:len(shown)] for label in labels] == [shown]
		page.run("[...document.querySelectorAll('.msg.queued .actions button')].at(-1).click()")
		assert page.run("window.__sent.at(-1).kind") == "send_now"

