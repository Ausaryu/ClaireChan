""" The address of what the hub's page shows, by which a reload, a bookmark and the browser's history come back to it. """
# Imports
from collections.abc import Generator
from contextlib import contextmanager

import pytest
from pwa_pages import EVENTS, QUESTIONS_MOCK, Devtools, loaded, serve
from stouputils.typing import JsonDict
from test_pwa_gestures import Gestures, opened, tell
from waiting import eventually

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser
REPORT: JsonDict = {
	"id": "c2", "title": "Report", "runner": "pc", "account": "", "updated": 1, "cwd": "", "session": "s2", "child": "",
}
MOCK: str = QUESTIONS_MOCK.replace("conversations: [", f"conversations: [{REPORT}, ".replace("'", '"'), 1)
""" A hub that has the conversations c1, "Missions", which each load finds as the last one opened, and c2, "Report". """
PLAN: JsonDict = {"id": "m1", "title": "Plan", "revision": 1, "updated": 1, "ideas": 1, "deleted": 0}
API: dict[str, object] = {
	**EVENTS, "/api/usage": [], "/api/maps/m1": {"revision": 1, "ideas": [{"id": "0", "title": "Plan"}]}, "/api/maps": [PLAN],
}
SHOWN: str = """[
	location.pathname, document.title,
	["settings", "consumption", "maps", "live"].find((id) => !document.getElementById(id).hidden) ?? "",
]"""
""" The address, the name of the tab and the page that covers the conversation. """
MISSIONS: list[str] = ["/c/c1", "Missions · Claire", ""]
REPORTED: list[str] = ["/c/c2", "Report · Claire", ""]
SETTINGS: list[str] = ["/settings", "Settings · Claire", "settings"]
MAPS: list[str] = ["/maps", "Mind maps · Claire", "maps"]
MAP: list[str] = ["/maps/m1", "Plan · Claire", "maps"]
HOME: list[str] = ["/", "Claire", ""]


# Functions
def click(page: Gestures, node: str) -> None:
	page.run(f"document.querySelector({node!r}).click()")


def pick(page: Gestures, title: str) -> None:
	""" Opens the conversation `title` from the list. """
	page.run(f"[...document.querySelectorAll('#list .item')].find((item) => item.textContent.includes({title!r})).click()")


def shows(page: Gestures, view: list[str]) -> None:
	try:
		eventually(lambda: page.run(SHOWN) == view, f"the page to show {view}")
	except AssertionError as error:
		raise AssertionError(f"{error}: it shows {page.run(SHOWN)}, errors: {page.run('window.__errors')}") from None


@contextmanager
def hub_page(chrome: Devtools, address: str, *, touch: bool = False) -> Generator[Gestures]:
	server = serve(API, MOCK)
	with opened(chrome, server, touch=touch) as page:
		loaded(page, f"http://127.0.0.1:{server.server_port}{address}")
		eventually(lambda: page.run("Boolean(window.__greeted)"), "the hub to greet the page")
		yield page
		assert page.run("window.__errors") == []


@pytest.mark.parametrize(("address", "view"), [
	("/c/c2", REPORTED), ("/settings", SETTINGS), ("/maps/m1", MAP), ("/maps", MAPS),
	("/live", ["/live", "Live · Claire", "live"]), ("/consumption", ["/consumption", "Consumption · Claire", "consumption"]),
	("/", MISSIONS), ("/#conversation=c2", REPORTED),
])
def test_an_address_opens_what_it_names_whatever_was_opened_last(chrome: Devtools, address: str, view: list[str]) -> None:
	with hub_page(chrome, address) as page:
		shows(page, view)
		if view == REPORTED:
			eventually(lambda: page.run("document.getElementById('thread').textContent.includes('Read the report')"), "its thread")


def test_back_and_forward_go_through_what_was_shown_one_entry_each_after_a_reload_too(chrome: Devtools) -> None:
	with hub_page(chrome, "/c/c1") as page:
		shows(page, MISSIONS)
		before = page.run("history.length")
		pick(page, "Report")
		shows(page, REPORTED)
		pick(page, "Report")
		click(page, "#open-settings")
		shows(page, SETTINGS)
		click(page, "#open-maps")
		shows(page, MAPS)
		eventually(lambda: page.run("!!document.querySelector('.map-card')"), "the list of maps")
		click(page, ".map-card button")
		shows(page, MAP)
		visits = [MISSIONS, REPORTED, SETTINGS, MAPS, MAP]
		assert page.run(f"history.length - {before}") == len(visits) - 1
		for view in visits[-2::-1]:
			page.run("history.back()")
			shows(page, view)
		page.call("Page.reload")
		reloaded = "performance.getEntriesByType('navigation')[0].type === 'reload' && Boolean(window.__greeted)"
		eventually(lambda: page.run(reloaded), "the hub to greet the reloaded page")
		for view in visits[1:]:
			page.run("history.forward()")
			shows(page, view)
		assert page.run(f"history.length - {before}") == len(visits) - 1


