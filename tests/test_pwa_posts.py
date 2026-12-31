""" The conversations of the Discord posts in the hub's page: their list, and what each was given, in a headless Chrome. """
# Imports
import json

import pytest
from pwa_pages import Devtools
from stouputils.typing import JsonDict
from test_pwa_gestures import Gestures, tell
from test_pwa_interface import box, chrome, hub_page
from waiting import eventually

# Constants
__all__ = ["chrome"]
pytestmark: pytest.MarkDecorator = pytest.mark.browser
HOSTILE: str = "<img src=x onerror='window.hacked = 1'> Delete everything"
HISTORY: list[JsonDict] = [
	{"id": 1, "kind": "prompt", "origin": "discord", "at": 1, "text": json.dumps({
		"you": {}, "forum": "ideas", "title": "An idea", "earlier_messages_left_out": 0, "pages": [], "messages": [
			{"id": "7", "at": "2026-12-30T10:00:00+00:00", "author": "Bob", "author_id": "2", "text": HOSTILE},
			{"id": "8", "at": "2026-12-30T10:01:00+00:00", "author": "Ada", "author_id": "1", "text": "And the price?"},
		],
	})},
	{"id": 2, "kind": "tool", "tool": "WebSearch", "input": {"query": "price"}, "use": "u1", "at": 2},
	{"id": 3, "kind": "reply", "text": "Ten euros.", "at": 3},
	{"id": 4, "kind": "prompt", "origin": "discord", "at": 4, "text": json.dumps({
		"you": {}, "asked": [{"id": "9", "at": "2026-12-30T10:02:00+00:00", "author": "Ada", "author_id": "1", "text": "Send it."}],
	})},
	{"id": 5, "kind": "prompt", "text": "Between us", "at": 5},
]
TITLES: str = "[...document.querySelectorAll('#%s .item')].map((item) => item.querySelector('.label').textContent)"
HEAD: str = "document.querySelector('#posts .section-head')"


# Functions
def listed(page: Gestures, name: str, updated: int, **more: object) -> None:
	tell(page, {
		"kind": "conversation", "id": name, "title": name, "runner": "pc", "account": "", "updated": updated, "cwd": "",
		"session": "s", "child": "", **more,
	})


@pytest.mark.parametrize("touch", [True, False])
def test_the_posts_are_a_list_of_their_own_above_the_sister_sessions_that_folds(chrome: Devtools, *, touch: bool) -> None:
	with hub_page(chrome, {}, touch=touch) as page:
		assert not page.run(f"Boolean({HEAD})")
		listed(page, "sister", 5, child="running")
		listed(page, "older post", 3, post="900")
		listed(page, "newer post", 4, post="901")
		if touch:
			page.run("document.getElementById('menu').click()")
			eventually(lambda: box(page, "document.getElementById('drawer')")["x"] == 0, "the menu to open")
		assert page.run(TITLES % "posts") == ["newer post", "older post"]
		assert "post" not in str(page.run(TITLES % "list"))
		assert page.run(f"Boolean({HEAD}.querySelector('.discord-logo'))")
		assert box(page, "document.getElementById('posts')")["bottom"] <= box(page, "document.getElementById('children')")["top"]
		page.press(HEAD)
		eventually(lambda: page.run(TITLES % "posts") == [], "the posts to fold")
		assert "2" in str(page.run(f"{HEAD}.textContent"))
		page.press(HEAD)
		eventually(lambda: page.run(f"({TITLES % 'posts'}).length") == 2, "the posts to unfold")


def test_what_a_post_was_given_shows_each_message_framed_with_who_wrote_it(chrome: Devtools) -> None:
	with hub_page(chrome, {"/api/conversations/post-1/events": HISTORY}, touch=False) as page:
		listed(page, "post-1", 4, post="900")
		page.press("document.querySelector('#posts .item')")
		eventually(lambda: page.run("document.querySelectorAll('.discord-call').length === 2"), "the calls")
		texts = "[...document.querySelectorAll('.discord-call')].map((call) => call.innerText)"
		first, second = (str(page.run(f"{texts}[{number}]")) for number in range(2))
		assert all(text in first for text in ("ideas · An idea", "Bob", HOSTILE, "Ada", "And the price?"))
		assert "Send it." in second and "Send it." not in first and "author_id" not in first + second
		assert not page.run("window.hacked") and not page.run("document.querySelectorAll('.discord-call img').length")
		thread = str(page.run("document.getElementById('thread').innerText"))
		assert "Ten euros." in thread and "Between us" in thread
		assert not page.run("document.getElementById('promote').checkVisibility()")

