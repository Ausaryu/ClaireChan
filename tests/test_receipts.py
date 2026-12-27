""" The receipts a runner gives the hub of the prompts it sends, whatever stops in between. """
# Imports
import asyncio
import json
import sys
from pathlib import Path

import pytest
from hub_clients import decoded
from stouputils.typing import JsonDict
from test_runner import FAKE_CLAUDE, FAKE_CODEX, Hub, wait_for
from waiting import eventually_async

import clairechan.engines.codex_process as codex_module
import clairechan.engines.engine as engine_module
import clairechan.engines.process as process_module
from clairechan.conversations.accounts import Account, Pool
from clairechan.runner.client import Runner


# Functions
def prompt(prompt_id: str, text: str) -> JsonDict:
	return {"kind": "prompt", "conversation": "c1", "id": prompt_id, "text": text}


def receipts(hub: Hub) -> list[JsonDict]:
	return [message for message in hub.sent if message["kind"] in ("taken", "untaken")]


def taken(prompt_id: str) -> JsonDict:
	return {"kind": "taken", "prompts": [prompt_id]}


def done(*prompts: str) -> JsonDict:
	return {"kind": "taken", "done": list(prompts)}


def replies(hub: Hub) -> list[str]:
	return [str(event.get("text")) for event in hub.events() if event["kind"] in ("reply", "failed")]


@pytest.fixture
def seen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
	""" Has the runners start the agents that play Claude Code and Codex, and gives the file that keeps what they read. """
	file = tmp_path / "seen.jsonl"
	monkeypatch.setattr(process_module, "COMMAND", (sys.executable, str(FAKE_CLAUDE), str(file)))
	monkeypatch.setattr(codex_module, "COMMAND", (sys.executable, str(FAKE_CODEX), str(file)))
	monkeypatch.setattr(engine_module, "HOME", tmp_path / "home")
	return file


def texts(seen: Path) -> list[str]:
	""" The prompts Claude Code was sent. """
	lines = map(json.loads, seen.read_text(encoding="utf-8").splitlines())
	return [line["message"]["content"] for line in lines if line["type"] == "user"]


def test_a_prompt_the_hub_sends_twice_is_read_once_and_one_an_agent_left_comes_again(seen: Path, tmp_path: Path) -> None:
	async def scenario() -> None:
		hub, pool = Hub(), Pool([Account("perso", tmp_path / "config")])
		runner = Runner("server", "sonnet", pool)
		runner.socket = hub
		await runner.handle(decoded(prompt("p1", "bonjour")))
		await wait_for(hub, "reply")
		# As when the connection dropped before the hub got the receipt
		await runner.handle(decoded(prompt("p1", "bonjour")))
		assert receipts(hub) == [taken("p1"), done("p1"), taken("p1")]

		await runner.handle(decoded(prompt("p2", "write notes.txt")))
		await wait_for(hub, "asked")
		agent = runner.processes["c1"].process
		assert agent
		agent.kill()
		await wait_for(hub, "died")
		assert receipts(hub)[-1] == {"kind": "taken", "cut": ["p2"]}

		await runner.handle(decoded(prompt("p2", "encore")))
		await eventually_async(lambda: receipts(hub)[-2:] == [taken("p2"), done("p2")], "the prompt taken again")
		assert texts(seen) == ["bonjour", "write notes.txt", "encore"]

		# Started again, it says what it has before anything else
		await runner.handle(decoded(prompt("p3", "work")))
		await runner.close()
		again, hub = Runner("server", "sonnet", pool), Hub()
		again.socket = hub
		await again.connected()
		assert hub.sent[0] == {"kind": "taken", "done": ["p1", "p2"], "cut": ["p3"]}

	asyncio.run(scenario())


def test_a_prompt_whose_agent_does_not_start_is_told_as_untaken_and_taken_once_it_does(
	seen: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	async def scenario() -> None:
		hub = Hub()
		runner = Runner("server", "sonnet", Pool([Account("perso", tmp_path / "config")]))
		runner.socket = hub
		with monkeypatch.context() as patched:
			patched.setattr(process_module, "COMMAND", (str(tmp_path / "missing"),))
			await runner.handle(decoded(prompt("p1", "bonjour")))
		[refused] = receipts(hub)
		assert (refused["kind"], refused["prompt"]) == ("untaken", "p1") and refused["text"]

		await runner.handle(decoded(prompt("p1", "bonjour")))
		await wait_for(hub, "reply")
		assert receipts(hub)[1:] == [taken("p1"), done("p1")]
		assert texts(seen) == ["bonjour"]
		await runner.close()

	asyncio.run(scenario())


@pytest.mark.parametrize("engine", ["claude", "codex"])
def test_a_prompt_sent_to_a_turn_the_user_stops_is_answered_by_the_next_one(seen: Path, tmp_path: Path, engine: str) -> None:
	async def scenario() -> None:
		hub = Hub()
		runner = Runner("server", "sonnet", Pool([Account("perso", tmp_path / "config", engine=engine)]))
		runner.socket = hub
		await runner.handle(decoded(prompt("p1", "work")))
		await runner.handle(decoded(prompt("p2", "bonjour")))
		await eventually_async(lambda: len(runner.processes["c1"].unread.waiting) == 1, "the first one read")
		await runner.handle(decoded({"kind": "stop", "conversation": "c1"}))

		await wait_for(hub, "reply")
		assert replies(hub) == ["Stopped.", "Done: bonjour" if engine == "claude" else "Codex: bonjour"]
		assert receipts(hub) == [taken("p1"), taken("p2"), done("p1"), done("p2")]
		await runner.close()

	asyncio.run(scenario())


@pytest.mark.parametrize("engine", ["claude", "codex"])
def test_an_agent_that_dies_leaves_to_the_hub_the_prompt_a_stopped_turn_did_not_read(seen: Path, tmp_path: Path, engine: str) -> None:
	async def scenario() -> None:
		hub = Hub()
		runner = Runner("server", "sonnet", Pool([Account("perso", tmp_path / "config", engine=engine)]))
		runner.socket = hub
		await runner.handle(decoded(prompt("p1", "work")))
		await runner.handle(decoded(prompt("p2", "work")))
		await eventually_async(lambda: len(runner.processes["c1"].unread.waiting) == 1, "the first one read")
		await runner.handle(decoded({"kind": "stop", "conversation": "c1"}))
		await eventually_async(lambda: receipts(hub)[-1] == done("p1"), "the end of its turn")
		agent = runner.processes["c1"].process
		assert agent
		agent.kill()
		await wait_for(hub, "died")
		assert receipts(hub)[-1] == {"kind": "taken", "cut": ["p2"]}

	asyncio.run(scenario())

