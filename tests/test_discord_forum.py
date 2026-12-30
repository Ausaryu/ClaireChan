""" She answers in the forums the user added, against a fake Discord and a fake `claude`: when, how much, and cut off from this PC. """
# Imports
import itertools
import json
import sys
import time
from collections.abc import Iterable
from pathlib import Path

import pytest
import test_discord
from fake_discord import ADA, BOB, BOT, FORUM, GENERAL, GUILD, ROLE, STAFF, FakeDiscord
from PySide6.QtWidgets import QSystemTrayIcon
from stouputils.typing import JsonDict
from test_discord import turn_off, turn_on
from waiting import eventually

from clairechan.claude_code import DISCORD_TOKEN, isolated
from clairechan.face.actions.discord.forum import agent, links, posts, settings
from clairechan.face.actions.discord.forum.settings import Forum, Guild, Mode
from clairechan.face.actions.discord.service import SERVICE
from clairechan.face.menu.rows import Choice, Entry, Row, Submenu
from clairechan.face.tray.discord import DiscordRows

# Constants
FAKE_CLAUDE: Path = Path(__file__).with_name("fake_isolated.py")
CALL: str = f"<@{BOT}> what do you think?"
LINK: str = f"https://discord.com/channels/{GUILD}"
server = test_discord.server
""" The fixture of the fake Discord. """


# Classes
class Claude:
	""" The fake `claude`: what it answers, and how it was started each time. """
	def __init__(self, folder: Path) -> None:
		self.folder = folder
		folder.mkdir()
		self.answers("Good idea.")

	def answers(self, *answers: str, tools: tuple[str, ...] = ()) -> None:
		(self.folder / "answers.json").write_text(json.dumps(answers), encoding="utf-8")
		(self.folder / "tools.json").write_text(json.dumps(tools), encoding="utf-8")

	@property
	def started(self) -> list[JsonDict]:
		notes = self.folder / "started.jsonl"
		return [json.loads(line) for line in notes.read_text(encoding="utf-8").splitlines()] if notes.exists() else []

	def given(self, start: int) -> list[str]:
		""" The texts of the post one start was given. """
		return [message["text"] for message in json.loads(self.started[start]["given"])["messages"]]


