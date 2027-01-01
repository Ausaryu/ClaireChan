""" The Discord page in a headless Chrome on a real hub, a fake PC answering what it asks: its channels, their messages and files. """
# Imports
import json
from pathlib import Path

import msgspec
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
	Act,
	Answer,
	Ask,
	BotActs,
	Browse,
	Browsed,
	Content,
	File,
	Group,
	ListMembers,
	ListRooms,
	Member,
	Members,
	OpenAvatar,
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
HOSTILE: str = '<img src=x onerror="window.hacked = 1"><script>window.hacked = 1</script>'
""" What someone of a server may write, or name themself, a channel or a file. """
TRAPS: str = "\n".join((
	"![cat](https://evil.example/pixel.png) ![own](/api/images/0123456789abcdef0123456789abcdef.png)",
	"[run](javascript:window.hacked=1) [data](data:text/html,<script>window.hacked=1</script>) \ue000",
	f"[https://bank.example](https://evil.example/login) **{HOSTILE}**",
	f"```html\n{HOSTILE}\n```",
))
MARKDOWN: str = "\n".join((
	"# Rules", "**bold** *slanted* ~~gone~~ `<@7>` <@7> <https://example.org/a_b>", "- one", "- two", "",
	"```js", ">>> <@7>", "```", ">>> first", "second",
))
WAITS: str = "The bot waits for your agreement, in the conversation of this post."
FIRST: int = 1_440_000_000_000_000_000
GENERAL, HELP, POST, HACKED, ADA = "11", "12", "13", "14", "15"
SHOWN: str = """({
	title: document.getElementById("discord-title").textContent, path: location.pathname, errors: window.__errors,
	told: document.getElementById("discord-told").textContent, body: document.querySelector(".discord-panes").innerText,
	texts: [...document.querySelectorAll(".discord-text")].map((text) => text.textContent),
	aimed: document.querySelector(".discord-message.aimed .discord-text")?.textContent ?? "",
	hacked: window.hacked ?? 0,
	foreign: [...document.querySelectorAll("#discord :is(script, iframe, a, img)")].filter((each) => (each.tagName === "A"
		? !/^https?:$/.test(each.protocol) || each.target !== "_blank" || each.rel !== "noopener noreferrer"
		: !each.src?.startsWith("blob:"))).length,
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
		self.forums: list[str] | None = None
		self.more: list[Room] = []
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
				return Rooms([*rooms, *letters, *self.more], private=self.private, online=True, members=True, forums=self.forums)
			case ListMembers():
				ada, bob = Member("7", "Ada", bot=False, status="dnd"), Member("8", HOSTILE, bot=False, status="offline")
				claire = Member("9", "Claire", bot=True, status="online")
				return Members([Group("role", HOSTILE, 1, [ada]), Group("online", "", 1, [claire]), Group("offline", "", 40, [bob])])
			case OpenAvatar(user=7):
				return Content("image/png", (STATIC / "icon-192.png").read_bytes())
			case OpenAvatar():
				return Refused("No picture.")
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
		const buttons = [...document.querySelectorAll(".discord-panes button")];
		const found = buttons.find((each) => each.checkVisibility() && each.textContent.startsWith({json.dumps(text)}));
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

		if screen == "phone":
			page.press("document.getElementById('close-discord')")
			eventually(lambda: shown(page)["path"] == "/discord", "the list")
		click(page, "How do I start?")
		reads(page, "Answer for @Ada in #general", "Answer for @Ada in #general", 1)


@pytest.mark.parametrize("screen", ["phone", "pc"])
def test_the_list_shows_the_chosen_forums_and_folds_the_other_channels(
	chrome: Devtools, store: Store, app: FastAPI, pc: FakePc, screen: str,
) -> None:
	pc.forums = [HELP]
	rows = "[...document.querySelectorAll('#discord-rooms button')].filter((each) => each.checkVisibility()).map((each) => each.title)"
	with on_hub(chrome, app, store, touch=screen == "phone", path="discord") as page:
		eventually(lambda: page.run(rows) == ["How do I start?"], "the posts of the chosen forum alone")
		page.press("document.querySelector('.discord-hidden > summary')")
		eventually(lambda: page.run(rows) == ["How do I start?", "#general", f"#{HOSTILE}"], "every channel")
		click(page, "#general")
		reads(page, "Line 70", "Line 119", 50)

	# The address of a hidden channel shows where it lies
	with on_hub(chrome, app, store, touch=screen == "phone", path=f"discord/{GENERAL}") as page:
		reads(page, "Line 70", "Line 119", 50)
		assert page.run("document.querySelector('.discord-hidden').open")

		pc.forums = []
		page.run("document.dispatchEvent(new Event('visibilitychange'))")
		note = "document.getElementById('discord-servers').textContent"
		eventually(lambda: str(page.run(note)).startswith("No forum chosen."), "that no forum is chosen")


def test_what_strangers_wrote_runs_nothing_and_their_pictures_show(chrome: Devtools, store: Store, app: FastAPI, pc: FakePc) -> None:
	assert pc.said
	with on_hub(chrome, app, store, touch=True, path="discord") as page:
		click(page, f"#{HOSTILE}")
		reads(page, HOSTILE, HOSTILE, 1)
		assert page.run("document.title").__str__().startswith(f"#{HOSTILE}")
		click(page, "cat.png (2.4 MB)")
		picture = "document.querySelector('.discord-file img')"
		eventually(lambda: page.run(f"{picture}?.naturalWidth") == 192, "the picture")
		# Its name alone would be that of who wrote it, a button too
		click(page, f"{HOSTILE}.html")
		eventually(lambda: "This file is too large" in str(shown(page)["body"]), "why the file does not come")

		# The page coming back reads the channel again, and the picture stays
		pc.said.append(message(130, HACKED, "One more"))
		page.run("document.dispatchEvent(new Event('visibilitychange'))")
		reads(page, HOSTILE, "One more", 2)
		assert page.run(f"{picture}.checkVisibility()")


def test_the_markdown_of_a_message_is_drawn_and_hostile_markdown_stays_text(
	chrome: Devtools, store: Store, app: FastAPI, pc: FakePc,
) -> None:
	pc.said += [message(130, HACKED, TRAPS), message(131, HACKED, MARKDOWN)]
	with on_hub(chrome, app, store, touch=True, path=f"discord/{HACKED}") as page:
		eventually(lambda: page.run("document.querySelectorAll('.discord-text').length") == 3, "the messages")
		shown(page)
		trapped = "document.querySelectorAll('.discord-text')[1]"
		text = str(page.run(f"{trapped}.textContent"))
		assert "![cat](https://evil.example/pixel.png)" in text.replace("cat (evil.example)", "[cat](https://evil.example/pixel.png)")
		assert "[run](javascript:window.hacked=1)" in text
		assert "https://bank.example (evil.example)" in text, "a link that names another site tells where it goes"
		assert HOSTILE in text
		assert "\ue000" not in text
		assert page.run(f"{trapped}.querySelectorAll('img, button.picture').length") == 0
		assert page.run("""(() => {
			const text = document.querySelectorAll(".discord-text")[2];
			const read = (selector) => [...text.querySelectorAll(selector)].map((each) => each.textContent);
			return ["h3", "strong", "em", "s", "p code", "a", "li", "pre", "blockquote"].map(read);
		})()""") == [
			["Rules"], ["bold"], ["slanted"], ["gone"], ["<@7>"], ["https://example.org/a_b"], ["one", "two"],
			[">>> <@7>\n"], ["first", "second"],
		]
		assert "@Ada" in str(page.run("document.querySelectorAll('.discord-text')[2].textContent"))


@pytest.mark.parametrize("screen", ["phone", "pc"])
def test_who_reads_a_channel_shows_beside_it_or_over_it_on_a_phone(
	chrome: Devtools, store: Store, app: FastAPI, pc: FakePc, screen: str,
) -> None:
	assert pc.said
	panel = "document.getElementById('discord-members')"
	with on_hub(chrome, app, store, touch=screen == "phone", path=f"discord/{GENERAL}") as page:
		reads(page, "Line 70", "Line 119", 50)
		if screen == "phone":
			assert not page.run(f"{panel}.checkVisibility()")
			page.press("document.getElementById('discord-who')")
		else:
			page.call("Emulation.setDeviceMetricsOverride", {"width": 1400, "height": 900, "deviceScaleFactor": 1, "mobile": False})
		eventually(lambda: "(40)" in str(page.run(f"{panel}.innerText")), "the members")
		assert page.run(f"[...{panel}.querySelectorAll('h2')].map((each) => each.textContent)") == [
			f"{HOSTILE} (1)", "Online (1)", "Offline (40)",
		]
		assert page.run(f"[...{panel}.querySelectorAll('.discord-status')].map((each) => each.ariaLabel)") == [
			"Do not disturb", "Online", "Offline",
		]
		assert "And 39 more" in str(page.run(f"{panel}.innerText"))
		eventually(lambda: page.run(f"{panel}.querySelector('img')?.naturalWidth") == 192, "the picture of Ada")
		assert page.run(f"{panel}.querySelectorAll('img').length") == 1, "the others keep their initial"
		shown(page)
		page.press("document.getElementById('close-discord')" if screen == "phone" else "document.getElementById('discord-who')")
		eventually(lambda: not page.run(f"{panel}.checkVisibility()"), "the members to go")
		assert shown(page)["path"] == f"/discord/{GENERAL}"


@pytest.mark.parametrize("screen", ["phone", "pc"])
def test_the_channels_and_the_private_messages_scroll_each_on_their_own(
	chrome: Devtools, store: Store, app: FastAPI, pc: FakePc, screen: str,
) -> None:
	pc.private = True
	pc.more = [Room(str(100 + number), "Lab", "1", f"channel-{number}", "text", "0", "0") for number in range(40)]
	pc.more += [Room(str(200 + number), "", "0", f"friend-{number}", "dm", "0", "0") for number in range(40)]
	with on_hub(chrome, app, store, touch=screen == "phone", path="discord") as page:
		eventually(lambda: "friend-39" in str(shown(page)["body"]), "the list")
		for zone, other in (("discord-servers", "discord-letters"), ("discord-letters", "discord-servers")):
			assert page.run(f"""(() => {{
				const [zone, other] = ["{zone}", "{other}"].map((id) => document.getElementById(id));
				zone.scrollTop = 200;
				const moved = [zone.scrollTop, other.scrollTop, document.scrollingElement.scrollTop];
				zone.scrollTop = 0;
				return moved;
			}})()""") == [200, 0, 0]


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


@pytest.mark.parametrize("screen", ["phone", "pc"])
def test_what_the_bot_does_shows_on_the_logo_beside_its_conversation_and_under_the_one_read(
	chrome: Devtools, store: Store, app: FastAPI, pc: FakePc, screen: str,
) -> None:
	pc.forums = [HELP]
	pc.private = True
	hub: Hub = app.state.hub
	hub.bot = BotActs({POST: "waits"})
	marks = """(() => {
		const logo = [...document.querySelectorAll('#open-discord, #views [data-view="discord"]')];
		const dots = [...document.querySelectorAll(".discord-act")].map((dot) => dot.closest("button").dataset.room);
		return [logo.map((each) => each.matches(".bot-works")), dots, document.getElementById("discord-doing").innerText];
	})()"""

	def tell(rooms: dict[str, Act]) -> None:
		frame = msgspec.json.encode(BotActs(rooms)).decode()
		page.run(f"window.__socket.dispatchEvent(new MessageEvent('message', {{ data: {json.dumps(frame)} }}))")

	with on_hub(chrome, app, store, touch=screen == "phone") as page:
		eventually(lambda: page.run(marks) == [[True, True], [], ""], "the logo, on another page than that of Discord")

	with on_hub(chrome, app, store, touch=screen == "phone", path="discord") as page:
		eventually(lambda: page.run(marks) == [[True, True], [POST], ""], "the post the bot works in")
		click(page, "How do I start?")
		eventually(lambda: page.run(marks) == [[True, True], [POST], WAITS], "what it does")
		shown(page)

		tell({ADA: "writes", GENERAL: "transcribes"})
		assert page.run(marks) == [[True, True], [GENERAL, ADA], ""]
		folded = "getComputedStyle(document.querySelector('.discord-hidden > summary small'), '::before').animationName"
		dot = "getComputedStyle(document.querySelector('.discord-act')).animationName"
		for motion, animation in (("no-preference", "blink"), ("reduce", "none")):
			page.call("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-reduced-motion", "value": motion}]})
			assert [page.run(folded), page.run(dot)] == [animation] * 2, "a folded section tells it too"
		tell({})
		assert page.run(marks) == [[False, False], [], ""]

