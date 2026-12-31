""" A session of the remote control mode that seems to run a turn while Claude Code rests: what waited for its end goes by itself. """
# Imports
import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import stouputils as stp
from claude_hooks import event
from fake_terminal import FakePty
from pc_core import started_core
from PySide6.QtWidgets import QApplication
from stouputils.typing import JsonDict
from waiting import eventually

import clairechan.app.sessions.remote.session as remote_module
from clairechan.app.core import Core
from clairechan.app.hub_link.bridge import HubBridge
from clairechan.app.hub_link.link import HubLink
from clairechan.app.sessions import cut
from clairechan.app.sessions.remote import typed_into
from clairechan.app.sessions.remote.session import RemoteSession
from clairechan.hub_protocol import to_hub
from clairechan.hub_protocol.handoff import told_again

# Constants
NOTICE: str = "<task-notification>Done</task-notification>"
ENDED: JsonDict = {"type": "system", "subtype": "turn_duration", "durationMs": 1500}
SUMMARY: JsonDict = {
	"type": "user", "isCompactSummary": True, "message": {"content": "This session is being continued"},
	"timestamp": "2026-01-01T00:00:00Z",
}
""" What a compaction during a turn writes, dated from before that turn. """


# Classes
class Bench:
	""" Her core, paired with a hub, on one session in a `FakePty`, whose transcript the test writes. """

	def __init__(self, core: Core, told: list[to_hub.Frame], transcript: Path) -> None:
		self.core, self.told, self.transcript = core, told, transcript
		# The session of a blank conversation is replaced by its first prompt
		core.registry.current().title = "Le site"
		session = core.focused()
		assert isinstance(session, RemoteSession)
		self.session = session
		session.started.set()

	def write(self, *rows: JsonDict, ago_s: float = 60) -> None:
		at = (datetime.now(UTC) - timedelta(seconds=ago_s)).isoformat()
		self.transcript.write_text("\n".join(json.dumps({"timestamp": at} | row) for row in rows), encoding="utf-8")

	def hook(self, name: str, **fields: object) -> None:
		self.core.on_hook(self.session.conversation.id, event(name, transcript_path=str(self.transcript), **fields))

	def events(self) -> list[to_hub.Event]:
		return [each for each in self.told if isinstance(each, to_hub.Event)]


# Functions
def user(text: str) -> JsonDict:
	return {"type": "user", "message": {"content": text}}


@pytest.fixture
def bench(app: QApplication, tmp_path: Path, session_files: None, monkeypatch: pytest.MonkeyPatch) -> Iterator[Bench]:
	def kill_nothing(_pid: int) -> None:
		""" The fake terminal has no process. """

	monkeypatch.setattr(remote_module, "spawn", FakePty.spawn)
	monkeypatch.setattr(stp, "kill_process_tree", kill_nothing)
	monkeypatch.setattr(typed_into, "REST_S", 0.0)
	core, _peer = started_core(tmp_path, monkeypatch)
	core.sessions.clear()
	core.engine = RemoteSession
	link, told = HubLink("token", "wss://hub.test/ws/runner", local=tmp_path), list[to_hub.Frame]()
	monkeypatch.setattr(link, "send", told.append)
	bench = Bench(core, told, tmp_path / "s1.jsonl")
	core.hub = HubBridge(link, core)
	# What a turn used is read on a thread, which these transcripts do not hold
	bench.session.hub_listens = False
	yield bench
	bench.session.close()
	FakePty.spawned[-1].output.put(None)


@pytest.mark.parametrize("compacted", [[], [SUMMARY]])
def test_the_end_of_a_command_a_turn_read_leaves_the_session_free_for_what_comes_next(bench: Bench, compacted: list[JsonDict]) -> None:
	bench.core.type("Range.")
	bench.hook("UserPromptSubmit", prompt="Range.")
	bench.hook("UserPromptSubmit", prompt=NOTICE)
	read = {"type": "queued_command", "prompt": NOTICE, "origin": {"kind": "task-notification"}}
	bench.write(user("Range."), {"type": "attachment", "attachment": read}, *compacted, {"type": "assistant"}, ago_s=0)
	bench.hook("Stop", last_assistant_message="Rangé.")
	assert not bench.session.busy


