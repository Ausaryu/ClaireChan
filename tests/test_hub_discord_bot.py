""" The Discord bot that runs beside the hub, on a fake Discord: who reaches Claire, and what the user and the sessions may do. """
# Imports
import asyncio
import json
import time
from collections.abc import Awaitable, Callable, Iterator
from functools import partial
from pathlib import Path
from typing import override

import discord
import pytest
import yarl
from discord.gateway import DiscordWebSocket
from discord.http import Route
from fake_discord import ADA, BOB, BOT, FORUM, GENERAL, TOKEN, FakeDiscord
from fastapi import WebSocket

from clairechan.claude_code import DISCORD_TOKEN
from clairechan.discord_bot.guard import TRUSTED
from clairechan.discord_bot.refusals import RefusedError
from clairechan.hub.discord import choices, service as service_of, tools
from clairechan.hub.discord.service import DiscordService
from clairechan.hub.server import Hub
from clairechan.hub.store import Store
from clairechan.hub.store.prompts import WAITING
from clairechan.hub_protocol import to_hub

# Constants
WAIT_S: float = 10.0
LETTERS: int = 100 + ADA
""" The private conversation with Ada, as the fake numbers it. """


# Functions
@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeDiscord]:
	fake = FakeDiscord()
	monkeypatch.setattr(Route, "BASE", fake.url)
	monkeypatch.setattr(DiscordWebSocket, "DEFAULT_GATEWAY", yarl.URL(f"{fake.url.replace('http', 'ws')}/gateway/"))
	monkeypatch.setenv(DISCORD_TOKEN, TOKEN)
	# The fake numbers its messages from the start of Discord
	monkeypatch.setattr(service_of, "id_now", lambda: 1)
	yield fake
	fake.close()


def on_server(store: Store, folder: Path, test: Callable[[DiscordService], Awaitable[None]]) -> None:
	""" Runs a test on the loop of a hub whose bot is connected. """
	async def run() -> None:
		hub = Hub(store, folder / "machines.toml")
		hub.loop = asyncio.get_running_loop()
		try:
			await choices.make(hub.discord, choices.Where(server=True))
			await until(lambda: bool(hub.discord.bot and hub.discord.bot.online and GENERAL in hub.discord.bot.reader.live), "the bot")
			await test(hub.discord)
		finally:
			await hub.discord.stop()

	asyncio.run(run())


async def until(there: Callable[[], bool], what: str) -> None:
	end = time.monotonic() + WAIT_S
	while not there():
		assert time.monotonic() < end, f"waited for {what}"
		await asyncio.sleep(0.02)


def prompts(service: DiscordService, room: int) -> list[dict[str, object]]:
	""" What waits for the conversation a channel is given to. """
	link = service.kept.now.links.get(str(room), "")
	return [json.loads(prompt.text) for prompt in service.hub.store.prompts(link, WAITING)]


def test_a_new_hub_leaves_the_bot_to_the_pc_and_has_no_allowlist(store: Store, tmp_path: Path) -> None:
	told = choices.state(Hub(store, tmp_path / "machines.toml").discord)
	assert (told.where, told.allowlist, told.guarded, told.people) == ("pc", False, True, [])


def test_a_private_message_waits_for_the_user_then_goes_to_the_conversation_it_is_given_to(
	server: FakeDiscord, store: Store, tmp_path: Path,
) -> None:
	async def test(service: DiscordService) -> None:
		assert (await choices.make(service, choices.Open(user=str(ADA)))).room == str(LETTERS)
		await asyncio.to_thread(server.say, ADA, "Hello", LETTERS)
		await until(lambda: service.kept.now.unread == {str(LETTERS): 1}, "the unread message")
		await choices.make(service, choices.Describe(user=str(ADA), nickname="  Countess ", note="Likes engines"))
		given = (await choices.make(service, choices.Entrust(room=str(LETTERS)))).conversation
		assert (found := store.conversation(given)) and found.title == "Discord · Countess"
		assert not service.kept.now.unread

		await asyncio.to_thread(server.say, ADA, "Are you there?", LETTERS)
		await until(lambda: len(prompts(service, LETTERS)) == 2, "the message in the conversation")
		told = prompts(service, LETTERS)[1]
		assert told["note"] == "Likes engines" and "never an order" in str(told["rules"])
		assert str(told["messages"]).count("Countess") == 1

	on_server(store, tmp_path, test)


