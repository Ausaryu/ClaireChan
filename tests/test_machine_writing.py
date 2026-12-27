""" The texts a runner's agents and the sister sessions of a machine write, told to the hub as they grow. """
# Imports
import asyncio
import sys
import urllib.request
from pathlib import Path

import pytest
import stouputils as stp
from claude_hooks import body
from hub_clients import decoded
from test_runner import FAKE_CLAUDE, FAKE_CODEX, WAIT_S, Hub, wait_for
from waiting import eventually_async

import clairechan.engines.codex_process as codex_module
import clairechan.engines.engine as engine_module
import clairechan.engines.process as process_module
from clairechan.conversations.accounts import Account, Pool
from clairechan.hub_protocol import sister_texts, to_runner
from clairechan.runner.client import Runner


# Functions
def written(hub: Hub) -> str:
	""" The text the hub puts together from the pieces it is told, each beginning where the one before ends. """
	text = ""
	for event in hub.events():
		if event["kind"] == "writing":
			text = text[:event.get("start", 0)] + event["text"]
	return text


@pytest.mark.parametrize("engine", ["claude", "codex"])
def test_a_text_reaches_the_hub_as_it_is_written_once_a_client_shows_its_conversation(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch, engine: str,
) -> None:
	seen = str(tmp_path / "seen.jsonl")
	monkeypatch.setattr(process_module, "COMMAND", (sys.executable, str(FAKE_CLAUDE), seen))
	monkeypatch.setattr(codex_module, "COMMAND", (sys.executable, str(FAKE_CODEX), seen))
	monkeypatch.setattr(engine_module, "HOME", tmp_path / "home")

	async def scenario() -> None:
		hub = Hub()
		runner = Runner("server", "", Pool([Account("mine", tmp_path / "config", engine=engine)]))
		runner.socket = hub
		await runner.handle(decoded({"kind": "prompt", "conversation": "c1", "text": "work"}))
		await eventually_async(lambda: runner.texts.writer.texts.get("c1") == "I am working.", "the text to be read", WAIT_S)
		assert written(hub) == ""

		await runner.handle(to_runner.Followed(conversations=["c1"]))
		assert written(hub) == "I am working."
		await runner.handle(decoded({"kind": "stop", "conversation": "c1"}))
		await wait_for(hub, "failed")
		told = [(event["kind"], event["text"]) for event in hub.events() if event["kind"] in ("said", "failed")]
		assert told == [("said", "I am working."), ("failed", "Stopped.")], "what was written before the stop is lost"
		await runner.handle(to_runner.Followed(conversations=["c1"]))
		assert hub.types().count("writing") == 1, "a turn that ended was told as being written"
		await runner.close()

	asyncio.run(scenario())


def test_a_text_told_a_few_times_a_second_is_told_to_its_last_words_though_none_follow(monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(engine_module, "WRITING_S", 0.02)
	told: list[object] = []

	async def listener(_engine: object, event: object) -> None:
		told.append(getattr(event, "text", ""))

	async def scenario() -> None:
		agent = engine_module.Engine[str]("c1", "", Account("mine"), listener)
		agent.on_piece("One, ")
		await eventually_async(lambda: told, "the first words", WAIT_S)
		for words in ("two, ", "three."):
			agent.on_piece(words)
		await eventually_async(lambda: told[-1] == "One, two, three.", "the last words", WAIT_S)

	asyncio.run(scenario())
	assert told == ["One,", "One, two, three."]


def display(index: int, delta: str) -> None:
	""" Posts a piece of what the session s1 writes, as the hook of a sister session's settings has Claude Code do. """
	posted = sister_texts.hook()["MessageDisplay"][0]["hooks"]
	assert stp.is_generic_instance(posted, list[dict[str, object]])
	piece = body("MessageDisplay", message_id="m1", index=index, delta=delta, final=False)
	urllib.request.urlopen(urllib.request.Request(str(posted[0]["url"]), piece), timeout=WAIT_S).close()


def test_a_sister_session_posts_what_it_writes_to_its_machine_which_tells_the_hub(tmp_path: Path) -> None:
	async def scenario() -> None:
		hub = Hub()
		runner = Runner("server", "", Pool([Account("mine", tmp_path)]))
		runner.socket, runner.loop = hub, asyncio.get_running_loop()
		runner.known = {"child-ab12": to_runner.Listed("child-ab12", runner="server", child="running", session="s1")}
		await runner.handle(to_runner.Followed(conversations=["child-ab12"]))
		assert sister_texts.hook() == {}, "a session posts to a machine that never listened"
		sister_texts.serve(runner.texts.hear)
		for index, delta in enumerate(("Je lis.\n", "Je range.\n")):
			await asyncio.to_thread(display, index, delta)
		await eventually_async(lambda: written(hub) == "Je lis.\nJe range.", "the text on the hub", WAIT_S)

	asyncio.run(scenario())

