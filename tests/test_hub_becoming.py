""" A sister session the user asks in words to become a conversation: by itself, or named by another session. """
# Imports
import json
import time
from collections.abc import Generator

import msgspec
import pytest
from fastapi.testclient import TestClient
from hub_clients import decoded, receive_queue, receive_until, runner, send
from starlette.testclient import WebSocketTestSession
from stouputils.typing import JsonDict

from clairechan.claude_code import Choice
from clairechan.hub import becoming
from clairechan.hub.store import Conversation, Store
from clairechan.hub.store.prompts import ONCE_MADE
from clairechan.hub_protocol import to_hub, to_runner
from clairechan.hub_protocol.handoff import MADE_CONVERSATION

# Constants
ID: str = "child-ab12"
BRIEF: JsonDict = {"kind": "prompt", "text": "Range le projet."}
TOOL: str = "mcp__maps__become_conversation"
REFUSED: to_hub.Event = to_hub.Event(conversation=ID, event=to_hub.Failed(text="It still works.", works=True))


# Functions
@pytest.fixture
def paired(store: Store, client: TestClient) -> Generator[tuple[WebSocketTestSession, WebSocketTestSession]]:
	""" A phone, and the PC that runs the sister session `ID`, called Tests. """
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		tell(on_pc, "running", BRIEF)
		receive_until(user, "conversation")
		yield user, on_pc


def tell(socket: WebSocketTestSession, state: str, *steps: JsonDict, start: int = 0, conversation: str = ID) -> None:
	send(socket, to_hub.Child(
		conversation=conversation, title="Tests", state=state, session="s1", cwd="D:/dev", start=start, events=list(steps),
	))


def asks(*, work_remains: bool = False, session: str = "", ago: float = 0) -> JsonDict:
	""" The step of a call of the tool. """
	return {"kind": "tool", "tool": TOOL, "input": {"work_remains": work_remains, "session": session}, "at": time.time() - ago}


def called(socket: WebSocketTestSession, session: str = "", *, work_remains: bool = False) -> tuple[str, bool]:
	""" What the tool answers a session of the machine, and whether it failed. """
	arguments = {"name": "become_conversation", "arguments": {"session": session, "work_remains": work_remains}}
	request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": arguments}
	send(socket, to_hub.Mcp(call="c", request=msgspec.Raw(json.dumps(request).encode())))
	answer = decoded(receive_until(socket, "mcp_answer"))
	assert isinstance(answer, to_runner.McpAnswer)
	result = json.loads(bytes(answer.answer))["result"]
	return result["content"][0]["text"], result["isError"]


def kinds(store: Store) -> list[str]:
	return [event["kind"] for event in store.events(ID)]


def test_a_sister_session_that_asks_becomes_a_conversation_after_its_turn_and_goes_on_before_what_was_sent_meanwhile(
	store: Store, paired: tuple[WebSocketTestSession, WebSocketTestSession],
) -> None:
	user, on_pc = paired
	answer, failed = called(on_pc, work_remains=True)
	assert becoming.GOES_ON in answer and not failed
	tell(on_pc, "running", asks(work_remains=True), start=1)
	tell(on_pc, "done", {"kind": "reply", "text": "Je change."}, start=2)
	# Asked once its turn is over, not while it runs
	assert receive_until(on_pc, "promote")["conversation"] == ID
	assert kinds(store) == ["prompt", "tool", "reply"]

	user.send_json({"kind": "prompt", "conversation": ID, "text": "Et le Bureau ?", "images": []})
	assert [item["state"] for item in receive_queue(user, "Et le Bureau ?")] == ["waiting"]
	send(on_pc, to_hub.Adopt(conversation=ID, title="Tests", runs=Choice("claude-opus-5-5", "low", autocompact=400_000)))
	while (shown := receive_until(user, "conversation"))["child"]:
		pass
	assert [shown[key] for key in ("title", "model", "effort", "autocompact")] == ["Tests", "claude-opus-5-5", "low", 400_000]

	sent = [receive_until(on_pc, "prompt")]
	send(on_pc, to_hub.Event(conversation=ID, event=to_hub.Reply(text="Triés.")))
	sent.append(receive_until(on_pc, "prompt"))
	assert [each["text"] for each in sent] == [MADE_CONVERSATION, "Et le Bureau ?"]
	assert [sent[0][key] for key in ("session", "model", "autocompact")] == ["s1", "claude-opus-5-5", 400_000]
	assert [event.get("origin") for event in store.events(ID) if event["kind"] == "prompt"] == [None, "made", None]


