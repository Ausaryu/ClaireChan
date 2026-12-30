""" The Discord page in a headless Chrome on a real hub, a fake PC answering what it asks: its channels, their messages and files. """
# Imports
import json
from pathlib import Path

import pytest
import stouputils as stp
from fastapi import FastAPI
from pwa_pages import STATIC, Devtools
from stouputils.typing import JsonDict
from test_pwa_dictation import on_hub
from test_pwa_gestures import Gestures
from waiting import eventually

from clairechan.hub.server import Hub, create_app
from clairechan.hub.store import Store
from clairechan.hub_protocol import to_runner
from clairechan.hub_protocol.discord import (
	Answer,
	Ask,
	Browse,
	Browsed,
	Content,
	File,
	ListRooms,
	OpenFile,
	Page,
	ReadRoom,
	Refused,
	Room,
	Rooms,
	Said,
)

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser
HOSTILE: str = '<img src=x onerror="window.__hacked = 1"><script>window.__hacked = 1</script>'
""" What someone of a server may write, or name themself, a channel or a file. """
FIRST: int = 1_440_000_000_000_000_000
GENERAL, HELP, POST, HACKED, ADA = "11", "12", "13", "14", "15"
SHOWN: str = """({
	title: document.getElementById("discord-title").textContent, path: location.pathname, errors: window.__errors,
	told: document.getElementById("discord-told").textContent, body: document.getElementById("discord-body").innerText,
	texts: [...document.querySelectorAll(".discord-text")].map((text) => text.textContent),
	aimed: document.querySelector(".discord-message.aimed .discord-text")?.textContent ?? "",
	hacked: window.__hacked ?? 0, foreign: document.querySelectorAll("#discord :is(script, iframe, a, img[src='x'])").length,
	wide: [...document.querySelectorAll("#discord, #discord *")].filter((each) => each.checkVisibility()
		&& each.getBoundingClientRect().right > innerWidth + 1).map((each) => each.id || each.className),
})"""
""" What the page shows, `wide` being what goes past the edge of the screen, and `foreign` what no message may put there. """


# Classes
class FakePc:
	""" Answers the hub as the PC does, with a server of a hundred and twenty messages. """

	def __init__(self, hub: Hub) -> None:
		self.hub = hub
		self.private = False
		self.said: list[Said] = [message(number, GENERAL, f"Line {number}") for number in range(120)]
		self.said += [
			message(120, POST, "Answer for <@7> in <#11>", reply_to="5"),
			message(121, HACKED, HOSTILE, name=HOSTILE, files=[
				File("1", "cat.png", 2_400_000, "image/png"), File("2", f"{HOSTILE}.html", 700, "text/html"),
			]),
			message(122, ADA, "Between us"),
		]

	async def send_text(self, frame: str) -> None:
		match to_runner.DECODER.decode(frame):
			case Browse(request=request, what=what):
				self.hub.asked[request].set_result(Browsed(request, self.answer(what)))
			case _:
				pass

	def answer(self, what: Ask) -> Answer:
		match what:
			case ListRooms():
				rooms = [
					Room(GENERAL, "Lab", "1", "general", "text", "0", self.said[119].id),
					Room(HELP, "Lab", "1", "help", "forum", "0", "0"),
					Room(POST, "Lab", "1", "How do I start?", "public_thread", HELP, self.said[120].id),
					Room(HACKED, HOSTILE, "2", HOSTILE, "text", "0", self.said[121].id),
				]
				letters = [Room(ADA, "", "0", "ada", "dm", "0", self.said[122].id)] if self.private else []
				return Rooms([*rooms, *letters], private=self.private, online=True)
			case ReadRoom(room=room, before=before, words=words):
				found = [
					said for said in self.said
					if words in said.text and room in {0, int(said.room)} and (not before or int(said.id) < before)
				]
				return Page(found[-50:], more=len(found) > 50)
			case OpenFile(file=1):
				return Content("image/png", (STATIC / "icon-192.png").read_bytes())
			case OpenFile():
				return Refused("This file is too large to go through the hub.")


# Functions
def message(number: int, room: str, text: str, *, name: str = "Ada", reply_to: str = "0", files: list[File] | None = None) -> Said:
	return Said(
		id=str(FIRST + (number << 22)), room=room, author="7", name=name, bot=False, text=text, at=1_763_000_000 + number,
		edited=False, reply_to=reply_to, files=files or [],
	)


@pytest.fixture
def app(store: Store, tmp_path: Path) -> FastAPI:
	return create_app(store, ["127.0.0.0/8"], machines=tmp_path / "machines.toml")


@pytest.fixture
def pc(app: FastAPI) -> FakePc:
	hub: Hub = app.state.hub
	pc = FakePc(hub)
	vars(hub)["runners"]["pc"] = pc
	return pc


