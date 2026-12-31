""" Fork and rewind of a conversation on the hub, its machine played by the test. """
# Imports
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from functools import partial

from fastapi.testclient import TestClient
from httpx2 import Response
from hub_clients import held_on_the_pc, receive_until, runner, send
from starlette.testclient import WebSocketTestSession

from clairechan.hub.store import Store
from clairechan.hub_protocol import to_runner
from clairechan.hub_protocol.branch import Branched, FileChange


# Functions
def pc_conversation(store: Store, client: TestClient) -> tuple[str, str, str, int]:
	""" The tokens, a conversation of the PC that was told twice, and the second message. """
	phone, pc, conversation = held_on_the_pc(store, client, 0.05)
	store.add_event(conversation, "prompt", {"text": "Et le pied ?"})
	store.add_event(conversation, "reply", {"text": "Fait."})
	second = [event["id"] for event in store.events(conversation) if event.get("text") == "Et le pied ?"]
	return phone, pc, conversation, second[0]


def started(phone: str, client: TestClient, method: str, path: str) -> Future[Response]:
	""" A request of the page, which waits for the machine in a thread of its own. """
	request: Callable[[], Response] = partial(client.request, method, path, headers={"Authorization": f"Bearer {phone}"})
	pool = ThreadPoolExecutor(max_workers=1)
	future = pool.submit(request)
	pool.shutdown(wait=False)
	return future


def answer(on_pc: WebSocketTestSession, **told: object) -> dict[str, object]:
	""" Answers the machine's next `branch` with `told`, giving what it was asked. """
	asked = receive_until(on_pc, "branch")
	send(on_pc, Branched(request=asked["request"], **told))  # pyright: ignore[reportArgumentType]
	return asked


def texts(store: Store, conversation: str) -> list[str]:
	return [str(event["text"]) for event in store.events(conversation) if event["kind"] in ("prompt", "reply")]


def test_a_fork_starts_a_conversation_before_the_message_and_leaves_the_first_one(store: Store, client: TestClient) -> None:
	phone, pc, conversation, second = pc_conversation(store, client)
	with runner(client, pc) as on_pc:
		asked = started(phone, client, "POST", f"/api/conversations/{conversation}/fork?event={second}&title=Le site (fork)")
		told = answer(on_pc, session="s2", exact=True)
		made = asked.result(timeout=10).json()

	assert (told["session"], told["text"], told["cut"], told["restore"]) == ("s1", "Et le pied ?", True, False)
	fork = store.conversation(made["id"])
	assert fork and (fork.title, fork.session, fork.runner) == ("Le site (fork)", "s2", "pc")
	assert texts(store, fork.id) == ["Refais le menu.", "Refait."]
	assert texts(store, conversation) == ["Refais le menu.", "Refait.", "Et le pied ?", "Fait."]
	[note] = [event for event in store.events(fork.id) if event["kind"] == "branched"]
	assert (note["from"], note["rewound"]) == (conversation, False)


def test_a_fork_with_the_machine_away_is_told_the_history(store: Store, client: TestClient) -> None:
	phone, pc, conversation, second = pc_conversation(store, client)
	path = f"/api/conversations/{conversation}/fork?event={second}&title=Fork"
	made = client.post(path, headers={"Authorization": f"Bearer {phone}"}).json()
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		user.send_json({"kind": "prompt", "conversation": made["id"], "text": "Le titre ?"})
		prompt = receive_until(on_pc, "prompt")
	assert prompt["session"] not in ("", "s1")
	assert "Refais le menu." in prompt["history"]
	assert "Et le pied ?" not in prompt["history"]


def test_a_rewind_keeps_the_whole_conversation_and_resumes_the_cut_session(store: Store, client: TestClient) -> None:
	phone, pc, conversation, second = pc_conversation(store, client)
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		path = f"/api/conversations/{conversation}/rewind?event={second}&title=Avant&files=true"
		asked = started(phone, client, "POST", path)
		told = receive_until(on_pc, "branch")
		# Sent while the machine cuts the session, it waits for the rewound one
		user.send_json({"kind": "prompt", "conversation": conversation, "text": "Le titre ?"})
		restored = [FileChange(path="D:/site/pied.html", action="restore")]
		send(on_pc, Branched(request=told["request"], session="s2", exact=True, files=restored, backup="D:/rewound/1"))
		assert asked.result(timeout=10).json()["files"] == [{"path": "D:/site/pied.html", "action": "restore"}]
		dropped = receive_until(on_pc, "prompt")
		prompt = receive_until(on_pc, "prompt")

	assert (told["cut"], told["restore"]) == (True, True)
	# The agent still on the whole session stops before the prompt that waited goes to the cut one
	assert (dropped["text"], dropped["session"]) == (to_runner.CLEAR, "s2")
	assert (prompt["text"], prompt["session"]) == ("Le titre ?", "s2")
	# Told only to a session that does not resume, it stops before the message rewound to
	assert "Refait." in prompt["history"]
	assert "Et le pied ?" not in prompt["history"]
	[kept] = [each for each in store.conversations() if each.title == "Avant"]
	assert kept.session == "s1"
	assert texts(store, kept.id) == ["Refais le menu.", "Refait.", "Et le pied ?", "Fait."]
	assert texts(store, conversation) == ["Refais le menu.", "Refait.", "Le titre ?"]
	[note] = [event for event in store.events(conversation) if event["kind"] == "branched"]
	assert (note["from"], note["rewound"], note["backup"]) == (kept.id, True, "D:/rewound/1")


def test_a_rewind_the_machine_fails_changes_nothing(store: Store, client: TestClient) -> None:
	phone, pc, conversation, second = pc_conversation(store, client)
	with runner(client, pc) as on_pc:
		asked = started(phone, client, "POST", f"/api/conversations/{conversation}/rewind?event={second}&title=Avant")
		answer(on_pc, error="No such message.")
		response = asked.result(timeout=10)
	assert (response.status_code, response.json()) == (502, {"error": "No such message."})
	assert [each.id for each in store.conversations()] == [conversation]
	assert texts(store, conversation)[-1] == "Fait."


def test_a_rewind_is_refused_during_a_turn_and_without_the_machine(store: Store, client: TestClient) -> None:
	phone, pc, conversation, second = pc_conversation(store, client)
	path = f"/api/conversations/{conversation}/rewind?event={second}"
	as_phone = {"Authorization": f"Bearer {phone}"}
	away = client.get(path, headers=as_phone)
	assert (away.status_code, away.json()) == (503, {"error": "Its machine is out of reach: rewind once back."})

	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		user.send_json({"kind": "prompt", "conversation": conversation, "text": "Le titre ?"})
		receive_until(on_pc, "prompt")
		busy = client.get(path, headers=as_phone)
	assert (busy.status_code, busy.json()) == (409, {"error": "It runs a turn: rewind once done."})


def test_only_a_message_the_user_sent_is_branched_from(store: Store, client: TestClient) -> None:
	phone, _pc, conversation, _second = pc_conversation(store, client)
	store.add_event(conversation, "prompt", {"text": "Read the report.", "origin": "app"})
	app_wrote = store.events(conversation)[-1]["id"]
	reply = next(event["id"] for event in store.events(conversation) if event["kind"] == "reply")
	for event in (app_wrote, reply, 999):
		path = f"/api/conversations/{conversation}/fork?event={event}&title=Fork"
		assert client.post(path, headers={"Authorization": f"Bearer {phone}"}).status_code == 404
	assert client.post(f"/api/conversations/{conversation}/fork?event=1&title=Fork").status_code == 401

