""" The messages the sessions send one another: as Claude Code and Codex tell them, then as the hub lists them. """
# Imports
import asyncio
import json
from concurrent.futures import Future
from pathlib import Path

import claude_hooks
import pytest
from fastapi.testclient import TestClient
from hub_clients import receive_until, runner, send as send_frame
from pc_core import fake, started_core
from PySide6.QtWidgets import QApplication
from stouputils.typing import JsonDict

from clairechan.app import spoken_conversations
from clairechan.app.hub_link.bridge import HubBridge
from clairechan.app.hub_link.link import HubLink
from clairechan.claude_code import hooks, stream
from clairechan.claude_code.progress import Progress, Prompt
from clairechan.codex import protocol
from clairechan.conversations.accounts import Account
from clairechan.engines.engine import Told
from clairechan.engines.process import Process
from clairechan.face.actions import base, find
from clairechan.hub.store import Conversation, Store
from clairechan.hub.store.session_messages import SessionMessage
from clairechan.hub_protocol import to_hub, to_runner
from clairechan.hub_protocol.session_messages import session_prompt
from clairechan.link import to_core

# Constants
LONG: str = "Le build est fini. " * 30


# Functions
def block(text: str, name: str = "Tests", address: str = "uds:tests") -> str:
	return f'<cross-session-message from="{address}" from-name="{name}" from-mode="prompting">\n{text}\n</cross-session-message>'


def around(text: str) -> str:
	return f"Another Claude session sent a message:\n{text}\n\nThis came from another Claude session, not typed by your user."


@pytest.fixture
def told(store: Store) -> Store:
	""" A store with the conversations Site and Tests, whose sessions write to each other. """
	store.save(Conversation("site", title="Site", updated=2))
	store.save(Conversation("tests", title="Tests", updated=1))
	return store


def send(store: Store, conversation: str, to: str, message: str, use: str = "t1") -> int:
	return store.add_event(conversation, "tool", {"tool": "SendMessage", "input": {"to": to, "message": message}, "use": use})


def lines(found: list[SessionMessage]) -> list[tuple[str, str, str]]:
	return [(each.sender_name, each.receiver_name, each.text) for each in found]


def test_a_sister_session_tells_the_messages_it_is_sent_during_a_turn_and_at_rest() -> None:
	peer: JsonDict = {"kind": "peer", "name": "Tests"}
	during = {"type": "attachment", "attachment": {"type": "queued_command", "prompt": block("Fini."), "origin": peer}}
	at_rest = {"type": "user", "isMeta": True, "origin": peer, "message": {"content": around(block("Et le lint."))}}
	notification = {"type": "queued_command", "prompt": "<task-notification/>", "origin": {"kind": "task-notification"}}

	rows: list[JsonDict] = [during, at_rest, {"type": "attachment", "attachment": notification}]
	assert Progress().steps(rows) == [Prompt(block("Fini.")), Prompt(block("Et le lint."))]


def test_a_headless_session_tells_the_hub_the_messages_it_is_sent_but_not_the_prompts_of_the_hub(tmp_path: Path) -> None:
	def replayed(text: str, **fields: object) -> str:
		return json.dumps({"type": "user", "isReplay": True, "message": {"role": "user", "content": text}, **fields})

	heard: list[Told] = []

	async def listener(_process: object, event: Told) -> None:
		heard.append(event)

	async def scenario() -> None:
		process = Process("c1", "", Account("perso", tmp_path), listener, [], {})
		for line in (replayed("Lance les tests."), replayed(around(block("Fini.")), origin={"kind": "peer"})):
			for message in process.parse(line):
				await process.on_message(message)

	asyncio.run(scenario())
	assert heard == [to_hub.Prompt(text=block("Fini."))]


def test_a_message_that_did_not_leave_is_a_failed_call_told_with_its_reason() -> None:
	answer = {"success": False, "message": "No agent is reachable."}
	returned = {"type": "tool_result", "tool_use_id": "t1", "content": [{"type": "text", "text": json.dumps(answer)}]}
	hooked = hooks.PostToolUse(
		session_id="s", transcript_path="", tool_name="SendMessage", tool_input={}, tool_use_id="t1", tool_response=answer,
	)
	refused = stream.Result("t1", failed=True, text="No agent is reachable.", images=[])
	assert stream.result(returned) == hooks.result_of(hooked) == refused


def test_codex_tells_the_whole_message_its_sister_session_writes_to_the_assistant() -> None:
	call = {"type": "mcpToolCall", "server": "clairechan", "tool": "tell_assistant", "arguments": {"name": "Tests", "message": LONG}}
	[tool] = protocol.item(call)
	assert isinstance(tool, to_hub.Tool) and (tool.tool, tool.input["message"]) == ("clairechan.tell_assistant", LONG)


