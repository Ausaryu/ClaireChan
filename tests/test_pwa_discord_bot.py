""" The Discord page in a headless Chrome while the bot runs beside the hub, on a fake Discord: its gear, and what the user writes. """
# Imports
from collections.abc import Iterator
from pathlib import Path

import discord
import pytest
from fake_discord import ADA, BOB, BOT, GENERAL, FakeDiscord
from pwa_pages import Devtools
from test_hub_discord_bot import LETTERS, server
from test_pwa_dictation import on_hub
from test_pwa_discord import click, shown
from test_pwa_gestures import Gestures
from waiting import eventually

from clairechan.hub.discord.service import DiscordService
from clairechan.hub.server import create_app
from clairechan.hub.store import Store

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser
__all__: list[str] = ["server"]
CHOICES: str = "document.getElementById('discord-choices')"


# Functions
@pytest.fixture
def robot(server: FakeDiscord) -> int:
	""" Bob as another bot, asked for before `bot`, which learns who is one as it connects. """
	server.bots.add(BOB)
	return BOB


@pytest.fixture(params=["phone", "pc"])
def bot(
	request: pytest.FixtureRequest, chrome: Devtools, server: FakeDiscord, store: Store, tmp_path: Path,
) -> Iterator[tuple[Gestures, DiscordService]]:
	""" The page of a hub whose bot is connected. """
	app = create_app(store, ["127.0.0.0/8"], machines=tmp_path / "machines.toml")
	service: DiscordService = app.state.hub.discord
	service.kept.now.server, service.kept.now.since = True, 1
	assert server.url
	with on_hub(chrome, app, store, touch=request.param == "phone", path="discord") as page:
		eventually(lambda: service.bot and service.bot.online and GENERAL in service.bot.reader.live, "the bot")
		yield page, service


def in_gear(page: Gestures, words: str) -> None:
	eventually(lambda: words in str(page.run(f"{CHOICES}.innerText")), words)


def press(page: Gestures, words: str) -> None:
	""" Presses a button of the settings or of the bar over a conversation, by its words. """
	buttons = "[...document.querySelectorAll('#discord-choices button, #discord-plug button')]"
	button = f"{buttons}.find((each) => each.textContent === '{words}')"
	eventually(lambda: page.run(f"Boolean({button})"), words)
	page.run(f"{button}.click()")


def test_the_user_writes_as_the_bot_and_plugs_a_channel(server: FakeDiscord, bot: tuple[Gestures, DiscordService]) -> None:
	page, service = bot
	click(page, "#general")
	eventually(lambda: page.run("document.getElementById('discord-write').checkVisibility()"), "where to write")
	page.press("document.getElementById('discord-text')")
	page.type("Hello from the page")
	page.run("document.getElementById('discord-write').requestSubmit()")
	eventually(lambda: "Hello from the page" in str(shown(page)["texts"]), "the message")
	assert [(sent.channel, sent.body["content"]) for sent in server.sent] == [(GENERAL, "Hello from the page")]
	eventually(lambda: page.run("document.getElementById('discord-text').value") == "", "the field to empty once Discord has it")

	# What someone writes shows by itself
	server.say(ADA, f"<@{BOT}> me too")
	eventually(lambda: "me too" in str(shown(page)["texts"]), "the answer")
	press(page, "Plug Claire in")
	eventually(lambda: str(GENERAL) in service.kept.now.plugs, "the plugged channel")
	press(page, "Unplug")
	eventually(lambda: not service.kept.now.plugs, "the channel to be unplugged")
	assert (shown(page)["wide"], shown(page)["errors"]) == ([], [])


def test_a_conversation_given_a_channel_shows_it_beside(server: FakeDiscord, bot: tuple[Gestures, DiscordService]) -> None:
	page, service = bot
	phone = page.run("innerWidth < 600")
	server.say(ADA, "Before Claire")
	click(page, "#general")
	press(page, "Give to Claire")
	eventually(lambda: page.run("Boolean(document.querySelector('.discord-pick-new'))"), "the choice")
	page.run("document.querySelector('.discord-pick-new').click()")
	eventually(lambda: str(GENERAL) in service.kept.now.links, "the conversation")
	panel, toggle = "document.getElementById('discord-beside')", "document.getElementById('beside-discord')"
	eventually(lambda: page.run(f"!{toggle}.hidden"), "its button")
	if phone:
		assert page.run(f"{panel}.hidden"), "it would cover the conversation"
		page.run(f"{toggle}.click()")
	elif page.run("innerWidth <= 1100"):
		page.run(f"{panel}.hidden && {toggle}.click()")
	eventually(lambda: "Before Claire" in str(page.run(f"{panel}.innerText")), "what was said")
	server.say(ADA, "While she works")
	eventually(lambda: "While she works" in str(page.run(f"{panel}.innerText")), "what is said since")

	eventually(lambda: page.run(f"{panel}.querySelector('textarea').offsetHeight < 60"), "a field of one line once the panel is open")
	page.run(f"{panel}.querySelector('textarea').focus()")
	page.type("From beside")
	page.run(f"{panel}.querySelector('form').requestSubmit()")
	eventually(lambda: "From beside" in str(page.run(f"{panel}.querySelector('.discord-beside-body').innerText")), "the answer")
	assert [sent.body["content"] for sent in server.sent] == ["From beside"]
	page.run(f"{toggle}.click()")
	assert page.run(f"{panel}.hidden")
	assert page.run("window.__errors") == []


