""" The user's Discord bot against a fake Discord: the history it keeps, what the tools read of it and what they may send. """
# Imports
import asyncio
import contextlib
import json
import sqlite3
import sys
import threading
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
import yarl
from discord.gateway import DiscordWebSocket
from discord.http import Route
from fake_discord import ADA, BOB, BOT, FORUM, GENERAL, GUILD, STAFF, TOKEN, FakeDiscord
from PySide6.QtWidgets import QApplication
from stouputils.typing import JsonDict
from waiting import WAIT_S, eventually

from clairechan.claude_code import DISCORD_TOKEN, environment, hooks
from clairechan.face.actions import discord as group, tools
from clairechan.face.actions.discord import downloading, reading, sending, sent_files, service
from clairechan.face.actions.discord.bot import Bot
from clairechan.face.actions.discord.history import DM, SENDS, Channel, History, Message, Recipient
from clairechan.face.actions.discord.service import SERVICE, State
from clairechan.face.actions.report import Picture

# Constants
MISSED: int = 250
""" More messages than two pages hold. """
TO_ADA: str = f"ada ({ADA})"
""" Ada as `discord_send_dm` takes her. """
STRANGER: int = BOB
""" An owner of the bot who is none of its recipients, for what the others are asked. """
IN_GENERAL: str = f"#general | Lab ({GUILD}/{GENERAL})"
""" The channel as `discord_send_channel` takes it. """