def shown(page: Gestures) -> JsonDict:
	seen = page.run(SHOWN)
	assert stp.is_generic_instance(seen, dict[str, object])
	assert (seen["errors"], seen["wide"], seen["hacked"], seen["foreign"]) == ([], [], 0, 0)
	return seen


def click(page: Gestures, text: str) -> None:
	""" Presses the button of the page that starts with `text`. """
	script = f"""(() => {{
		const buttons = [...document.querySelectorAll("#discord-body button")];
		const found = buttons.find((each) => each.textContent.startsWith({json.dumps(text)}));
		found?.scrollIntoView({{ block: "center" }});
		return found;
	}})()"""
	eventually(lambda: page.run(f"Boolean({script})"), f"the button {text}")
	page.press(script)


def reads(page: Gestures, first: str, last: str, count: int) -> None:
	""" Waits for the page to show these messages. """
	def there() -> bool:
		texts = shown(page)["texts"]
		return stp.is_generic_instance(texts, list[str]) and len(texts) == count and (texts[0], texts[-1]) == (first, last)

	eventually(there, f"the messages from {first} to {last}")


@pytest.mark.parametrize("screen", ["phone", "pc"])
def test_a_channel_is_read_back_and_a_result_opens_it_there(
	chrome: Devtools, store: Store, app: FastAPI, pc: FakePc, screen: str,
) -> None:
	assert pc.said
	with on_hub(chrome, app, store, touch=screen == "phone", path="discord") as page:
		click(page, "#general")
		reads(page, "Line 70", "Line 119", 50)
		assert (shown(page)["path"], shown(page)["title"]) == ("/discord/11", "#general")
		assert "2025" in str(shown(page)["body"]), "a message of another year tells it"
		body = "document.getElementById('discord-body')"
		assert page.run(f"{body}.scrollHeight - {body}.scrollTop - {body}.clientHeight < 2"), "it opens on the last message"
		click(page, "Older messages")
		reads(page, "Line 20", "Line 119", 100)

		page.press("document.getElementById('discord-words')")
		page.type("Line 3")
		page.run("document.getElementById('discord-search').requestSubmit()")
		reads(page, "Line 39", "Line 3", 11)
		page.press("document.querySelector('.discord-found button')")
		reads(page, "Line 0", "Line 39", 40)
		assert shown(page)["aimed"] == "Line 39"
		click(page, "Latest messages")
		reads(page, "Line 70", "Line 119", 50)

		page.press("document.getElementById('close-discord')")
		eventually(lambda: shown(page)["path"] == "/discord", "the list")
		click(page, "#help")
		eventually(lambda: "Posts: 1" in str(shown(page)["body"]), "the posts")
		click(page, "How do I start?")
		reads(page, "Answer for @Ada in #general", "Answer for @Ada in #general", 1)


def test_what_strangers_wrote_runs_nothing_and_their_pictures_show(chrome: Devtools, store: Store, app: FastAPI, pc: FakePc) -> None:
	assert pc.said
	with on_hub(chrome, app, store, touch=True, path="discord") as page:
		click(page, f"#{HOSTILE}")
		reads(page, HOSTILE, HOSTILE, 1)
		assert page.run("document.title").__str__().startswith(f"#{HOSTILE}")
		click(page, "cat.png (2.4 MB)")
		picture = "document.querySelector('.discord-file img')"
		eventually(lambda: page.run(f"{picture}?.naturalWidth") == 192, "the picture")
		click(page, HOSTILE)
		eventually(lambda: "This file is too large" in str(shown(page)["body"]), "why the file does not come")

		# The page coming back reads the channel again, and the picture stays
		pc.said.append(message(130, HACKED, "One more"))
		page.run("document.dispatchEvent(new Event('visibilitychange'))")
		reads(page, HOSTILE, "One more", 2)
		assert page.run(f"{picture}.checkVisibility()")


def test_the_page_tells_a_pc_that_is_off_and_private_messages_that_are_hidden(
	chrome: Devtools, store: Store, app: FastAPI, pc: FakePc,
) -> None:
	with on_hub(chrome, app, store, touch=True, path="discord") as page:
		eventually(lambda: "Hidden. To show them here" in str(shown(page)["body"]), "the private messages to be told hidden")
		pc.private = True
		page.press("document.getElementById('discord-again')")
		click(page, "ada")
		reads(page, "Between us", "Between us", 1)

		hub: Hub = app.state.hub
		del hub.runners["pc"]
		page.run("location.reload()")
		told = "document.getElementById('discord-told')?.textContent"
		eventually(lambda: "The PC is off or away" in str(page.run(told)), "the page to tell that the PC is off")
		assert shown(page)["texts"] == []