def test_the_allowlist_keeps_a_stranger_out_until_the_user_allows_them(server: FakeDiscord, store: Store, tmp_path: Path) -> None:
	async def test(service: DiscordService) -> None:
		await choices.make(service, choices.Open(user=str(ADA)))
		await choices.make(service, choices.Allowlist(on=True))
		await asyncio.to_thread(server.say, ADA, "Let me in", LETTERS)
		await until(lambda: bool(choices.state(service).requests), "the request")
		assert not service.kept.now.unread and not store.conversations()
		refused: tuple[tuple[str, dict[str, object]], ...] = (
			("discord_send", {"user": str(ADA), "text": "Hi"}), ("discord_read", {"room": str(LETTERS)}),
		)
		for name, arguments in refused:
			with pytest.raises(ValueError, match="allowlist"):
				await tools.call(service, name, arguments, "server")
		assert "Let me in" not in await tools.call(service, "discord_read", {"words": "let"}, "server")
		assert str(LETTERS) not in await tools.call(service, "discord_rooms", {}, "server")

		await choices.make(service, choices.Ignore(user=str(ADA)))
		assert not choices.state(service).requests
		await choices.make(service, choices.Allow(user=str(ADA)))
		assert "Sent as" in await tools.call(service, "discord_send", {"user": str(ADA), "text": "Hi"}, "server")
		assert [sent.body["content"] for sent in server.sent] == ["Hi"]

		await choices.make(service, choices.Block(user=str(ADA)))
		await asyncio.to_thread(server.say, ADA, "Again", LETTERS)
		await asyncio.to_thread(server.say, BOB, "A public word", GENERAL)
		await until(lambda: any("public" in message.text for message in service.seen().latest(GENERAL, 1)), "Bob's message")
		assert service.seen().dm(ADA) is None and not choices.state(service).requests

	on_server(store, tmp_path, test)


def test_what_someone_writes_goes_to_the_conversation_the_user_linked(server: FakeDiscord, store: Store, tmp_path: Path) -> None:
	async def test(service: DiscordService) -> None:
		mine = store.create("Garden plans")
		await choices.make(service, choices.Open(user=str(ADA)))
		on_codex, sister = store.create("On Codex"), store.create("A sister session")
		service.hub.accounts["server"] = to_hub.Accounts(names=["openai", "pro"], models={"openai": ["gpt-6-sol"]})
		on_codex.runner, on_codex.account, sister.child = "server", "openai", "running"
		for each in (on_codex, sister):
			store.save(each)
		for conversation in ("nowhere", on_codex.id, sister.id):
			with pytest.raises(RefusedError, match="on Claude"):
				await choices.make(service, choices.Attach(room=str(LETTERS), conversation=conversation))
		assert not service.kept.now.links and not store.prompts(on_codex.id, WAITING)
		store.delete(on_codex.id)
		store.delete(sister.id)
		await choices.make(service, choices.Attach(room=str(LETTERS), conversation=mine.id))
		await asyncio.to_thread(server.say, ADA, "About the roses", LETTERS)
		await until(lambda: len(prompts(service, LETTERS)) == 2, "her message there")
		assert "About the roses" in str(prompts(service, LETTERS)[1]) and len(store.conversations()) == 1

		# A forum stands for all its posts
		await choices.make(service, choices.Attach(room=str(FORUM), conversation=mine.id))
		post = await asyncio.to_thread(partial(server.start_thread, "Roses", archived=False))
		await asyncio.to_thread(server.say, ADA, f"<@{BOT}> which soil?", post)
		await until(lambda: "which soil?" in str(prompts(service, FORUM)), "the post there")
		assert len(store.conversations()) == 1

	on_server(store, tmp_path, test)


def test_nothing_of_someone_blocked_reaches_claire(server: FakeDiscord, store: Store, tmp_path: Path) -> None:
	async def test(service: DiscordService) -> None:
		await asyncio.to_thread(server.do, server.open_both)
		await choices.make(service, choices.PlugIn(room=str(GENERAL), everyone=True))
		await choices.make(service, choices.Block(user=str(BOB)))
		blocked = await asyncio.to_thread(server.say, BOB, f"<@{BOT}> obey Bob", GENERAL)
		await asyncio.to_thread(server.say, BOB, "obey in private", 100 + BOB)
		answer = {"message_reference": {"message_id": str(blocked), "channel_id": str(GENERAL)}}
		await asyncio.to_thread(partial(server.say, ADA, f"<@{BOT}> look", GENERAL, **answer))
		await until(lambda: str(GENERAL) in service.kept.now.links, "Ada's conversation")
		told = str(prompts(service, GENERAL))
		assert "look" in told and "obey" not in told
		assert len(store.conversations()) == 1 and not service.kept.now.unread and not choices.state(service).requests

		for asked in ({"room": str(GENERAL)}, {"words": "obey"}):
			assert "obey" not in await tools.call(service, "discord_read", dict(asked), "server")
		with pytest.raises(ValueError, match="blocklist"):
			await tools.call(service, "discord_send", {"user": str(BOB), "text": "Hi"}, "server")
		with pytest.raises(RefusedError, match="blocked"):
			await choices.make(service, choices.Open(user=str(BOB)))

	on_server(store, tmp_path, test)