def test_what_waits_for_a_turn_that_never_starts_goes_by_itself_and_a_prompt_nobody_read_is_told_again_once(bench: Bench) -> None:
	core, session = bench.core, bench.session
	core.type("Range.")
	bench.hook("UserPromptSubmit", prompt="Range.")
	core.type("Et le lint ?")
	core.hub.release(session.conversation)  # type: ignore[union-attr]
	bench.hook("UserPromptSubmit", prompt="Et le lint ?")
	bench.write(user("Range."), {"type": "assistant"}, ENDED)
	bench.hook("Stop", last_assistant_message="Rangé.")
	core.type("Puis commit.")
	assert session.busy and "Puis commit." not in session.typist.waiting

	session.typist.waiting.clear()
	session.check_rest()
	assert list(session.typist.waiting) == [told_again(["Et le lint ?"]), "Puis commit."]
	assert session.conversation.unanswered == ["Et le lint ?", "Puis commit."]


def test_a_claude_code_that_goes_on_taking_no_prompt_is_replaced_by_one_told_it_again(
	bench: Bench, monkeypatch: pytest.MonkeyPatch,
) -> None:
	core, stuck = bench.core, bench.session
	frozen = FakePty.spawned[-1]

	def kill(_pid: int) -> None:
		frozen.output.put(None)

	monkeypatch.setattr(stp, "kill_process_tree", kill)
	for name in ("SUBMIT_WAIT_MS", "STUCK_WAIT_MS"):
		monkeypatch.setattr(typed_into, name, 0)
	monkeypatch.setattr(cut, "HUB_WAIT_MS", 0)
	stuck.started_at -= cut.SESSION_RETRY_S
	core.type("Range.")
	eventually(lambda: core.focused() is not stuck and core.focused().occupied, "another Claude Code to be told the prompt")
	replacing = core.focused()
	assert isinstance(replacing, RemoteSession)
	assert list(replacing.typist.waiting) == [told_again(["Range."])]
	replacing.close()


def test_a_turn_whose_end_no_hook_told_ends_on_the_hub_too(bench: Bench) -> None:
	bench.hook("UserPromptSubmit", prompt="Range.")
	bench.write(user("Range."), {"type": "assistant"})
	bench.session.check_rest()
	assert bench.session.busy

	bench.write(user("Range."), {"type": "assistant"}, ENDED)
	bench.session.check_rest()
	assert not bench.session.busy
	assert isinstance(bench.events()[-1].event, to_hub.Failed)


@pytest.mark.parametrize("during_a_turn", [False, True])
def test_a_text_that_starts_with_an_unknown_command_is_typed_again_as_a_prompt_once_claude_code_rests(
	bench: Bench, monkeypatch: pytest.MonkeyPatch, *, during_a_turn: bool,
) -> None:
	monkeypatch.setattr(typed_into, "COMMAND_WAIT_MS", 50)
	session, terminal = bench.session, FakePty.spawned[-1]
	terminal.show_box()
	if during_a_turn:
		bench.hook("UserPromptSubmit", prompt="Range.")
	session.send("/site is down")
	eventually(lambda: terminal.sent == ["/site is down"], "the text to be entered")
	terminal.output.put("\r\nUnknown command: /site\r\nArgs from unknown skill: is down\r\n")
	if during_a_turn:
		eventually(lambda: session.refused, "the refusal to be read")
		assert terminal.sent == ["/site is down"]
		bench.write(user("Range."), {"type": "assistant"})
		bench.hook("Stop", last_assistant_message="Rangé.")

	eventually(lambda: terminal.sent == ["/site is down", " /site is down"], "the text to be entered as a prompt")
	assert session.occupied and "Unknown" not in str(bench.told)


def test_a_compaction_is_left_to_run_though_the_transcript_tells_nothing_of_it(bench: Bench) -> None:
	bench.write(user("Range."), {"type": "assistant"}, ENDED)
	bench.hook("PreCompact", trigger="manual", custom_instructions="")
	bench.session.check_rest()
	assert bench.session.busy