def test_a_sister_session_whose_command_still_runs_is_asked_again_and_takes_its_messages_until_then(
	store: Store, paired: tuple[WebSocketTestSession, WebSocketTestSession], monkeypatch: pytest.MonkeyPatch,
) -> None:
	# Only the end of a turn asks again before
	monkeypatch.setattr(becoming, "RETRY_S", (3600.0,))
	user, on_pc = paired
	tell(on_pc, "running", asks(), start=1)
	tell(on_pc, "done", start=2)
	receive_until(on_pc, "promote")
	user.send_json({"kind": "prompt", "conversation": ID, "text": "Où en es-tu ?", "images": []})
	receive_queue(user, "Où en es-tu ?")
	send(on_pc, REFUSED)
	assert receive_until(on_pc, "child_prompt")["text"] == "Où en es-tu ?"

	typed: JsonDict = {"kind": "prompt", "text": "Où en es-tu ?", "at": time.time()}
	tell(on_pc, "running", typed, start=2)
	tell(on_pc, "done", {"kind": "reply", "text": "La commande est finie."}, start=3)
	assert receive_until(on_pc, "promote")["conversation"] == ID
	send(on_pc, to_hub.Adopt(conversation=ID, title="Tests"))
	while receive_until(user, "conversation")["child"]:
		pass
	# Nothing was left: it starts no turn, and what its machine answered meanwhile is not shown
	assert kinds(store) == ["prompt", "tool", "prompt", "reply"] and not store.prompts(ID)


def test_a_sister_session_that_cannot_change_says_why_once_and_is_not_asked_again(
	store: Store, paired: tuple[WebSocketTestSession, WebSocketTestSession],
) -> None:
	user, on_pc = paired
	tell(on_pc, "running", asks(work_remains=True), start=1)
	tell(on_pc, "done", start=2)
	receive_until(on_pc, "promote")
	send(on_pc, to_hub.Event(conversation=ID, event=to_hub.Failed(text="It did not stop.")))
	assert receive_until(user, "event", "failed")["text"] == "It did not stop."
	assert called(on_pc)[1] is False and not store.prompts(ID, ONCE_MADE)


def test_an_older_call_told_again_and_one_that_names_another_session_ask_nothing_of_their_own(
	store: Store, paired: tuple[WebSocketTestSession, WebSocketTestSession],
) -> None:
	_user, on_pc = paired
	tell(on_pc, "running", asks(ago=becoming.CALLED_S + 1), asks(session="Another"), start=1)
	assert called(on_pc)[1] is False and not store.prompts(ID, ONCE_MADE)


def test_a_session_transforms_the_sister_session_the_user_names(
	store: Store, paired: tuple[WebSocketTestSession, WebSocketTestSession],
) -> None:
	_user, on_pc = paired
	store.save(Conversation("c1", title="Le site", runner="pc"))
	answer, failed = called(on_pc, session="tests")
	assert answer.startswith("Tests becomes a conversation by itself once its turn") and not failed
	tell(on_pc, "done", start=1)
	assert receive_until(on_pc, "promote")["conversation"] == ID

	assert called(on_pc, session="Le site") == ("Failed: ValueError Le site is a conversation already.", True)
	answer, failed = called(on_pc, session="Test")
	assert failed and answer.endswith(f"\nTests [{ID}], done, on pc")
	tell(on_pc, "done", BRIEF, conversation="child-cd34")
	answer, failed = called(on_pc, session="Tests")
	assert failed and answer.startswith("Failed: ValueError Several") and "[child-cd34]" in answer
	assert called(on_pc, session="cd34") == ("Tests becomes a conversation now, in some seconds.", False)


def test_a_codex_sister_session_that_asks_becomes_a_conversation_after_its_turn(
	store: Store, paired: tuple[WebSocketTestSession, WebSocketTestSession],
) -> None:
	_user, on_pc = paired
	store.save(Conversation("codex-1", title="Revue", runner="pc", session="th1", account="plus"))
	on_pc.send_json({"kind": "accounts", "names": ["pro", "plus"], "models": {"plus": ["gpt-6.3-astra"]}})
	asked = to_hub.Tool(tool="maps.become_conversation", input={"work_remains": True})
	for event in (to_hub.Prompt(text="Relis."), asked, to_hub.Reply(text="Je change.")):
		send(on_pc, to_hub.Event(conversation="codex-1", event=event))
	assert receive_until(on_pc, "promote")["conversation"] == "codex-1"
	assert [event["kind"] for event in store.events("codex-1")] == ["prompt", "tool", "reply"]

	send(on_pc, to_hub.Adopt(conversation="codex-1", title="Revue"))
	assert receive_until(on_pc, "prompt")["text"] == MADE_CONVERSATION