def test_a_channel_is_linked_to_a_conversation_the_user_has(store: Store, bot: tuple[Gestures, DiscordService]) -> None:
	page, service = bot
	store.create("Something else")
	mine = store.create("Garden plans")
	page.run("location.reload()")
	eventually(lambda: page.run("window.__socket?.readyState === 1 && document.readyState === 'complete'"), "the hub again")
	click(page, "#general")
	press(page, "Give to Claire")
	rows = "[...document.querySelectorAll('.discord-pick-list button')]"
	eventually(lambda: page.run(f"{rows}.length") == 2, "both conversations")
	page.run("document.querySelector('.discord-pick input').focus()")
	page.type("garden")
	eventually(lambda: page.run(f"{rows}.map((each) => each.querySelector('span').textContent)") == ["Garden plans"], "her pick")
	page.run(f"{rows}[0].click()")
	eventually(lambda: service.kept.now.links == {str(GENERAL): mine.id}, "the link")
	assert str(GENERAL) in service.kept.now.plugs
	eventually(lambda: page.run("location.pathname") == f"/c/{mine.id}", "the conversation")


def test_the_gear_turns_the_questions_off_once_the_user_confirms(bot: tuple[Gestures, DiscordService]) -> None:
	page, service = bot
	page.press("document.getElementById('discord-gear')")
	in_gear(page, "Anything else asks you first.")
	box, asked = "document.getElementById('discord-guarded')", "document.querySelector('dialog.question-dialog[open]')"
	for answer in ("button:not([value=accept])", "[value=accept]"):
		eventually(lambda: page.run(f"{box}.checked"), "the questions on")
		page.run(f"{box}.click()")
		eventually(lambda: page.run(f"Boolean({asked})"), "the question")
		page.run(f"{asked}.querySelector('{answer}').click()")
		eventually(lambda: page.run(f"!{asked}"), "the question to close")
		assert service.kept.now.guarded or "not" not in answer
	eventually(lambda: not service.kept.now.guarded, "the questions off")
	in_gear(page, "which is off: Claire still asks you for everyone.")
	page.run(f"{box}.click()")
	eventually(lambda: service.kept.now.guarded, "the questions again")
	assert page.run("window.__errors") == []


def test_the_gear_turns_the_allowlist_on_and_answers_a_request(server: FakeDiscord, bot: tuple[Gestures, DiscordService]) -> None:
	page, service = bot
	page.press("document.getElementById('discord-gear')")
	in_gear(page, "The bot is online.")
	folds = f"[...{CHOICES}.querySelectorAll('details')]"
	assert page.run(f"{folds}.map((each) => [each.querySelector('h3').textContent, each.open])") == [
		["Address book", False], ["Allowlist", False], ["Blocklist", False],
	]
	page.run(f"{folds}.forEach((each) => each.querySelector('summary').click())")
	assert not service.kept.now.allowlist
	page.run("document.getElementById('discord-allowlist').click()")
	eventually(lambda: service.kept.now.allowlist, "the allowlist")

	server.do(server.open_both)
	server.say(ADA, "Let me in", LETTERS)
	in_gear(page, "Let me in")
	assert page.run(f"[...{CHOICES}.querySelectorAll('*')].every((each) => each.getBoundingClientRect().right <= innerWidth)")
	press(page, "Allow")
	eventually(lambda: service.kept.now.may_talk(ADA), "Ada on the allowlist")
	in_gear(page, "Address book (1)")
	press(page, "Remove from the allowlist")
	eventually(lambda: not service.kept.now.may_talk(ADA), "Ada off the allowlist")
	eventually(lambda: "Address book (" not in str(page.run(f"{CHOICES}.innerText")), "the address book without her")
	service.kept.now.people[str(ADA)].note = "Likes engines"
	press(page, "Ignore")
	in_gear(page, "Address book (1)")
	assert not service.kept.now.may_talk(ADA), "a note gives no right"
	press(page, "Add to the allowlist")
	eventually(lambda: service.kept.now.may_talk(ADA), "Ada on the allowlist again")
	press(page, "Remove")
	eventually(lambda: not service.kept.now.may_talk(ADA), "Ada off the allowlist again")
	service.kept.now.people[str(ADA)].note = ""

	page.run(f"{CHOICES}.querySelector('button[aria-label=\"Block someone (Blocklist)\"]').click()")
	assert page.run("document.activeElement.id") == "discord-find"
	press(page, "Block")
	eventually(lambda: page.run("Boolean(document.querySelector('dialog.question-dialog[open]'))"), "the question")
	page.run("document.querySelector('dialog.question-dialog[open] [value=accept]').click()")
	eventually(lambda: service.kept.now.blocks(ADA), "Ada on the blocklist")
	in_gear(page, "Blocklist (1)")
	assert page.run(f"{folds}.every((each) => each.open)"), "what the user unfolded stays so as the lists change"
	assert "Address book (" not in str(page.run(f"{CHOICES}.innerText")), "nobody is there without a nickname nor a note"
	lens = f"{CHOICES}.querySelector('button[aria-label=\"Search here (Blocklist)\"]')"
	page.run(f"{lens}.click()")
	assert page.run("document.activeElement.id") == "discord-sift"
	page.type("nobody")
	in_gear(page, "Nobody has this name.")
	page.run(f"{lens}.click()")
	eventually(lambda: "Nobody has this name." not in str(page.run(f"{CHOICES}.innerText")), "the whole list")
	page.run(f"{lens}.click()")
	page.type("ada")
	press(page, "Unblock")
	eventually(lambda: not service.kept.now.blocks(ADA), "Ada off the blocklist")



