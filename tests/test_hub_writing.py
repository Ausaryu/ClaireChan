""" The texts being written: what the hub asks of the machines, and what it tells the clients that show their conversation. """
# Imports
from claude_hooks import payload
from fastapi.testclient import TestClient
from hub_clients import receive_until, runner
from starlette.testclient import WebSocketTestSession
from stouputils.typing import JsonDict

from clairechan.hub.store import Store


# Functions
def tell(machine: WebSocketTestSession, conversation: str, kind: str, **fields: object) -> None:
	machine.send_json({"kind": "event", "conversation": conversation, "event": {"kind": kind, **fields}})


def shown(client: WebSocketTestSession) -> tuple[str, bool]:
	""" What the next `writing` message tells a client, and whether it adds to the text it has. """
	message = receive_until(client, "writing")
	return message["text"], message["more"]


def followed(machine: WebSocketTestSession) -> list[str]:
	return receive_until(machine, "followed")["conversations"]


def test_a_text_reaches_the_clients_that_show_it_as_it_is_written_and_only_whole_the_history(store: Store, client: TestClient) -> None:
	phone, tablet, pc = store.pair("phone", "client"), store.pair("tablet", "client"), store.pair("pc", "runner")
	with (
		client.websocket_connect(f"/ws/client?token={phone}") as user, client.websocket_connect(f"/ws/client?token={tablet}") as other,
		runner(client, pc) as on_pc,
	):
		on_pc.send_json({"kind": "adopt", "conversation": "c1", "title": "Le menu"})
		tell(on_pc, "c1", "prompt", text="Explique le menu.")
		receive_until(user, "event", "prompt")
		user.send_json({"kind": "follow", "conversation": "c1"})
		assert followed(on_pc) == ["c1"]
		assert shown(user) == ("", False)
		tell(on_pc, "c1", "writing", text="Il tient")
		assert shown(user) == ("Il tient", False)
		tell(on_pc, "c1", "writing", text=" en trois", start=8)
		assert shown(user) == (" en trois", True)

		# Opened in the middle of the text, another device is told all of it, then both what follows
		other.send_json({"kind": "follow", "conversation": "c1"})
		assert shown(other) == ("Il tient en trois", False)
		tell(on_pc, "c1", "writing", text=" parties.", start=17)
		assert shown(user) == shown(other) == (" parties.", True)

		tell(on_pc, "c1", "said", text="Il tient en trois parties.")
		said = receive_until(user, "event", "said")
		assert (said["text"], said["writing"]) == ("Il tient en trois parties.", "")
		tell(on_pc, "c1", "reply", text="Il tient en trois parties.")
		assert "writing" not in receive_until(user, "event", "reply")
	assert [event["kind"] for event in store.events("c1")] == ["prompt", "said", "reply"]
	assert "writing" not in store.events("c1")[1]


def test_a_machine_is_asked_only_for_what_the_clients_show(store: Store, client: TestClient) -> None:
	phone, tablet, pc = store.pair("phone", "client"), store.pair("tablet", "client"), store.pair("pc", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		user.send_json({"kind": "follow", "conversation": "c1"})
		assert followed(on_pc) == ["c1"]
		with client.websocket_connect(f"/ws/client?token={tablet}") as other:
			other.send_json({"kind": "follow", "conversation": "c1"})
			other.send_json({"kind": "follow", "conversation": "c2"})
			assert followed(on_pc) == ["c1", "c2"]
		assert followed(on_pc) == ["c1"]
		user.send_json({"kind": "follow", "conversation": ""})
		assert followed(on_pc) == []


def test_a_machine_that_comes_back_tells_again_what_it_writes(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user:
		with runner(client, pc) as on_pc:
			on_pc.send_json({"kind": "adopt", "conversation": "c1", "title": "Le menu"})
			tell(on_pc, "c1", "prompt", text="Explique le menu.")
			receive_until(user, "event", "prompt")
			user.send_json({"kind": "follow", "conversation": "c1"})
			tell(on_pc, "c1", "writing", text="Il tient en")
			while shown(user)[0] != "Il tient en":
				pass
		with runner(client, pc) as on_pc:
			assert followed(on_pc) == ["c1"]
			assert shown(user) == ("", False)
			tell(on_pc, "c1", "writing", text="Il tient en trois")
			assert shown(user) == ("Il tient en trois", False)


def test_a_sister_sessions_text_stays_until_its_step_comes_though_the_next_one_began(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	child: JsonDict = {"kind": "child", "conversation": "child-ab12", "title": "Tests", "state": "running", "session": "s1"}
	brief, said = {"kind": "prompt", "text": "Lance les tests."}, {"kind": "said", "text": "Je lance."}
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		on_pc.send_json({**child, "start": 0, "events": [brief]})
		receive_until(user, "event", "prompt")
		user.send_json({"kind": "follow", "conversation": "child-ab12"})
		assert shown(user) == ("", False)
		tell(on_pc, "child-ab12", "writing", text="Je lance.")
		assert shown(user) == ("Je lance.", False)
		tell(on_pc, "child-ab12", "writing", text="Ils pas")
		assert shown(user) == ("\n\nIls pas", True)

		on_pc.send_json({**child, "start": 1, "events": [said]})
		assert receive_until(user, "event", "said")["writing"] == "Ils pas"
		on_pc.send_json({**child, "state": "done", "start": 2, "events": [{"kind": "reply", "text": "Ils passent."}]})
		assert receive_until(user, "event", "reply")["writing"] == ""


def test_a_terminal_sessions_text_shows_as_it_is_written_and_a_piece_that_comes_after_its_turn_does_not(
	store: Store, client: TestClient,
) -> None:
	phone, headers = store.pair("phone", "client"), {"Authorization": f"Bearer {store.pair('pc-terminal', 'terminal')}"}

	def post(name: str, **fields: object) -> None:
		client.post("/api/hook", json=payload(name, session_id="s9", **fields), headers=headers)

	def piece(message: str, index: int, delta: str, *, final: bool = False) -> None:
		post("MessageDisplay", message_id=message, index=index, delta=delta, final=final)

	with client.websocket_connect(f"/ws/client?token={phone}") as user:
		post("UserPromptSubmit", prompt="Corrige le menu.")
		receive_until(user, "event", "prompt")
		user.send_json({"kind": "follow", "conversation": "s9"})
		assert shown(user) == ("", False)
		piece("m1", 0, "Je lis.\n")
		assert shown(user) == ("Je lis.", False)
		# Posted side by side, the pieces may come in the wrong order
		piece("m1", 2, "Fait.", final=True)
		piece("m1", 1, "Je corrige.\n")
		assert receive_until(user, "event", "said")["text"] == "Je lis.\nJe corrige.\nFait."

		piece("m2", 0, "Corrigé")
		assert shown(user) == ("Corrigé", False)
		post("Stop", last_assistant_message="Corrigé.")
		assert receive_until(user, "event", "reply")["writing"] == ""
		piece("m2", 1, ".", final=True)

		# Interrupted in the terminal, a turn posts nothing more
		post("UserPromptSubmit", prompt="Et la carte ?")
		piece("m3", 0, "Je cherche la")
		assert shown(user) == ("Je cherche la", False)
		post("UserPromptSubmit", prompt="Laisse.")
		assert receive_until(user, "event", "said")["writing"] == ""
	told = [(event["kind"], event["text"]) for event in store.events("s9")]
	assert told[1:] == [
		("said", "Je lis.\nJe corrige.\nFait."), ("reply", "Corrigé."), ("prompt", "Et la carte ?"),
		("said", "Je cherche la"), ("prompt", "Laisse."),
	]

