""" What the Discord bot of the hub makes of an absence, of a call that fails and of a right it lost, on a fake Discord. """
# Imports
import asyncio
from pathlib import Path

import pytest
from fake_discord import ADA, BOT, FORUM, GENERAL, GUILD, READ_AND_WRITE, STAFF, FakeDiscord
from test_hub_discord_bot import LETTERS, on_server, prompts, server, until

from clairechan.discord_bot.history import Message
from clairechan.hub.discord import choices, hearing, reader, tools
from clairechan.hub.discord.service import DiscordService
from clairechan.hub.store import Store
from clairechan.hub_protocol import to_hub
from clairechan.hub_protocol.events import tool_of

# Constants
__all__: list[str] = ["server"]


# Functions
def test_a_call_that_fails_or_is_refused_takes_no_conversation(server: FakeDiscord, store: Store, tmp_path: Path) -> None:
	async def test(service: DiscordService) -> None:
		await choices.make(service, choices.Open(user=str(ADA)))
		mine, other = store.create("Mine"), store.create("Other")
		service.link(LETTERS, mine.id)
		empty: dict[str, object] = {"room": str(LETTERS), "text": " "}
		await tools.follow(service, "server", other.id, to_hub.Tool(tool="mcp__maps__discord_send", input=empty, use="t1"))
		with pytest.raises(ValueError, match="empty"):
			await tools.call(service, "discord_send", empty, "server")

		hello: dict[str, object] = {"room": str(LETTERS), "text": "Hello"}
		await tools.follow(service, "server", other.id, to_hub.Tool(tool="mcp__maps__discord_send", input=hello, use="t2"))
		await tools.follow(service, "server", other.id, to_hub.Result(use="t2", failed=True, text="Refused", images=[]))
		await tools.call(service, "discord_send", hello, "server")
		assert service.kept.now.links == {str(LETTERS): mine.id}

		# Codex tells its step once the call ended, without an id
		await tools.follow(service, "server", mine.id, to_hub.Tool(tool="maps.discord_send", input=hello))
		long: dict[str, object] = {"user": str(ADA), "text": "é" * 60}
		await tools.call(service, "discord_send", long, "server")
		await tools.follow(service, "server", other.id, tool_of("maps.discord_send", long))
		assert service.kept.now.links == {str(LETTERS): other.id}

		await tools.call(service, "discord_follow", {"room": str(GENERAL)}, "server")
		await tools.follow(service, "server", mine.id, to_hub.Tool(tool="maps.discord_follow", input={"room": str(GENERAL)}))
		assert service.kept.now.links[str(GENERAL)] == mine.id

	on_server(store, tmp_path, test)


def test_a_long_absence_loses_no_message_and_stops_once_unplugged(
	server: FakeDiscord, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(hearing, "READ", 3)

	async def test(service: DiscordService) -> None:
		await choices.make(service, choices.PlugIn(room=str(GENERAL)))
		service.seen().keep(Message(id, GENERAL, ADA, "Ada", bot=False, text=f"<@{BOT}> n{id}") for id in range(2, 10))
		await service.hearing.look(GENERAL)
		assert [str(told["messages"]).count(f"n{id}") for id, told in enumerate(prompts(service, GENERAL), 2)] == [1] * 8

		service.link(GENERAL, "")
		made = service.converse

		async def unplugged(title: str, prompt: str) -> str:
			conversation = await made(title, prompt)
			service.unplug(GENERAL)
			return conversation

		monkeypatch.setattr(service, "converse", unplugged)
		service.seen().keep(Message(id, GENERAL, ADA, "Ada", bot=False, text=f"<@{BOT}> n{id}") for id in range(10, 13))
		await service.hearing.look(GENERAL)
		assert len(store.conversations()) == 2 and not service.kept.now.links

	on_server(store, tmp_path, test)


def test_a_stranger_who_wrote_too_much_is_told_once_and_may_ask_again(
	server: FakeDiscord, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(reader, "STRANGER_MESSAGES", 2)
	told: list[str] = []

	async def notify(_service: DiscordService, _title: str, body: str, _room: int = 0) -> None:
		told.append(body)

	monkeypatch.setattr(DiscordService, "notify", notify)

	async def test(service: DiscordService) -> None:
		await choices.make(service, choices.Allowlist(on=True))
		await asyncio.to_thread(server.do, server.open_both)
		await asyncio.to_thread(server.say, ADA, "one", LETTERS)
		await until(lambda: told == ["one"], "the first request")
		await choices.make(service, choices.Ignore(user=str(ADA)))

		assert service.bot
		service.bot.reader.live.clear()
		service.bot.online = False
		for text in ("two", "three", "four"):
			await asyncio.to_thread(server.say, ADA, text, LETTERS)
		await asyncio.to_thread(server.say, ADA, "end", GENERAL)
		await until(lambda: any(each.text == "end" for each in service.seen().latest(GENERAL, 1)), "all that was said")
		service.bot.online = True
		service.bot.read_again()
		await until(lambda: len(told) == 2, "the second request")
		assert told == ["one", "two"]
		assert [each.text for each in choices.state(service).requests[0].messages] == ["two", "three"]

	on_server(store, tmp_path, test)


def test_what_the_bot_may_no_longer_see_is_not_read_to_claire(server: FakeDiscord, store: Store, tmp_path: Path) -> None:
	async def test(service: DiscordService) -> None:
		await asyncio.to_thread(server.say, ADA, "a plan", GENERAL)
		post = await asyncio.to_thread(lambda: server.start_thread("Ideas", archived=False))
		await asyncio.to_thread(server.say, ADA, "a plan of the post", post)
		await until(lambda: len(service.seen().search("plan", "", 0, 0, 9)) == 2, "both messages")
		assert "of the post" in await tools.call(service, "discord_read", {"words": "plan"}, "server")

		assert service.bot
		service.bot.online = False
		assert "plan" not in await tools.call(service, "discord_read", {"words": "plan"}, "server")
		service.bot.online = True

		closed = [{"id": str(GUILD), "type": 0, "allow": "0", "deny": READ_AND_WRITE}]
		for room in (GENERAL, FORUM):
			server.rooms[room]["permission_overwrites"] = closed
			await asyncio.to_thread(server.do, lambda room=room: server.tell("CHANNEL_UPDATE", server.rooms[room]))
		await until(lambda: not any(service.reads(service.room(room)) for room in (GENERAL, FORUM)), "the lost rights")
		assert "plan" not in await tools.call(service, "discord_read", {"words": "plan"}, "server")
		assert '"found":[]' in await tools.call(service, "discord_rooms", {}, "server")
		for room in (GENERAL, post, STAFF):
			with pytest.raises(ValueError, match=r"may not read|gone"):
				await tools.call(service, "discord_read", {"room": str(room)}, "server")

	on_server(store, tmp_path, test)