def test_a_bot_is_added_to_the_allowlist_from_its_name(robot: int, bot: tuple[Gestures, DiscordService]) -> None:
	page, service = bot
	service.kept.now.allowlist = True
	page.press("document.getElementById('discord-gear')")
	in_gear(page, "The bot is online.")
	page.run(f"{CHOICES}.querySelector('button[aria-label=\"Allow someone (Allowlist)\"]').click()")
	page.type("bob")
	eventually(lambda: page.run(f"{CHOICES}.querySelector('.discord-picker .discord-bot')?.textContent") == "bot", "the bot found")
	press(page, "Allow")
	eventually(lambda: service.kept.now.may_talk(robot), "the bot on the allowlist")
	in_gear(page, "Address book (1)")
	words = page.run(f"[...{CHOICES}.querySelectorAll('button')].map((each) => each.textContent)")
	assert "Write" not in str(words), "no bot writes to another in private"


def test_a_press_on_a_name_offers_what_to_do_with_them(server: FakeDiscord, bot: tuple[Gestures, DiscordService]) -> None:
	page, service = bot
	service.kept.now.allowlist = True
	server.say(ADA, "Hello all", GENERAL)
	page.run(f"import('/static/js/discord/page.js').then((each) => each.showDiscord('{GENERAL}'))")
	sheet = "document.querySelector('dialog.discord-menu[open]')"

	def chosen(words: str, offers: list[str]) -> None:
		name = "document.querySelector('#discord-body .discord-author')"
		eventually(lambda: page.run(f"Boolean({name}) && !{sheet}"), "her name")
		page.press(name)
		eventually(lambda: page.run(f"Boolean({sheet})"), "the menu")
		assert page.run(f"[...{sheet}.querySelectorAll('.menu-item')].map((each) => each.textContent)") == offers
		box = f"{sheet}.getBoundingClientRect()"
		assert page.run(f"{box}.right <= innerWidth && {box}.bottom <= innerHeight")
		page.run(f"[...{sheet}.querySelectorAll('.menu-item')].find((each) => each.textContent === '{words}').click()")

	described, keep, drop = ["Nickname", "Note", "Write"], "Add to the address book", "Remove from the address book"
	allow, refuse = "Add to the allowlist", "Remove from the allowlist"
	chosen(keep, [keep, *described, allow, "Block"])
	eventually(lambda: str(ADA) in service.kept.now.people and service.kept.now.people[str(ADA)].kept, "Ada in the address book")
	assert not service.kept.now.may_talk(ADA), "the address book gives no right"
	chosen(allow, [*described, allow, drop, "Block"])
	eventually(lambda: service.kept.now.may_talk(ADA), "Ada on the allowlist")
	chosen(refuse, [*described, refuse, "Block"])
	eventually(lambda: not service.kept.now.may_talk(ADA), "Ada off the allowlist")
	chosen(drop, [*described, allow, drop, "Block"])
	eventually(lambda: not service.kept.now.people[str(ADA)].kept, "Ada off the address book")
	chosen("Block", [keep, *described, allow, "Block"])
	eventually(lambda: page.run("Boolean(document.querySelector('dialog.question-dialog[open]'))"), "the question")
	page.run("document.querySelector('dialog.question-dialog[open] [value=accept]').click()")
	eventually(lambda: service.kept.now.blocks(ADA), "Ada on the blocklist")


def test_a_picture_asked_for_while_the_bot_was_away_shows_once_it_is_back(
	server: FakeDiscord, bot: tuple[Gestures, DiscordService], monkeypatch: pytest.MonkeyPatch,
) -> None:
	page, service = bot
	monkeypatch.setattr(discord.Asset, "BASE", server.url)
	assert service.bot
	service.bot.online = False
	server.say(ADA, "Hello all", GENERAL)
	page.run(f"import('/static/js/discord/page.js').then((each) => each.showDiscord('{GENERAL}'))")
	asked = "performance.getEntriesByType('resource').filter((each) => each.name.includes('/api/discord/avatar')).length"
	eventually(lambda: page.run(f"{asked} > 0"), "her picture asked for")
	assert not page.run("document.querySelector('#discord-body .discord-face img')")
	service.bot.online = True
	eventually(lambda: page.run("Boolean(document.querySelector('#discord-body .discord-face img'))"), "her picture")