def test_a_message_both_conversations_hold_is_listed_once_and_whole_for_each_of_them(told: Store) -> None:
	sent = send(told, "site", "Tests", LONG[:300] + "...")
	told.add_event("tests", "prompt", {"text": around(block(LONG, "Site", "uds:site"))})
	send(told, "tests", "uds:site", "Merci.")
	told.add_event("site", "prompt", {"text": "Lance les tests."})

	both = told.session_messages("site")
	assert lines(both) == [("Site", "Tests", LONG.strip()), ("Tests", "Site", "Merci.")]
	assert (both[0].event, both[0].sender, both[0].receiver) == (sent, "site", "tests")
	assert both == told.session_messages("tests") == told.session_messages()
	assert told.session_messages(after=sent) == both[1:]


def test_a_session_renamed_on_its_own_is_recognised_by_the_messages_both_histories_hold(told: Store) -> None:
	send(told, "site", "Tests de nuit", "Lance tout.")
	told.add_event("tests", "prompt", {"text": block("Lance tout.", "Refonte du site", "uds:site")})
	told.add_event("tests", "prompt", {"text": block("Et le lint.", "Refonte du site", "uds:site")})
	send(told, "site", "Tests de nuit [c4e078]", "Et la doc.")
	assert {(each.sender, each.receiver) for each in told.session_messages()} == {("site", "tests")}


def test_the_same_text_sent_to_two_sessions_goes_to_each_of_them(told: Store) -> None:
	told.save(Conversation("docs", title="Docs"))
	send(told, "site", "A session the hub does not have", "Je redémarre.", "t1")
	send(told, "site", "Tests", "Je redémarre.", "t2")
	send(told, "site", "Docs", "Je redémarre.", "t3")
	for receiver in ("docs", "tests"):
		told.add_event(receiver, "prompt", {"text": block("Je redémarre.", "Site")})
	assert [each.receiver_name for each in told.session_messages("site")] == ["A session the hub does not have", "Tests", "Docs"]


def test_a_message_that_did_not_leave_is_listed_with_its_reason_beside_the_one_that_did(told: Store) -> None:
	send(told, "site", "Tests", "Fini.", "t1")
	told.add_event("site", "result", {"use": "t1", "failed": True, "text": "No agent is reachable.", "images": []})
	send(told, "site", "Tests", "Fini.", "t2")
	told.add_event("tests", "prompt", {"text": block("Fini.", "Site")})
	assert [each.refused for each in told.session_messages()] == ["No agent is reachable.", ""]


