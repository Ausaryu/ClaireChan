""" What the hub is told of a turn that waits for its model: the tokens its terminal counts, and since when nothing came. """
# Imports
from pathlib import Path

import pytest
import stouputils as stp
from claude_hooks import event
from fake_terminal import FakePty
from stouputils.typing import JsonDict
from test_hub_link import FakeCore
from waiting import eventually

import clairechan.app.sessions.remote.session as remote_module
from clairechan.app.hub_link.bridge import HubBridge
from clairechan.app.hub_link.link import HubLink
from clairechan.app.hub_link.shell_tasks import Beat
from clairechan.app.sessions.remote.session import RemoteSession
from clairechan.config import Config
from clairechan.conversations.accounts import Account
from clairechan.conversations.registry import Conversation, Registry
from clairechan.hub_protocol import shell_tasks, to_hub


# Functions
@pytest.mark.usefixtures("app", "session_files")
def test_the_hub_is_told_the_tokens_of_a_reasoning_and_since_when_nothing_came_but_while_a_tool_runs(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	told: list[to_hub.Live] = []

	def tell(_link: HubLink, _conversation: str, live: to_hub.Live) -> None:
		told.append(live)

	def kill_nothing(_pid: int) -> None:
		""" Stands in for the end of a process the fake terminal never had. """

	monkeypatch.setattr(HubLink, "tell", tell)
	monkeypatch.setattr(remote_module, "spawn", FakePty.spawn)
	monkeypatch.setattr(stp, "kill_process_tree", kill_nothing)
	monkeypatch.setattr(shell_tasks, "SETTLE_S", 0)

	link = HubLink("token", "wss://hub.test/ws/runner", local=tmp_path)
	core = FakeCore(Registry(tmp_path / "conversations.json", tmp_path / "session_id"))
	account = Account("default", tmp_path / "config")
	session = RemoteSession(Conversation("c1"), account, "http://127.0.0.1:1", "http://127.0.0.1:2", Config.load())
	core.sessions["c1"] = session  # type: ignore[assignment]
	link.writer.follow(["c1"])
	beat = Beat(HubBridge(link, core))  # type: ignore[arg-type]

	def heard() -> tuple[int, int | None]:
		""" What a beat tells: the tokens, and the seconds of silence. """
		told.clear()
		beat.tell()
		[live] = eventually(lambda: list(told), "how far the turn is")
		return live.tokens, live.quiet

	def count(tokens: str) -> None:
		FakePty.spawned[-1].output.put(f"\x1b[2J\x1b[H* Forging... (38s \u00b7 \u2193 {tokens} tokens \u00b7 thinking)\r\n")
		eventually(lambda: f"{tokens} tokens" in session.text(), "the count to show")

	call: JsonDict = {"tool_name": "Bash", "tool_use_id": "t1", "transcript_path": str(tmp_path / "none.jsonl")}
	try:
		session.on_hook(event("UserPromptSubmit", prompt="Go", transcript_path=call["transcript_path"]))
		count("5.3k")
		assert heard() == (5300, 0)
		session.awaited.heard_at -= 75
		assert heard() == (5300, 75)
		count("5.4k")
		assert heard() == (5400, 0)

		session.on_hook(event("PreToolUse", tool_input={}, **call))
		assert heard() == (0, None)
		session.on_hook(event("PostToolUse", tool_input={}, **call))
		assert heard() == (5400, 0)
	finally:
		session.close()
		FakePty.spawned[-1].output.put(None)