# Functions
@pytest.fixture
def server(app: QApplication, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[FakeDiscord]:
	""" A fake Discord, which the bot of the app reaches once a test turns it on. """
	fake = FakeDiscord()
	monkeypatch.setattr(Route, "BASE", fake.url)
	monkeypatch.setattr(DiscordWebSocket, "DEFAULT_GATEWAY", yarl.URL(f"{fake.url}/gateway/"))
	monkeypatch.setattr(service, "FILE", tmp_path / "discord" / "history.db")
	monkeypatch.setattr(reading, "ATTACHMENTS", tmp_path / "attachments")
	monkeypatch.setattr(downloading, "DOWNLOADS", tmp_path / "downloads")
	(tmp_path / "downloads").mkdir()
	monkeypatch.setattr(service, "token", lambda: TOKEN)
	monkeypatch.setattr(sending, "JUDGED", {})
	monkeypatch.setattr(sending, "APPROVED", set[tuple[str, int]]())

	async def hurry(bot: Bot) -> None:
		# The library waits 2 s for a server that would come after the last one
		vars(bot)["_connection"].guild_ready_timeout = 0.05

	monkeypatch.setattr(Bot, "setup_hook", hurry)
	yield fake
	turn_off()
	if SERVICE.loop:
		asyncio.run_coroutine_threadsafe(ended(), SERVICE.loop).result(WAIT_S)
		SERVICE.loop.call_soon_threadsafe(SERVICE.loop.stop)
		for thread in threading.enumerate():
			if thread.name == "discord":
				thread.join(WAIT_S)
		SERVICE.loop.close()
	if SERVICE.kept:
		SERVICE.kept.close()
	SERVICE.loop = SERVICE.kept = None
	fake.close()
	assert fake.unexpected == []


async def ended() -> None:
	""" Lets what the library cancelled as the bot stopped come to its end. """
	if tasks := asyncio.all_tasks() - {asyncio.current_task()}:
		await asyncio.wait(tasks)


def turn_on(state: State = State.CONNECTED, *, transcription: bool = False) -> None:
	SERVICE.apply(on=True, transcription=transcription)
	eventually(lambda: SERVICE.state is state, f"the bot to be {state}")


def turn_off() -> None:
	SERVICE.apply(on=False, transcription=False)
	eventually(lambda: not SERVICE.serving, "the bot to stop")
	eventually(lambda: SERVICE.state is State.OFF, "the bot to be off")


def tool(name: str, **arguments: str | None) -> str:
	""" What a tool answers. """
	return str(next(action for action in group.ACTIONS if action.name == name).run(arguments))


def read(name: str, **arguments: str) -> list[JsonDict]:
	""" The messages a tool gives. """
	found: JsonDict = json.loads(tool(name, **arguments))
	assert found["note"] == reading.UNTRUSTED
	return found["messages"]


def texts(channel: int, **more: str) -> list[str]:
	return [message.get("text", "") for message in read("discord_read_channel", channel=str(channel), **more)]


def ask(name: str, turn: str = "a turn", /, **arguments: object) -> str | None:
	""" What the user is asked before a call. """
	return sending.permission(f"mcp__clairechan__{name}", arguments, turn)


def ask_for_user(name: str, /, **arguments: object) -> str | None:
	""" What they are asked in a turn they asked for, where nothing of Discord was read. """
	return sending.permission(f"mcp__clairechan__{name}", arguments, "a turn", by_user=True)


def allow(user: int, name: str) -> None:
	assert ask("discord_allow_recipient", user=str(user), username=name)
	assert tool("discord_allow_recipient", user=str(user), username=name) == f"{name} was added."


def test_the_history_is_read_whole_then_follows_what_is_said_edited_and_deleted(server: FakeDiscord) -> None:
	for number in range(MISSED):
		server.say(ADA, f"old {number}")
	server.say(ADA, "hidden from the bot", STAFF)
	post = server.start_thread("A post", archived=True)
	server.say(BOB, "an idea", post)
	turn_on()

	assert texts(GENERAL, count="100") == [f"old {number}" for number in range(150, MISSED)]
	oldest = read("discord_read_channel", channel=str(GENERAL), count="100")[0]["id"]
	assert texts(GENERAL, count="100", before=oldest)[0] == "old 50"
	assert SERVICE.history().channel(GENERAL) and len(SERVICE.history().latest(GENERAL, 1000)) == MISSED
	assert texts(STAFF) == []
	assert json.loads(tool("discord_channels", parent=str(FORUM)))["channels"][0]["name"] == "A post"
	assert texts(post) == ["an idea"]

	kept, gone = server.say(BOB, "helo"), server.say(BOB, "oops")
	server.edit(GENERAL, kept, "hello")
	server.delete(GENERAL, gone)
	eventually(lambda: texts(GENERAL, count="2") == ["old 249", "hello"], "the edit and the deletion")


def test_what_happened_while_the_bot_was_away_is_caught_up_when_it_comes_back(server: FakeDiscord) -> None:
	edited, deleted = server.say(ADA, "first"), server.say(ADA, "second")
	lost = server.start_thread("Gone", archived=False)
	server.say(ADA, "in the thread", lost)
	turn_on()
	assert texts(GENERAL) == ["first", "second"] and texts(lost) == ["in the thread"]
	turn_off()

	server.edit(GENERAL, edited, "first, changed")
	server.delete(GENERAL, deleted)
	server.drop_channel(lost)
	for number in range(MISSED):
		server.say(BOB, f"new {number}")
	turn_on()

	said = [message.text for message in SERVICE.history().latest(GENERAL, 1000)]
	assert said == ["first, changed", *(f"new {number}" for number in range(MISSED))]
	assert tool("discord_read_channel", channel=str(lost)) == "No channel has this id: list them."


def test_a_connection_that_drops_catches_up_on_what_was_said_meanwhile(server: FakeDiscord) -> None:
	turn_on()
	server.hang_up()
	server.say(ADA, "while you were out")
	eventually(lambda: texts(GENERAL) == ["while you were out"], "the message missed")


def test_private_messages_are_kept_and_read_only_with_an_allowed_recipient(server: FakeDiscord) -> None:
	server.do(server.open_both)
	server.say(ADA, "from Ada, before", 100 + ADA)
	turn_on()
	server.say(BOB, "from Bob", 100 + BOB)
	assert "not an allowed recipient" in tool("discord_read_dms", user=str(ADA))

	allow(ADA, "ada")
	eventually(lambda: [row["text"] for row in read("discord_read_dms", user=str(ADA))] == ["from Ada, before"], "the messages of Ada")
	server.say(ADA, "from Ada, after", 100 + ADA)
	eventually(lambda: len(read("discord_read_dms", user=str(ADA))) == 2, "the next message of Ada")
	assert read("discord_search", query="from") == read("discord_search", author="ada")
	assert read("discord_search", query="Bob") == []

	assert "were dropped" in tool("discord_remove_recipient", user=str(ADA))
	assert read("discord_search", query="from") == []
	assert "not an allowed recipient" in tool("discord_wait_dm", user=str(ADA))


def test_a_recipient_is_added_only_by_their_exact_id_and_username_once_the_user_was_asked(server: FakeDiscord) -> None:
	turn_on()
	assert ask("discord_allow_recipient", username="ad") is None
	assert tool("discord_allow_recipient", username="ad").splitlines() == [
		"Nobody was added. Ask the user which of these it is, then call again with their id and username:", f"{ADA}: Ada (@ada)",
	]
	assert tool("discord_allow_recipient", user=str(ADA), username="ada") == "The user was not asked about this."

	reason = ask("discord_allow_recipient", user=str(ADA), username="bob")
	assert reason == f"Claire wants to be able to write to bob (id {ADA}) on Discord, and to read their private messages"
	assert "both this id and this username" in tool("discord_allow_recipient", user=str(ADA), username="bob")
	assert json.loads(tool("discord_recipients"))["recipients"] == []

	allow(ADA, "ada")
	assert json.loads(tool("discord_recipients"))["recipients"] == [
		{"id": str(ADA), "username": "ada", "without_asking": False},
	]


def test_a_private_message_asks_once_a_turn_and_each_time_with_a_file(server: FakeDiscord, tmp_path: Path) -> None:
	server.app_owner = STRANGER
	turn_on()
	allow(ADA, "ada")
	bare: dict[str, str | None] = {"user": str(ADA), "text": "Hello @everyone"}
	assert ask("discord_send_dm", **bare) is None
	assert tool("discord_send_dm", **bare) == f'Give `user` as "{TO_ADA}".'
	first: dict[str, str | None] = {"user": TO_ADA, "text": "Hello @everyone"}
	assert tool("discord_send_dm", **first) == "The user was not asked about this."
	reason = "Claire wants to write on Discord to ada until the end of this task, from this message on"
	assert ask("discord_send_dm", **first) == reason
	assert tool("discord_send_dm", **first).startswith("Sent as the message ")
	# One yes lets one call through, and the next of the turn is judged without a question
	assert tool("discord_send_dm", **first) == "The user was not asked about this."

	answered = server.say(ADA, "Yes?", 100 + ADA)
	reply: dict[str, str | None] = {"user": TO_ADA, "text": "Nothing", "reply_to": str(answered)}
	assert ask("discord_send_dm", **reply) is None
	assert tool("discord_send_dm", **reply).startswith("Sent as the message ")
	assert ask("discord_send_dm", "the next turn", **reply)
	assert ask("discord_send_dm", "", **reply)

	path = tmp_path / "notes.txt"
	path.write_bytes(b"some notes")
	attached = {"user": TO_ADA, "attachments": [str(path)]}
	assert ask("discord_send_dm", **attached) == f"{reason} with these files: {path}"
	assert tool("discord_send_dm", user=TO_ADA, attachments=json.dumps([str(path)])).startswith("Sent as the message ")

	hello, nothing, notes = server.sent
	assert (hello.channel, hello.body["content"], hello.body["allowed_mentions"]["parse"]) == (100 + ADA, "Hello @everyone", [])
	assert int(nothing.body["message_reference"]["message_id"]) == answered
	assert notes.files == {"notes.txt": b"some notes"}


def trust(user: str) -> None:
	assert ask_for_user("discord_trust_recipient", user=user)
	assert tool("discord_trust_recipient", user=user).startswith("What the user asks to send")


def test_a_trusted_recipient_is_written_to_without_a_question_only_when_the_user_asked(server: FakeDiscord, tmp_path: Path) -> None:
	server.app_owner = STRANGER
	turn_on()
	allow(ADA, "ada")
	path = tmp_path / "notes.txt"
	path.write_bytes(b"some notes")
	message = {"user": TO_ADA, "text": "Hello", "attachments": json.dumps([str(path)])}
	assert ask_for_user("discord_send_dm", **message)
	assert tool("discord_trust_recipient", user=TO_ADA) == "The user was not asked about this."
	trust(TO_ADA)

	assert ask_for_user("discord_send_dm", **message) is None
	assert tool("discord_send_dm", **message).startswith("Sent as the message ")
	assert tool("discord_send_dm", **message) == "The user was not asked about this."
	# Nobody said yes, so that the rest of the turn, once Discord was read, has none to go on
	assert ask("discord_send_dm", user=TO_ADA, text="Hello")
	assert ask_for_user("discord_send_channel", channel=IN_GENERAL, text="Hello")
	assert ask_for_user("discord_allow_recipient", user=str(ADA), username="ada")

	key = tmp_path / "server.pem"
	key.write_bytes(b"a key")
	secret = message | {"attachments": json.dumps([str(key)])}
	assert ask_for_user("discord_send_dm", **secret) is None
	assert not tool("discord_send_dm", **secret).startswith("Sent")
	assert len(server.sent) == 1


def test_the_owner_of_the_bot_is_written_to_without_a_question_whatever_opened_the_turn(server: FakeDiscord, tmp_path: Path) -> None:
	turn_on()
	allow(ADA, "ada")
	path = tmp_path / "notes.txt"
	path.write_bytes(b"some notes")
	message = {"user": TO_ADA, "text": "Hello", "attachments": json.dumps([str(path)])}

	assert ask("discord_send_dm", **message) is None
	assert tool("discord_send_dm", **message).startswith("Sent as the message ")
	# A channel still asks, and a file that may hold keys is never sent
	assert ask("discord_send_channel", channel=IN_GENERAL, text="Hello")
	key = tmp_path / "server.pem"
	key.write_bytes(b"a key")
	secret = message | {"attachments": json.dumps([str(key)])}
	assert ask("discord_send_dm", **secret) is None
	assert not tool("discord_send_dm", **secret).startswith("Sent")
	assert len(server.sent) == 1


def test_a_recipient_stays_trusted_under_a_new_name_until_the_user_takes_it_back(server: FakeDiscord) -> None:
	server.app_owner = STRANGER
	turn_on()
	allow(ADA, "ada")
	trust(TO_ADA)
	allow(ADA, "ada")
	assert [person["without_asking"] for person in json.loads(tool("discord_recipients"))["recipients"]] == [True]
	tool("discord_distrust_recipient", user=str(ADA))
	assert ask_for_user("discord_send_dm", user=TO_ADA, text="Hello")

	trust(TO_ADA)
	tool("discord_remove_recipient", user=str(ADA))
	allow(ADA, "ada")
	assert ask_for_user("discord_send_dm", user=TO_ADA, text="Hello")


def test_the_recipients_of_the_first_version_are_kept_and_none_is_trusted(tmp_path: Path) -> None:
	path = tmp_path / "history.db"
	History(path).close()
	with contextlib.closing(sqlite3.connect(path)) as db, db:
		db.execute("ALTER TABLE recipients DROP COLUMN trusted")
		db.execute("INSERT INTO recipients VALUES (?, 'ada')", (ADA,))
		db.execute("PRAGMA user_version = 1")
	for _ in range(2):
		history = History(path)
		assert history.recipients() == [Recipient(ADA, "ada")]
		history.close()


def test_a_message_in_a_channel_asks_the_user_each_time(server: FakeDiscord) -> None:
	turn_on()
	allow(ADA, "ada")
	message: dict[str, str | None] = {"channel": IN_GENERAL, "text": "Hello"}
	for _ in range(2):
		assert ask("discord_send_channel", **message) == "Claire wants to write on Discord in #general of Lab"
		assert tool("discord_send_channel", **message).startswith("Sent as the message ")
	assert [sent.channel for sent in server.sent] == [GENERAL, GENERAL]
	assert texts(GENERAL) == ["Hello", "Hello"]

	private: dict[str, str | None] = {"channel": str(100 + ADA), "text": "Hello"}
	assert ask("discord_send_channel", **private) is None
	assert tool("discord_send_channel", **private) == "No server channel has this id: list them."


def test_a_message_names_its_channel_and_server_for_the_user_to_read_when_asked(server: FakeDiscord) -> None:
	post = server.start_thread("An idea (1)", archived=False)
	turn_on()
	there = f"An idea (1) | Lab ({GUILD}/{post})"
	for named, expected in [
		(str(GENERAL), IN_GENERAL), (f"#general ({GENERAL})", IN_GENERAL), (f"#staff | Lab ({GUILD}/{GENERAL})", IN_GENERAL),
		(f"#general | Home ({GUILD}/{GENERAL})", IN_GENERAL), (f"#general | Lab (999/{GENERAL})", IN_GENERAL),
		(f"#general | Lab ({GUILD}/{post})", there),
	]:
		assert ask("discord_send_channel", channel=named, text="Hello") is None
		assert tool("discord_send_channel", channel=named, text="Hello") == f'Give `channel` as "{expected}".'
	assert server.sent == []
	# A post is given by its number alone too, the user still reading its name
	assert ask("discord_send_channel", channel=str(post), text="Hello") == "Claire wants to write on Discord in An idea (1) of Lab"

	assert IN_GENERAL in [channel["address"] for channel in json.loads(tool("discord_channels"))["channels"]]
	server.rename("Workshop")
	moved = IN_GENERAL.replace("Lab", "Workshop")
	eventually(lambda: tool("discord_send_channel", channel=IN_GENERAL) == f'Give `channel` as "{moved}".', "the new name")
	server.rename("Lab")
	eventually(lambda: ask("discord_send_channel", channel=there, text="Hello"), "the first name")
	assert ask("discord_send_channel", channel=there, text="Hello") == "Claire wants to write on Discord in An idea (1) of Lab"
	assert tool("discord_send_channel", channel=there, text="Hello").startswith("Sent as the message ")
	assert [message["text"] for message in read("discord_read_channel", channel=there)] == ["Hello"]


def test_an_approved_call_goes_through_with_the_arguments_its_hook_hands_back(server: FakeDiscord) -> None:
	turn_on()
	message: dict[str, str | None] = {"channel": IN_GENERAL, "text": "Hello"}
	reason = ask("discord_send_channel", **message)
	assert reason
	answer: JsonDict = json.loads(hooks.tool_decision("ask", reason, dict(message)))
	assert tool("discord_send_channel", **answer["hookSpecificOutput"]["updatedInput"]).startswith("Sent as the message ")


def test_no_more_than_ten_messages_leave_in_ten_minutes_even_after_a_restart(server: FakeDiscord) -> None:
	turn_on()
	message: dict[str, str | None] = {"channel": IN_GENERAL, "text": "Hello"}
	for _ in range(SENDS):
		ask("discord_send_channel", **message)
		tool("discord_send_channel", **message)
	assert len(server.sent) == SENDS

	history = SERVICE.history()
	turn_off()
	history.close()
	SERVICE.kept = None
	turn_on()
	ask("discord_send_channel", **message)
	assert tool("discord_send_channel", **message).startswith("10 messages were sent in 10 minutes")
	assert len(server.sent) == SENDS


def test_waiting_for_a_private_message_ends_with_it_and_says_from_where_to_wait_again(server: FakeDiscord) -> None:
	turn_on()
	allow(ADA, "ada")
	message: dict[str, str | None] = {"user": TO_ADA, "text": "Which one?"}
	ask("discord_send_dm", **message)
	sent = tool("discord_send_dm", **message).removeprefix("Sent as the message ").rstrip(".")

	# The bot's own message is no answer
	assert json.loads(tool("discord_wait_dm", user=str(ADA), after=sent, seconds="1")) == {
		"note": reading.UNTRUSTED, "messages": [], "next_after": sent,
	}
	answer = threading.Timer(0, server.say, (ADA, "The second", 100 + ADA))
	answer.start()
	found = json.loads(tool("discord_wait_dm", user=str(ADA), after=sent, seconds="20"))
	answer.join()
	assert [message["text"] for message in found["messages"]] == ["The second"]
	assert found["next_after"] == found["messages"][0]["id"]


def test_a_picture_is_shown_a_text_is_read_and_any_other_file_only_linked(server: FakeDiscord, tmp_path: Path) -> None:
	files = [
		server.attach("../../cat.png", "image/png", b"a picture"),
		server.attach("log.txt", "text/plain; charset=utf-8", b"a line"),
		server.attach("setup.exe", "application/x-msdownload", b"a program"),
	]
	message = server.say(ADA, "", attachments=files)
	turn_on()
	found, = read("discord_search", query="cat")
	assert [file["name"] for file in found["attachments"]] == ["../../cat.png", "log.txt", "setup.exe"]

	picture, text, program = (
		reading.attachment({"message": str(message), "attachment": file["id"]}) for file in files
	)
	assert isinstance(picture, Picture) and picture.path == tmp_path / "attachments" / f"{files[0]['id']}.png"
	assert picture.path.read_bytes() == b"a picture"
	assert json.loads(str(text))["text"] == "a line"
	assert json.loads(str(program))["link"] == files[2]["url"]
	assert [path.name for path in (tmp_path / "attachments").iterdir()] == [picture.path.name]


def test_any_file_is_saved_in_a_folder_of_its_own_marked_as_coming_from_the_internet(server: FakeDiscord, tmp_path: Path) -> None:
	data = b"an archive" * 100_000
	file = server.attach("../../setup.zip", "application/zip", data)
	message = server.say(ADA, "", attachments=[file])
	turn_on()

	asked = {"message": str(message), "attachment": file["id"]}
	first, second = (Path(json.loads(tool("discord_download", **asked))["path"]) for _ in range(2))
	assert first.parent != second.parent
	assert first.parent.parent == tmp_path / "downloads"
	assert [path.name for path in first.parent.iterdir()] == ["setup.zip"]
	assert first.read_bytes() == data
	if sys.platform == "win32":
		assert "ZoneId=3" in Path(f"{first}:Zone.Identifier").read_text(encoding="ascii")


@pytest.mark.parametrize(("told", "limit"), [(4, 100), (20, 100), (10, 5)])
def test_a_file_of_another_size_than_told_or_too_large_leaves_nothing(
	server: FakeDiscord, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, told: int, limit: int,
) -> None:
	monkeypatch.setattr(downloading, "BYTES", limit)
	file = server.attach("setup.zip", "application/zip", b"an archive")
	message = server.say(ADA, "", attachments=[file | {"size": told}])
	turn_on()
	assert "path" not in tool("discord_download", message=str(message), attachment=file["id"])
	assert not list((tmp_path / "downloads").iterdir())


def test_the_file_of_someone_who_is_not_an_allowed_recipient_is_not_saved(server: FakeDiscord, tmp_path: Path) -> None:
	file = server.attach("setup.zip", "application/zip", b"an archive")
	server.do(server.open_both)
	message = server.say(BOB, "", 100 + BOB, attachments=[file])
	turn_on()
	assert tool("discord_download", message=str(message), attachment=file["id"]) == "No message kept has this attachment."
	assert not list((tmp_path / "downloads").iterdir())


def test_who_is_connected_is_told_with_what_they_do(server: FakeDiscord) -> None:
	turn_on()
	ada, = json.loads(tool("discord_online"))["online"]
	assert (ada["username"], ada["status"], ada["activities"], ada["server"]) == ("ada", "idle", ["Chess"], "Lab")



def wrong_token(_server: FakeDiscord, patch: pytest.MonkeyPatch) -> None:
	patch.setattr(service, "token", lambda: "another")


def no_token(_server: FakeDiscord, patch: pytest.MonkeyPatch) -> None:
	patch.setattr(service, "token", lambda: "")


def no_library(_server: FakeDiscord, patch: pytest.MonkeyPatch) -> None:
	patch.setitem(sys.modules, "clairechan.face.actions.discord.bot", None)


def no_intents(server: FakeDiscord, _patch: pytest.MonkeyPatch) -> None:
	server.close_code = 4014


@pytest.mark.parametrize(("breaks", "state"), [
	(wrong_token, State.REFUSED), (no_token, State.NO_TOKEN), (no_library, State.NO_LIBRARY), (no_intents, State.NO_INTENTS),
])
def test_a_bot_that_cannot_connect_says_why_and_leaves_the_token_out_of_the_log(
	server: FakeDiscord, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
	breaks: Callable[[FakeDiscord, pytest.MonkeyPatch], None], state: State,
) -> None:
	with monkeypatch.context() as patch:
		breaks(server, patch)
		turn_on(state)
	assert tool("discord_online") == "The Discord bot is not connected."
	assert TOKEN not in caplog.text and "another" not in caplog.text

	server.close_code = 0
	SERVICE.sign_in()
	eventually(lambda: SERVICE.state is State.CONNECTED, "the bot to sign in once this is mended")


def test_the_tools_are_only_offered_to_the_users_own_sessions_and_while_the_bot_is_on(server: FakeDiscord) -> None:
	names = {action.name for action in group.ACTIONS}
	def offered(listed: list[JsonDict]) -> set[str]:
		return {found["name"] for found in listed} & names

	assert offered(tools.listed(child=False)) == set()
	changes: list[bool] = []
	SERVICE.switched.connect(lambda: changes.append(SERVICE.on))
	turn_on(transcription=True)
	assert offered(tools.listed(child=False)) == names
	assert offered(tools.listed(child=True)) == set() == offered(tools.remote())
	turn_off()
	assert changes == [True, False]


def test_the_sessions_do_not_get_the_token_in_their_environment(monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setenv(DISCORD_TOKEN, TOKEN)
	assert DISCORD_TOKEN not in environment()


@pytest.mark.parametrize("name", [".env", ".env.local", "id_ed25519", "server.pem", "my-passwords.txt", ".ssh/config"])
def test_a_file_that_may_hold_a_secret_is_never_sent(tmp_path: Path, name: str) -> None:
	path = tmp_path / name
	path.parent.mkdir(exist_ok=True)
	path.touch()
	with pytest.raises(service.RefusedError, match="never sent"):
		sent_files.sendable(str(path))


@pytest.mark.parametrize("text", [
	"notes.txt", r"\\server\share\notes.txt", r"\\?\C:\notes.txt", r"C:\notes.txt:hidden", "C:notes.txt",
])
def test_only_the_whole_path_of_a_file_of_a_drive_is_sent(text: str) -> None:
	with pytest.raises(service.RefusedError, match="whole path"):
		sent_files.sendable(text)


def test_of_her_folder_only_a_picture_the_user_pasted_is_sent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	captures = tmp_path / "captures"
	captures.mkdir()
	pasted, shot = captures / "pasted-0123.png", captures / "screen.png"
	pasted.touch()
	shot.touch()
	monkeypatch.setattr(sent_files, "APP_DATA", tmp_path)
	monkeypatch.setattr(sent_files, "CAPTURES", captures)
	assert sent_files.sendable(str(pasted)) == pasted
	with pytest.raises(service.RefusedError, match="never sent"):
		sent_files.sendable(str(shot))


def test_a_path_that_climbs_or_a_file_too_large_is_refused(tmp_path: Path) -> None:
	(tmp_path / "in").mkdir()
	secret, large = tmp_path / ".env", tmp_path / "large.bin"
	secret.touch()
	large.write_bytes(bytes(sent_files.FILES_BYTES + 1))
	with pytest.raises(service.RefusedError, match="never sent"):
		sent_files.sendable(str(tmp_path / "in" / ".." / ".env"))
	with pytest.raises(service.RefusedError, match="8 MB"):
		sent_files.read_files([str(large)])


def test_a_search_ignores_case_and_accents_and_an_older_version_never_replaces_a_newer_one() -> None:
	history = History(":memory:")
	history.know(Channel(GENERAL, "Lab", GUILD, "general", "text", 0))
	history.know(Channel(100 + ADA, "", 0, "ada", DM, ADA))
	history.keep([
		Message(1, GENERAL, ADA, "Ada", bot=False, text="L'Été arrive", edited=2.0),
		Message(2, GENERAL, BOT, "Claire", bot=True, text="Noted"),
		Message(3, 100 + ADA, ADA, "Ada", bot=False, text="été, in private"),
	])
	history.keep([Message(1, GENERAL, ADA, "Ada", bot=False, text="L'hiver arrive")])

	assert [message.id for message in history.search("ETE", "", 0, 0, 10)] == [1]
	assert [message.id for message in history.search("", str(BOT), 0, 0, 10)] == [2]
	assert history.recipients() == [] and history.dm(ADA) is None
	history.allow(Recipient(ADA, "ada"))
	history.know(Channel(100 + ADA, "", 0, "ada", DM, ADA))
	assert history.dm(ADA)
	history.close()