def test_a_sister_writes_to_the_conversation_it_names_closed_or_not_and_to_none_by_default(
	app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	core, peer = started_core(tmp_path, monkeypatch)
	active = core.focused()
	for conversation, title in (("c1", "Site"), ("c2", "Twin"), ("c3", "Twin")):
		core.registry.adopt(conversation, title)

	def ask(message: to_core.Converse) -> Future[object]:
		core.on_message(message)
		answer: Future[object] = Future()
		answer.set_result(peer.sent[-1])
		return answer

	monkeypatch.setattr(base.PEER, "ask", ask)
	written = {"name": "Review", "message": "Done."}
	for to in ("Site", "c1", "ClaireChan - Site [c4e078]"):
		find("tell_assistant").run({"to": to, **written})
	assert fake(core.sessions["c1"]).sent == [session_prompt("Review", "Done.")] * 3

	# Without `to`, as a session that read the tools of an earlier version calls it
	for arguments in ({"to": "Twin"}, {"to": "Sit"}, {}):
		with pytest.raises(ValueError, match=r"Not sent.*Site \(c1\), Twin \(c3\), Twin \(c2\)"):
			find("tell_assistant").run({**arguments, **written})
	assert list(core.sessions) == [active.conversation.id, "c1"] and not fake(active).sent


def test_a_message_to_a_conversation_of_another_machine_goes_through_the_hub(
	app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	core, _peer = started_core(tmp_path, monkeypatch)
	link, sent = HubLink("token", "wss://hub.test/ws/runner", local=tmp_path), list[to_hub.Frame]()
	monkeypatch.setattr(link, "send", sent.append)
	core.hub = HubBridge(link, core)
	core.registry.adopt("c1", "Site")
	core.hub.known = {
		each: to_runner.Listed(id=each, title=title, runner="server") for each, title in (("s1", "Renaming"), ("s2", "Site"))
	}
	assert "Renaming" not in spoken_conversations.answer(core, "tell", "s1", "Done."), "the hub is out of reach"

	monkeypatch.setattr(link, "socket", object())
	assert not spoken_conversations.answer(core, "tell", "s1", "Done.")
	assert not spoken_conversations.answer(core, "tell", "Renaming", "And the docs.")
	told = [each for each in sent if isinstance(each, to_hub.Tell)]
	assert told == [to_hub.Tell(conversation="s1", text="Done."), to_hub.Tell(conversation="s1", text="And the docs.")]

	refused = spoken_conversations.answer(core, "tell", "Site", "Which one?")
	assert "2 conversations" in refused and "Site (c1), Renaming (s1), Site (s2)" in refused


def test_the_hub_gives_the_message_of_a_session_of_the_pc_and_of_no_other_machine(told: Store, client: TestClient) -> None:
	site = told.conversation("site")
	assert site
	site.runner, site.pinned = "server", True
	told.save(site)
	with runner(client, told.pair("server", "runner")) as server, runner(client, told.pair("pc", "runner")) as pc:
		send_frame(server, to_hub.Tell(conversation="site", text="Forged."))
		send_frame(pc, to_hub.Tell(conversation="gone", text="Lost."))
		send_frame(pc, to_hub.Tell(conversation="site", text=session_prompt("Tests", "Done.")))
		assert receive_until(server, "prompt")["text"] == session_prompt("Tests", "Done.")
	prompts = [event for event in told.events("site") if event["kind"] == "prompt"]
	assert [(each["text"], each["origin"]) for each in prompts] == [(session_prompt("Tests", "Done."), "child")]


def test_a_codex_sister_written_to_at_work_or_at_rest_answers_the_conversation_that_started_it(
	app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	core, _peer = started_core(tmp_path, monkeypatch)
	core.pool.accounts.append(Account("plus", tmp_path, engine="codex"))
	link = HubLink("token", "wss://hub.test/ws/runner", local=tmp_path)
	monkeypatch.setattr(link, "send", list[to_hub.Frame]().append)
	core.hub = HubBridge(link, core)
	core.registry.current().title = "Site"
	parent = core.focused()
	brief = {"name": "Review", "brief": "Check", "folder": str(tmp_path), "model": "gpt-6.3-astra"}
	core.sisters.launch_sister(parent.conversation.id, brief)
	sister = next(each for each in core.registry.conversations if each.parent)

	def answered(text: str) -> bool:
		core.on_hook(sister.id, claude_hooks.event("Stop", last_assistant_message=text))
		reported = fake(parent).sent[-1].endswith(text)
		core.on_hook(parent.conversation.id, claude_hooks.event("Stop", last_assistant_message="Read."))
		return reported

	core.on_hook(sister.id, claude_hooks.event("UserPromptSubmit", prompt="Check"))
	assert not spoken_conversations.answer(core, "tell", sister.id, "Check the tests")
	assert fake(core.sessions[sister.id]).sent == ["Check"]
	assert answered("Checked.") and fake(core.sessions[sister.id]).sent == ["Check", "Check the tests"]
	assert answered("Tests checked.")

	assert not spoken_conversations.answer(core, "tell", "Review", "Check the docs")
	assert answered("Docs checked.")
	assert not answered("What the user asked it on the hub.")


@pytest.mark.parametrize("tool", ["mcp__clairechan__tell_assistant", "clairechan.tell_assistant"])
def test_what_a_sister_session_writes_to_the_assistant_is_a_message_but_its_report_is_not(told: Store, tool: str) -> None:
	told.add_event("tests", "tool", {"tool": tool, "input": {"to": "site", "name": "Suite", "message": "Un test échoue."}})
	assert lines(told.session_messages()) == [("Tests", "Site", "Un test échoue.")]
	told.add_event("site", "prompt", {"text": session_prompt("Suite", "Un test échoue."), "origin": "child"})
	told.add_event("site", "prompt", {"text": "The sister session Suite is done.", "origin": "child"})
	assert lines(told.session_messages()) == [("Tests", "Site", "Un test échoue.")]


def test_the_messages_of_a_conversation_are_told_to_a_paired_device_only(told: Store, client: TestClient) -> None:
	send(told, "site", "Tests", "Fini.")
	address = "/api/conversations/site/messages"
	assert client.get(address).status_code == 401
	answer = client.get(address, headers={"Authorization": f"Bearer {told.pair('phone', 'client')}"})
	assert [(each["receiver"], each["text"]) for each in answer.json()] == [("tests", "Fini.")]