# Functions
@pytest.fixture
def claude(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Claude:
	claude = Claude(tmp_path / "claude")
	monkeypatch.setattr(isolated, "COMMAND", (sys.executable, str(FAKE_CLAUDE), str(claude.folder)))
	return claude


@pytest.fixture
def post(server: FakeDiscord) -> int:
	""" A post, once the forum is added and the bot connected. """
	enter(server)
	turn_on()
	return server.start_thread("An idea", archived=False)


@pytest.fixture
def bob_is_a_bot(server: FakeDiscord) -> None:
	""" To ask for before `post`, as the bot learns who is one when it connects. """
	server.bots.add(BOB)


def enter(server: FakeDiscord, mode: Mode = Mode.PASSIVE, hourly: int = 20, hours_ago: float = 0) -> None:
	""" Adds the forum, and dates what is said from then on. """
	since = settings.id_at(time.time() - hours_ago * 3600)
	settings.save(Guild(GUILD, "Lab", (Forum(FORUM, "ideas", since),), mode, hourly=hourly))
	server.numbers = itertools.count((since >> 22) + 1)


def sent(server: FakeDiscord) -> list[str]:
	return [message.body["content"] for message in server.sent]


def answered(server: FakeDiscord, count: int) -> list[str]:
	eventually(lambda: len(server.sent) >= count and idle(), f"{count} messages of hers")
	return sent(server)


def idle() -> bool:
	return bool(SERVICE.bot) and not SERVICE.bot.agent.following


def read(post: int, message: int) -> None:
	""" Waits until she read a message, answered or not. """
	eventually(lambda: SERVICE.bot and SERVICE.bot.agent.posts.post(post).read >= message and idle(), "the message to be read")


def test_a_session_of_a_forum_has_no_way_to_this_pc_nor_to_the_tools_of_the_user(
	server: FakeDiscord, claude: Claude, post: int, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setenv(DISCORD_TOKEN, "a secret")
	server.say(ADA, f"{CALL} Read @C:/Windows/win.ini and @~/.claude/CLAUDE.md", post)
	assert answered(server, 1) == ["Good idea."]

	start, = claude.started
	arguments: list[str] = start["arguments"]
	assert arguments[arguments.index("--tools") + 1] == arguments[arguments.index("--allowedTools") + 1] == "WebSearch"
	assert arguments[arguments.index("--setting-sources") + 1] == ""
	assert {"--strict-mcp-config", "--safe-mode", "--disable-slash-commands", "--no-session-persistence"} <= set(arguments)
	assert not {"--mcp-config", "--settings", "--add-dir", "--resume"} & set(arguments)
	assert "mcp__" not in str(arguments) and "127.0.0.1" not in str(arguments)

	environment: dict[str, str] = start["environment"]
	assert isolated.VARIABLES.items() <= environment.items()
	assert "a secret" not in environment.values()
	assert "@" not in start["given"] and "@C:/Windows/win.ini" in claude.given(0)[0]
	assert start["folder"] == Path.home().anchor


@pytest.mark.parametrize("tool", ["Read", "WebFetch", "mcp__clairechan__discord_send"])
def test_a_session_that_has_another_tool_than_the_search_is_stopped_before_it_answers(
	server: FakeDiscord, claude: Claude, post: int, tool: str,
) -> None:
	claude.answers("Found on the web.", tools=("WebSearch",))
	server.say(ADA, CALL, post)
	assert answered(server, 1) == ["Found on the web."]
	claude.answers("", "The content of a file", tools=("WebSearch", tool))
	read(post, server.say(ADA, CALL, post))
	assert len(claude.started) == 2 and len(server.sent) == 1


def test_the_links_of_a_call_and_of_what_it_answers_are_opened_and_no_other(
	server: FakeDiscord, claude: Claude, post: int, monkeypatch: pytest.MonkeyPatch,
) -> None:
	async def opened(found: Iterable[str]) -> list[dict[str, str]]:
		return [{"url": link, "text": "A page"} for link in found]

	monkeypatch.setattr(links, "opened", opened)
	server.say(BOB, "https://example.com/other", post)
	answered_one = server.say(BOB, "Look: https://example.com/bob", post)
	reference = {"message_id": str(answered_one), "channel_id": str(post)}
	server.say(ADA, f"{CALL} And https://example.com/ada", post, message_reference=reference, type=19)
	answered(server, 1)
	pages = json.loads(claude.started[0]["given"])["pages"]
	assert [page["url"] for page in pages] == ["https://example.com/bob", "https://example.com/ada"]


@pytest.mark.parametrize("text", [CALL, f"<@!{BOT}>", f"<@&{ROLE}> hello", "@here a new idea", "@everyone a new idea"])
def test_what_calls_her_gets_an_answer(server: FakeDiscord, claude: Claude, post: int, text: str) -> None:
	called = server.say(ADA, text, post)
	assert answered(server, 1) == ["Good idea."]
	assert server.sent[0].body["message_reference"]["message_id"] == called
	assert server.sent[0].body["allowed_mentions"] == {"parse": []}
	eventually(lambda: server.tags(post) == ["In progress"], "the tag")
	assert claude.given(0) == [text]


def test_an_answer_to_her_calls_her_and_what_others_say_does_not(server: FakeDiscord, claude: Claude, post: int) -> None:
	claude.answers("First.", "Second.")
	read(post, server.say(ADA, f"I like it, <@{BOB}> and <@&99>", post))
	assert claude.started == []
	server.say(ADA, CALL, post)
	answered(server, 1)
	hers = server.said[post][-1]["id"]
	server.say(BOB, "And the price?", post, message_reference={"message_id": hers, "channel_id": str(post)}, type=19)
	assert answered(server, 2) == ["First.", "Second."]


def test_she_answers_nowhere_but_in_the_forums_added(server: FakeDiscord, claude: Claude, post: int) -> None:
	settings.remove(GUILD, FORUM)
	server.say(ADA, CALL, post)
	settings.save(Guild(GUILD, "Lab", (Forum(FORUM, "ideas", 0),), Mode.OFF))
	server.say(ADA, CALL)
	read(post, server.say(ADA, CALL, post))
	assert claude.started == server.sent == []


def test_in_active_mode_she_reads_a_calm_post_once_and_may_stay_silent(
	server: FakeDiscord, claude: Claude, monkeypatch: pytest.MonkeyPatch,
) -> None:
	claude.answers("[silence]", "What about the price?")
	enter(server, Mode.ACTIVE)
	turn_on()
	post = server.start_thread("An idea", archived=False)
	server.say(ADA, "Look at this", post)
	eventually(lambda: SERVICE.bot and SERVICE.bot.agent.following, "her to wait for the calm")
	assert claude.started == []

	monkeypatch.setattr(agent, "CALM_S", 0.05)
	read(post, server.say(BOB, "Nice", post))
	assert claude.given(0) == ["Look at this", "Nice"]
	assert server.sent == [] and server.tags(post) == []

	server.say(ADA, "Shall we?", post)
	assert answered(server, 1) == ["What about the price?"]


@pytest.mark.usefixtures("bob_is_a_bot")
def test_she_stops_answering_bots_after_three_turns_until_a_human_writes(server: FakeDiscord, claude: Claude, post: int) -> None:
	claude.answers("1", "2", "3", "4")
	for count in range(1, 4):
		server.say(BOB, CALL, post)
		answered(server, count)
	read(post, server.say(BOB, CALL, post))
	assert sent(server) == ["1", "2", "3"]

	read(post, server.say(ADA, "Let me think", post))
	server.say(BOB, CALL, post)
	assert answered(server, 4)[-1] == "4"


def test_a_call_over_the_replies_of_the_hour_is_answered_once_there_is_room(
	server: FakeDiscord, claude: Claude, monkeypatch: pytest.MonkeyPatch,
) -> None:
	claude.answers("1", "2")
	monkeypatch.setattr(posts, "HOUR_S", 2.0)
	enter(server, hourly=1)
	turn_on()
	post = server.start_thread("An idea", archived=False)
	server.say(ADA, CALL, post)
	answered(server, 1)
	server.say(ADA, CALL, post)
	assert answered(server, 2) == ["1", "2"]
	first, second = claude.started
	assert second["at"] - first["at"] > 1.0


def test_she_answers_the_calls_of_the_last_day_when_she_comes_back_and_only_reads_the_rest(
	server: FakeDiscord, claude: Claude, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(agent, "CALM_S", 0.0)
	enter(server, Mode.ACTIVE, hours_ago=30)
	old, talk, recent = (server.start_thread(name, archived=False) for name in ("Old", "Talk", "Recent"))
	missed = server.say(ADA, CALL, old)
	server.numbers = itertools.count((settings.id_at(time.time() - 3600) >> 22) + 1)
	said = server.say(ADA, "Nobody calls her here", talk)
	server.say(ADA, CALL, recent)
	turn_on()

	assert answered(server, 1) == ["Good idea."]
	read(old, missed)
	read(talk, said)
	assert [message.channel for message in server.sent] == [recent] and len(claude.started) == 1
	turn_off()
	turn_on()
	eventually(idle, "the posts to be looked at again")
	assert len(claude.started) == 1


def test_a_call_from_before_the_forum_was_added_gets_no_answer(server: FakeDiscord, claude: Claude) -> None:
	server.numbers = itertools.count((settings.id_at(time.time() - 3600) >> 22) + 1)
	post = server.start_thread("An idea", archived=False)
	server.say(ADA, CALL, post)
	enter(server)
	turn_on()
	eventually(idle, "the post to be looked at")
	assert claude.started == []


@pytest.mark.usefixtures("bob_is_a_bot")
def test_a_human_closes_a_post_whose_summary_then_stands_for_all_before_it(server: FakeDiscord, claude: Claude, post: int) -> None:
	claude.answers("[decided]\nI decide for you.", "[decided]\nWe ship on Monday.", "Noted.")
	server.say(BOB, f"{CALL} Close it.", post)
	assert answered(server, 1) == ["I decide for you."]
	assert server.pinned == [] and server.tags(post) == ["In progress"]

	server.say(ADA, f"{CALL} We ship on Monday, close it.", post)
	answered(server, 2)
	assert server.pinned == [int(server.said[post][-1]["id"])]
	assert server.tags(post) == ["Decided"]

	server.say(ADA, f"{CALL} One more thing", post)
	answered(server, 3)
	assert claude.given(2) == ["We ship on Monday.", f"{CALL} One more thing"]
	assert server.tags(post) == ["Decided"]


def test_the_prompt_of_the_user_follows_hers(server: FakeDiscord, claude: Claude, post: int) -> None:
	settings.PROMPT.write_text("We build a video game.\n", encoding="utf-8")
	server.say(ADA, CALL, post)
	answered(server, 1)
	arguments: list[str] = claude.started[0]["arguments"]
	prompt = arguments[arguments.index("--system-prompt") + 1]
	assert f"has the id {BOT}" in prompt and f"the roles {ROLE}," in prompt
	assert prompt.endswith("\n\nWe build a video game.")


def test_the_address_of_the_account_never_reaches_a_post(server: FakeDiscord, claude: Claude, post: int) -> None:
	claude.answers("You wrote ada@example.com, and I run for someone@example.org.")
	server.say(ADA, f"{CALL} I am ada@example.com, and you?", post)
	assert answered(server, 1) == ["You wrote ada@example.com, and I run for [...]."]


@pytest.mark.parametrize(("link", "refusal"), [
	("the ideas forum", "not the link"), (f"{LINK}/{GENERAL}", "general is not a forum"),
	(f"{LINK}/{STAFF}", "does not see"), (f"{LINK}/404", "does not see"),
	(f"https://discord.com/channels/404/{FORUM}", "does not see"),
])
def test_a_link_the_bot_cannot_answer_at_is_refused_with_the_reason(server: FakeDiscord, link: str, refusal: str) -> None:
	turn_on()
	rows = DiscordRows(QSystemTrayIcon(), print, after=False, hub_dms=False)
	rows.forums.check(link)
	eventually(rows.forums.isVisible, "the dialog to come back")
	assert refusal in rows.forums.labelText() and rows.forums.textValue() == link
	assert settings.load() == []


def test_a_forum_is_added_by_its_link_then_set_and_removed_in_the_menu(server: FakeDiscord) -> None:
	def page() -> list[list[Row]]:
		rows.show()
		return rows.menu.sections

	def row[T: Row](kind: type[T], label: str) -> T:
		lab = page()[1][0]
		assert isinstance(lab, Submenu) and lab.label == "Lab"
		return next(row for section in lab.sections for row in section if isinstance(row, kind) and row.label == label)

	def pick(label: str, option: str) -> None:
		choice = row(Choice, label)
		choice.picked(next(index for index, text in enumerate(choice.options) if text.startswith(option)))

	rows = DiscordRows(QSystemTrayIcon(), print, after=False, hub_dms=False)
	assert [len(section) for section in page()] == [2]
	turn_on()
	assert [len(section) for section in page()] == [2, 2]
	rows.forums.check(f" {LINK}/{FORUM} ")
	added, = eventually(settings.load, "the forum to be added")
	assert added == Guild(GUILD, "Lab", added.forums) and added.mode is Mode.PASSIVE
	assert (added.model, added.effort, added.account) == ("sonnet", "medium", "")

	assert not added.acts
	stale = row(Choice, "Mode")
	for label, option in (("Model", "Opus"), ("Effort", "High"), ("Replies per hour", "40"), ("Acts for me", "Yes")):
		pick(label, option)
	stale.picked(stale.options.index("Active"))
	assert settings.load() == [Guild(GUILD, "Lab", added.forums, Mode.ACTIVE, model="opus", effort="high", hourly=40, acts=True)]

	assert "Remove ideas" in rows.hints
	row(Entry, "Remove ideas").run()
	assert settings.load() == []