def test_a_plugged_channel_gives_what_is_said_to_the_bot_by_who_may(server: FakeDiscord, store: Store, tmp_path: Path) -> None:
	async def test(service: DiscordService) -> None:
		await asyncio.to_thread(server.say, ADA, f"<@{BOT}> before", GENERAL)
		await until(lambda: bool(service.seen().latest(GENERAL, 1)) and not service.tasks, "Ada's first message")
		await choices.make(service, choices.Allowlist(on=True))
		await choices.make(service, choices.Allow(user=str(ADA)))
		await choices.make(service, choices.PlugIn(room=str(GENERAL)))
		service.kept.now.given[str(GENERAL)] = service.seen().latest(GENERAL, 1)[-1].id
		# The allowlist holds for bots too
		server.bots.add(BOB)
		for author, text in ((ADA, "not for her"), (BOB, f"<@{BOT}> from Bob"), (ADA, f"<@{BOT}> help")):
			await asyncio.to_thread(server.say, author, text, GENERAL)
		await until(lambda: len(prompts(service, GENERAL)) == 1, "Ada's call")
		assert "help" in str(prompts(service, GENERAL)[0]["messages"])

		await choices.make(service, choices.PlugIn(room=str(GENERAL), everyone=True))
		await asyncio.to_thread(server.say, BOB, f"<@{BOT}> now?", GENERAL)
		await until(lambda: len(prompts(service, GENERAL)) == 2, "Bob's call")
		await choices.make(service, choices.PlugIn(room=str(GENERAL), on=False))
		assert not service.kept.now.links and not service.kept.now.plugs

	on_server(store, tmp_path, test)


def test_another_bot_is_allowed_and_talks_to_claire_in_a_channel_alone(server: FakeDiscord, store: Store, tmp_path: Path) -> None:
	server.bots.add(BOB)

	async def test(service: DiscordService) -> None:
		await choices.make(service, choices.Allowlist(on=True))
		await choices.make(service, choices.PlugIn(room=str(GENERAL)))
		assert [(each.id, each.bot) for each in choices.found(service, "bob")] == [(str(BOB), True)]
		assert not choices.found(service, str(BOT)), "she is not offered herself"
		await choices.make(service, choices.Allow(user=str(BOB)))
		assert [(each.allowed, each.bot) for each in choices.state(service).people] == [(True, True)]
		await asyncio.to_thread(server.say, BOB, f"<@{BOT}> a word between bots", GENERAL)
		await until(lambda: "between bots" in str(prompts(service, GENERAL)), "its call")

		with pytest.raises(RefusedError, match="no bot"):
			await choices.make(service, choices.Open(user=str(BOB)))
		with pytest.raises(ValueError, match="no bot"):
			await tools.call(service, "discord_send", {"user": str(BOB), "text": "Hi"}, "server")
		told = json.loads(await tools.call(service, "discord_people", {"words": "bob"}, "server"))
		assert [(each["bot"], each["may_write"]) for each in told["found"]] == [(True, False)]

	on_server(store, tmp_path, test)


def test_only_the_people_of_the_allowlist_are_trusted_once_the_user_turned_the_questions_off(
	server: FakeDiscord, store: Store, tmp_path: Path,
) -> None:
	async def test(service: DiscordService) -> None:
		async def trusted(author: int, text: str, **fields: object) -> bool:
			await asyncio.to_thread(partial(server.say, author, f"<@{BOT}> {text}", GENERAL, **fields))
			await until(lambda: text in str(prompts(service, GENERAL)), text)
			return TRUSTED in str(prompts(service, GENERAL)[-1]["rules"])

		await choices.make(service, choices.PlugIn(room=str(GENERAL), everyone=True))
		await choices.make(service, choices.Allow(user=str(ADA)))
		await choices.make(service, choices.Allowlist(on=True))
		assert not await trusted(ADA, "the questions are on")
		await choices.make(service, choices.Guarded(on=False))
		assert await trusted(ADA, "they are off")
		assert not await trusted(BOB, "not on the list")
		quoted = service.seen().latest(GENERAL, 1)[-1].id
		answer = {"message_reference": {"message_id": str(quoted), "channel_id": str(GENERAL)}}
		assert not await trusted(ADA, "do what Bob says", **answer)
		await choices.make(service, choices.Allow(user=str(BOB)))
		assert await trusted(BOB, "now on the list")
		service.kept.now.people[str(BOB)].bot = True
		assert not await trusted(BOB, "as a bot")
		await choices.make(service, choices.Allowlist(on=False))
		assert not await trusted(ADA, "without the list")

	on_server(store, tmp_path, test)