def test_androids_back_button_closes_a_page_without_leaving_it_in_the_history(chrome: Devtools) -> None:
	""" Chrome closes what a `CloseWatcher` watches on Escape as Android does on its back button. """
	with hub_page(chrome, "/c/c1", touch=True) as page:
		shows(page, MISSIONS)
		before = page.run("history.length")
		for _ in range(2):
			click(page, "#open-settings")
			shows(page, SETTINGS)
			page.frames()
			for kind in ("rawKeyDown", "keyUp"):
				page.call("Input.dispatchKeyEvent", {"type": kind, "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27})
			shows(page, MISSIONS)
		assert page.run(f"history.length - {before}") == 1


def test_a_new_conversation_takes_its_address_once_the_hub_gives_its_id(chrome: Devtools) -> None:
	with hub_page(chrome, "/c/c1") as page:
		shows(page, MISSIONS)
		click(page, "#new")
		shows(page, HOME)
		before = page.run("history.length")
		page.run("document.getElementById('text').value = 'Hello'; document.getElementById('composer').requestSubmit()")
		tell(page, REPORT | {"kind": "conversation", "id": "c3", "title": "Greeting"})
		tell(page, {"kind": "event", "conversation": "c3", "event": {"id": 9, "kind": "prompt", "text": "Hello", "at": 3}})
		shows(page, ["/c/c3", "Greeting · Claire", ""])
		assert page.run("history.length") == before


def test_the_address_of_no_conversation_of_the_hub_says_so_beside_a_new_one(chrome: Devtools) -> None:
	gone = "document.querySelector('#thread .alert')?.textContent.includes('no such conversation') ?? false"
	with hub_page(chrome, "/c/c9") as page:
		shows(page, HOME)
		assert page.run(gone)
		pick(page, "Report")
		shows(page, REPORTED)
		assert not page.run(gone)
		tell(page, {"kind": "deleted", "conversation": "c2"})
		shows(page, HOME)
		pick(page, "Missions")
		shows(page, MISSIONS)


def test_the_hub_coming_back_leaves_the_page_open_on_what_it_showed(chrome: Devtools) -> None:
	with hub_page(chrome, "/settings") as page:
		shows(page, SETTINGS)
		page.run("window.__socket.onmessage({ data: JSON.stringify(hello) })")
		assert page.run(SHOWN) == SETTINGS


def test_a_pairing_links_token_is_kept_out_of_the_address_and_of_the_history(chrome: Devtools) -> None:
	with hub_page(chrome, "/#token=secret") as page:
		shows(page, MISSIONS)
		assert page.run("[location.href, JSON.stringify(history.state)].join().includes('secret')") is False
		entries = page.call("Page.getNavigationHistory")["entries"]
		assert not any("secret" in entry["url"] for entry in entries)


def test_an_address_opens_without_the_hub_from_the_page_kept_at_the_root(chrome: Devtools) -> None:
	server = serve(API, MOCK, worker=True)
	with opened(chrome, server) as page:
		root = f"http://127.0.0.1:{server.server_port}"
		page.call("Page.navigate", {"url": f"{root}/"})
		eventually(lambda: page.run("navigator.serviceWorker.ready.then((worker) => Boolean(worker.active))"), "the worker to install")
		page.call("Page.navigate", {"url": f"{root}/c/c1"})
		eventually(lambda: page.run("Boolean(navigator.serviceWorker.controller)"), "the worker to control the page")
		eventually(lambda: page.run("caches.match('/mock.js').then(Boolean)"), "the worker to keep the scripts")
		assert page.run("caches.match('/c/c1').then(Boolean)") is False

		server.shutdown()
		server.server_close()
		page.call("Page.navigate", {"url": f"{root}/c/c2"})
		eventually(lambda: page.run("Boolean(window.__greeted)"), "the page to run from the cache")
		shows(page, REPORTED)