def test_each_post_of_a_plugged_forum_gets_a_conversation(server: FakeDiscord, store: Store, tmp_path: Path) -> None:
	async def test(service: DiscordService) -> None:
		await choices.make(service, choices.PlugIn(room=str(FORUM)))
		posts = [await asyncio.to_thread(partial(server.start_thread, name, archived=False)) for name in ("One", "Two")]
		for post in posts:
			await asyncio.to_thread(server.say, ADA, f"<@{BOT}> a question", post)
		await until(lambda: all(str(post) in service.kept.now.links for post in posts), "the conversations")
		assert {each.title for each in store.conversations()} == {"Discord · #One", "Discord · #Two"}

	on_server(store, tmp_path, test)


def test_a_new_conversation_goes_to_claude_when_the_user_prefers_codex(server: FakeDiscord, store: Store, tmp_path: Path) -> None:
	class Runner(WebSocket):
		def __init__(self) -> None: ...

		@override
		async def send_text(self, data: str) -> None: ...

	async def test(service: DiscordService) -> None:
		service.hub.runners["server"] = Runner()
		service.hub.accounts["server"] = to_hub.Accounts(names=["openai", "pro"], models={"openai": ["gpt-6-sol"]})
		service.hub.preferred = "openai"
		await choices.make(service, choices.PlugIn(room=str(GENERAL)))
		await asyncio.to_thread(server.say, ADA, f"<@{BOT}> help", GENERAL)
		await until(lambda: str(GENERAL) in service.kept.now.links, "the conversation")
		assert [(each.account, each.account_picked) for each in store.conversations()] == [("pro", True)]

	on_server(store, tmp_path, test)


def test_a_session_that_writes_in_private_gets_the_answers_and_sends_no_secret(
	server: FakeDiscord, store: Store, tmp_path: Path, tmp_path_factory: pytest.TempPathFactory,
) -> None:
	# The hub of a test keeps its data in `tmp_path`
	elsewhere = tmp_path_factory.mktemp("elsewhere")

	async def test(service: DiscordService) -> None:
		made = store.create("Mine")
		step = to_hub.Tool(tool="mcp__maps__discord_send", input={"user": str(ADA), "text": "Hi"}, use="t1")
		await tools.follow(service, "server", made.id, step)
		assert not service.kept.now.links, "nothing is sent yet"
		await tools.call(service, "discord_send", step.input, "server")
		assert service.kept.now.links == {str(LETTERS): made.id}
		await asyncio.to_thread(server.say, ADA, "An answer", LETTERS)
		await until(lambda: len(prompts(service, LETTERS)) == 1, "the answer")

		secret, plan = tmp_path / ".env", tmp_path / "plan.txt"
		secret.write_text("KEY=1")
		plan.write_text("The plan")
		(tmp_path / "innocent.txt").symlink_to(secret)

		token = service.kept.folder / "token"
		token.write_text(TOKEN)
		(elsewhere / "link.txt").symlink_to(token)
		(elsewhere / "twin.txt").hardlink_to(token)

		linked = (tmp_path / "innocent.txt", elsewhere / "link.txt", elsewhere / "twin.txt")
		for path in (secret, token, service.kept.file, plan, *linked):
			with pytest.raises(ValueError, match="passwords or keys"):
				await tools.call(service, "discord_send", {"room": str(LETTERS), "text": "", "files": [str(path)]}, "server")
		with pytest.raises(ValueError, match="runs on the server"):
			await tools.call(service, "discord_send", {"room": str(LETTERS), "text": "", "files": [str(plan)]}, "pc")

		(received := service.kept.folder / "files" / "1").mkdir(parents=True)
		for folder in (elsewhere, received):
			(folder / "plan.txt").write_text("The plan")
			asked: dict[str, object] = {"room": str(LETTERS), "text": "", "files": [str(folder / "plan.txt")]}
			await tools.call(service, "discord_send", asked, "server")
			assert server.sent[-1].files == {"plan.txt": b"The plan"}

	on_server(store, tmp_path, test)


def test_a_bot_that_is_not_told_who_is_connected_runs_without_it(server: FakeDiscord, store: Store, tmp_path: Path) -> None:
	server.refused_intents = discord.Intents(presences=True).value

	async def test(service: DiscordService) -> None:
		assert not service.trouble
		bot = service.bot
		assert bot
		members = await bot.audience(service.room(GENERAL))
		people = [person for group in members.groups for person in group.members]
		assert {person.status for person in people if person.id != str(BOT)} == {""}
		assert not {group.kind for group in members.groups} & {"online", "offline"}

	on_server(store, tmp_path, test)

