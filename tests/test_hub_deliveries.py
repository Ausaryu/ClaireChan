""" A prompt of a client reaches its session once, whatever breaks between the two: the hub's side of it. """
# Imports
import base64
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from pathlib import Path

import msgspec
import pytest
from fastapi.testclient import TestClient
from hub_clients import ears, receive_queue, receive_until, runner, send
from starlette.testclient import WebSocketTestSession
from stouputils.typing import JsonDict

from clairechan.hub import deliveries, resume
from clairechan.hub.server import create_app
from clairechan.hub.store import Conversation, Store
from clairechan.hub.store.prompts import DONE
from clairechan.hub_protocol import SUBPROTOCOL, receipts, to_hub
from clairechan.hub_protocol.events import asked_of
from clairechan.hub_protocol.handoff import told_again
from clairechan.hub_protocol.receipts import Taken, Untaken

# Constants
CHILD: JsonDict = {"kind": "child", "conversation": "child-ab12", "title": "Tests", "state": "running", "session": "s1"}


# Functions
@contextmanager
def machine(client: TestClient, token: str, has: Sequence[str] = (), cut: Sequence[str] = ()) -> Generator[WebSocketTestSession]:
	""" A runner that gives receipts, with the prompts it `has` as it connects and those an agent left `cut`. """
	headers = {"Authorization": f"Bearer {token}", receipts.HEADER: "1"}
	with client.websocket_connect("/ws/runner", headers=headers, subprotocols=[SUBPROTOCOL]) as socket:
		send(socket, Taken(prompts=list(has), cut=list(cut)))
		yield socket


@pytest.fixture
def paired(store: Store) -> tuple[str, str]:
	""" The address a phone connects to and the token of the PC, which holds the conversation `c1`. """
	store.save(Conversation(id="c1", title="Le site", runner="pc", session="s1"))
	return f"/ws/client?token={store.pair('phone', 'client')}", store.pair("pc", "runner")


@pytest.fixture
def impatient(monkeypatch: pytest.MonkeyPatch) -> None:
	""" Set before the hub starts, so its first wait is as short as the next ones. """
	monkeypatch.setattr(resume, "POLL_S", 0.01)
	monkeypatch.setattr(deliveries, "RETRY_S", (0.05,))
	monkeypatch.setattr(deliveries, "STOP_S", 0.05)


def prompts_told(store: Store, conversation: str = "c1") -> list[str]:
	return [event["text"] for event in store.events(conversation) if event["kind"] == "prompt"]


def test_a_page_is_told_the_hub_has_its_prompt_and_may_send_it_again_without_it_going_twice(
	store: Store, client: TestClient, paired: tuple[str, str],
) -> None:
	phone, pc = paired
	written = {"kind": "prompt", "conversation": "", "text": "Range le projet.", "id": "p1", "runner": "pc"}
	with machine(client, pc) as on_pc:
		with client.websocket_connect(phone) as user:
			user.send_json(written)
			received = receive_until(user, "received")
			assert receive_until(on_pc, "prompt")["id"] == "p1"
		# The page that missed the answer sends it again once it is back
		with client.websocket_connect(phone) as user:
			user.send_json(written)
			assert receive_until(user, "received") == received
			user.send_json(written | {"text": "Et le Bureau.", "id": "p2"})
			assert receive_until(on_pc, "prompt")["id"] == "p2"
			assert prompts_told(store, received["conversation"]) == ["Range le projet."]


def test_what_waits_outlives_the_hub_with_its_pictures(store: Store, paired: tuple[str, str], tmp_path: Path) -> None:
	phone, pc = paired
	picture = {"type": "image/png", "data": base64.b64encode(b"\x89PNG fake").decode()}

	def started() -> TestClient:
		return TestClient(create_app(store, ["127.0.0.0/8"], ears, machines=tmp_path / "machines.toml"), client=("127.0.0.1", 50000))

	with started() as client, client.websocket_connect(phone) as user:
		user.send_json({"kind": "prompt", "conversation": "c1", "text": "Regarde.", "id": "p1", "images": [picture]})
		receive_queue(user, "Regarde.")
	with started() as client, client.websocket_connect(phone) as user:
		(waiting,) = user.receive_json()["queues"]["c1"]
		assert (waiting["prompt"], waiting["state"], len(waiting["images"])) == ("p1", "waiting", 1)
		with machine(client, pc) as on_pc:
			sent = receive_until(on_pc, "prompt")
			assert (sent["text"], sent["images"]) == ("Regarde.", [picture])


@pytest.mark.parametrize(("has", "sent_again"), [([], True), (["p1"], False)])
def test_a_prompt_cut_off_from_its_receipt_leaves_again_only_if_the_machine_lacks_it(
	store: Store, client: TestClient, paired: tuple[str, str], has: list[str], *, sent_again: bool,
) -> None:
	phone, pc = paired
	with client.websocket_connect(phone) as user:
		with machine(client, pc) as on_pc:
			user.send_json({"kind": "prompt", "conversation": "c1", "text": "Range.", "id": "p1"})
			receive_until(on_pc, "prompt")
		receive_queue(user, "Range.")
		assert prompts_told(store) == []

		with machine(client, pc, has) as on_pc:
			receive_queue(user)
			user.send_json({"kind": "prompt", "conversation": "c1", "text": "Et le lint.", "id": "p2"})
			send(on_pc, to_hub.Event(conversation="c1", event=to_hub.Said(text="Je range.")))
			ids = [receive_until(on_pc, "prompt")["id"]]
			if sent_again:
				ids.append(receive_until(on_pc, "prompt")["id"])
			assert prompts_told(store) == ["Range.", "Et le lint."]
	assert ids == (["p1", "p2"] if sent_again else ["p2"])


@pytest.mark.usefixtures("impatient")
def test_a_prompt_its_machine_could_not_give_says_why_and_leaves_again(
	store: Store, client: TestClient, paired: tuple[str, str],
) -> None:
	phone, pc = paired
	with client.websocket_connect(phone) as user, machine(client, pc) as on_pc:
		user.send_json({"kind": "prompt", "conversation": "c1", "text": "Range.", "id": "p1"})
		receive_until(on_pc, "prompt")
		send(on_pc, Untaken(prompt="p1", text="Its folder is gone."))
		while [(item["state"], item["why"]) for item in receive_queue(user, "Range.")] != [("waiting", "Its folder is gone.")]:
			pass
		assert receive_until(on_pc, "prompt")["id"] == "p1"
		send(on_pc, Taken(prompts=["p1"]))
		receive_queue(user)
	assert prompts_told(store) == ["Range."]


def test_a_prompt_whose_agent_stopped_before_answering_is_told_again_once(client: TestClient, paired: tuple[str, str]) -> None:
	phone, pc = paired
	with client.websocket_connect(phone) as user:
		with machine(client, pc) as on_pc:
			user.send_json({"kind": "prompt", "conversation": "c1", "text": "Range.", "id": "p1"})
			receive_until(on_pc, "prompt")
			send(on_pc, Taken(prompts=["p1"]))
			receive_queue(user)
		with machine(client, pc, cut=["p1"]) as on_pc:
			again = receive_until(on_pc, "prompt")
			assert (again["id"], again["text"]) == ("p1", told_again(["Range."]))
			send(on_pc, Taken(prompts=["p1"]))
			send(on_pc, Taken(cut=["p1"]))
			send(on_pc, to_hub.Event(conversation="c1", event=to_hub.Died()))
			user.send_json({"kind": "prompt", "conversation": "c1", "text": "Et le lint.", "id": "p2"})
			assert receive_until(on_pc, "prompt")["id"] == "p2"


@pytest.mark.usefixtures("impatient")
def test_a_prompt_cut_again_and_again_waits_for_the_user_to_send_it(
	store: Store, client: TestClient, paired: tuple[str, str],
) -> None:
	phone, pc = paired
	with client.websocket_connect(phone) as user, machine(client, pc) as on_pc:
		user.send_json({"kind": "prompt", "conversation": "c1", "text": "Range.", "id": "p1"})
		for _ in range(2):
			assert receive_until(on_pc, "prompt")["id"] == "p1"
			send(on_pc, Taken(prompts=["p1"]))
			send(on_pc, Taken(cut=["p1"]))
			send(on_pc, to_hub.Event(conversation="c1", event=to_hub.Died()))
		while [item["state"] for item in receive_queue(user, "Range.")] != ["paused"]:
			pass
		user.send_json({"kind": "send_now", "conversation": "c1"})
		assert receive_until(on_pc, "prompt")["id"] == "p1"
		send(on_pc, Taken(done=["p1"]))
		receive_queue(user)
	assert prompts_told(store)[-1] == told_again(["Range."])


def test_a_machine_that_comes_back_before_its_dead_connection_closed_holds_nothing_back(
	client: TestClient, paired: tuple[str, str],
) -> None:
	phone, pc = paired
	with client.websocket_connect(phone) as user, machine(client, pc) as dead:
		user.send_json({"kind": "prompt", "conversation": "c1", "text": "Range.", "id": "p1"})
		receive_until(dead, "prompt")
		send(dead, Taken(prompts=["p1"]))
		receive_queue(user)
		# Its app started again meanwhile, and lost the turn
		with machine(client, pc) as on_pc:
			assert receive_until(on_pc, "prompt")["id"] == "p1"
		# Its machine left before it took the prompt, which waits again
		receive_queue(user, "Range.")


@pytest.mark.parametrize("receipt_first", [True, False])
def test_a_prompt_a_turn_ends_without_reading_keeps_the_conversation_at_work_until_the_next_turn_answers_it(
	store: Store, client: TestClient, paired: tuple[str, str], *, receipt_first: bool,
) -> None:
	phone, pc = paired
	with client.websocket_connect(phone) as user, machine(client, pc) as on_pc:
		for number in (1, 2):
			user.send_json({"kind": "prompt", "conversation": "c1", "text": f"Tâche {number}.", "id": f"p{number}"})
			# The second one joins the turn at this step
			send(on_pc, to_hub.Event(conversation="c1", event=to_hub.Said(text="Je regarde.")))
			receive_until(on_pc, "prompt")
			send(on_pc, Taken(prompts=[f"p{number}"]))

		# A clear is refused while a turn runs
		for number, refused in ((1, True), (2, False)):
			if receipt_first:
				send(on_pc, Taken(done=[f"p{number}"]))
			send(on_pc, to_hub.Event(conversation="c1", event=to_hub.Reply(text=f"Fini {number}.")))
			receive_until(user, "event", "reply")
			if not receipt_first:
				send(on_pc, Taken(done=[f"p{number}"]))
				receive_until(user, "queue")
			user.send_json({"kind": "prompt", "conversation": "c1", "text": "/clear"})
			receive_until(user, "error") if refused else receive_until(user, "event", "cleared")
	assert store.prompts() == []


def test_a_conversation_moved_from_a_machine_that_went_away_mid_turn_has_its_prompt_answered_elsewhere(
	store: Store, client: TestClient, paired: tuple[str, str],
) -> None:
	phone, pc = paired
	with client.websocket_connect(phone) as user, machine(client, store.pair("wsl", "runner")) as on_wsl:
		with machine(client, pc) as on_pc:
			user.send_json({"kind": "prompt", "conversation": "c1", "text": "Range.", "id": "p1"})
			receive_until(on_pc, "prompt")
			send(on_pc, Taken(prompts=["p1"]))
			receive_until(user, "queue")
		receive_until(user, "runners")
		user.send_json({"kind": "move", "conversation": "c1", "runner": "wsl"})
		assert receive_until(on_wsl, "prompt")["text"].endswith(told_again(["Range."]))


def test_the_prompts_of_a_sister_session_are_typed_one_by_one_and_shown_until_they_are_among_its_steps(
	store: Store, client: TestClient, paired: tuple[str, str],
) -> None:
	phone, pc = paired
	with client.websocket_connect(phone) as user, machine(client, pc) as on_pc:
		on_pc.send_json(CHILD | {"start": 0, "events": [{"kind": "prompt", "text": "Lance les tests."}]})
		receive_until(user, "conversation")
		for number, text in enumerate(("Et le lint.", "Puis range.")):
			user.send_json({"kind": "prompt", "conversation": "child-ab12", "text": text, "id": f"p{number}"})
		assert receive_until(on_pc, "child_prompt")["id"] == "p0"
		assert [item["state"] for item in receive_queue(user, "Et le lint.", "Puis range.")] == ["sent", "waiting"]

		# Its terminal takes no text while it shows a request: what was refused goes as soon as that is answered
		asked = msgspec.to_builtins(asked_of("r1", "Bash", {"command": "ls"}))
		on_pc.send_json(CHILD | {"start": 1, "events": [], "asked": [asked]})
		receive_until(user, "event", "asked")
		send(on_pc, Untaken(prompt="p0", text="It waits for an answer."))
		while [item["why"] for item in receive_queue(user, "Et le lint.", "Puis range.")] != ["It waits for an answer.", ""]:
			pass
		on_pc.send_json(CHILD | {"start": 1, "events": [], "asked": []})
		assert receive_until(on_pc, "child_prompt")["id"] == "p0"

		send(on_pc, Taken(prompts=["p0"]))
		assert receive_until(on_pc, "child_prompt")["id"] == "p1"
		on_pc.send_json(CHILD | {"start": 1, "events": [{"kind": "prompt", "text": "Et le lint."}]})
		assert [item["state"] for item in receive_queue(user, "Puis range.")] == ["sent"]
		# Its step may be read before the receipt comes
		on_pc.send_json(CHILD | {"start": 2, "events": [{"kind": "prompt", "text": "Puis range."}]})
		receive_queue(user)
	assert prompts_told(store, "child-ab12") == ["Lance les tests.", "Et le lint.", "Puis range."]
	assert store.prompts() == []


def test_a_turn_stopped_on_the_phone_reaches_its_runner_and_leaves_what_waited_for_the_user_to_send(
	store: Store, client: TestClient,
) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		user.send_json({"kind": "prompt", "conversation": "", "text": "Range le projet."})
		conversation = receive_until(on_pc, "prompt")["conversation"]
		user.send_json({"kind": "prompt", "conversation": conversation, "text": "Puis lance les tests."})
		receive_queue(user, "Puis lance les tests.")
		user.send_json({"kind": "stop", "conversation": conversation})
		assert [item["state"] for item in receive_queue(user, "Puis lance les tests.")] == ["paused"]
		assert receive_until(on_pc, "stop") == {"kind": "stop", "conversation": conversation}

		# What the user writes next goes, and what they left behind does not follow it
		on_pc.send_json({"kind": "event", "conversation": conversation, "event": {"kind": "failed", "text": "Stopped."}})
		receive_until(user, "event", "failed")
		user.send_json({"kind": "prompt", "conversation": conversation, "text": "Plutôt le lint."})
		assert receive_until(on_pc, "prompt")["text"] == "Plutôt le lint."
		on_pc.send_json({"kind": "event", "conversation": conversation, "event": {"kind": "reply", "text": "Propre."}})
		receive_until(user, "event", "reply")
		user.send_json({"kind": "send_now", "conversation": conversation})
		assert receive_until(on_pc, "prompt")["text"] == "Puis lance les tests."


def test_send_now_interrupts_the_turn_and_everything_that_waited_for_it_follows(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		user.send_json({"kind": "prompt", "conversation": "", "text": "Range le projet."})
		conversation = receive_until(on_pc, "prompt")["conversation"]
		# One said to the PC, which drops it as it stops, and one sent from the phone
		on_pc.send_json({"kind": "event", "conversation": conversation, "event": {"kind": "waiting", "text": "Sans push.", "key": 1}})
		receive_queue(user, "Sans push.")
		user.send_json({"kind": "prompt", "conversation": conversation, "text": "Et lance les tests."})
		receive_queue(user, "Sans push.", "Et lance les tests.")

		user.send_json({"kind": "send_now", "conversation": conversation})
		assert receive_until(on_pc, "stop") == {"kind": "stop", "conversation": conversation}
		# A step the turn tells before it stops takes nothing
		on_pc.send_json({"kind": "event", "conversation": conversation, "event": {"kind": "said", "text": "Je range."}})
		on_pc.send_json({"kind": "event", "conversation": conversation, "event": {"kind": "failed", "text": "stopped"}})
		told: list[str] = []
		while (message := user.receive_json())["kind"] != "queue" or message["items"]:
			told.append(message.get("event", {}).get("kind", ""))
		assert "failed" in told
		assert [receive_until(on_pc, "prompt")["text"] for _ in range(2)] == ["Sans push.", "Et lance les tests."]


def test_a_prompt_the_pc_holds_though_nothing_runs_is_let_go_there_before_the_hub_sends_it(
	client: TestClient, paired: tuple[str, str],
) -> None:
	phone, pc = paired
	with client.websocket_connect(phone) as user, machine(client, pc) as on_pc:
		on_pc.send_json({"kind": "event", "conversation": "c1", "event": {"kind": "waiting", "text": "Range.", "key": 1}})
		receive_queue(user, "Range.")
		user.send_json({"kind": "send_now", "conversation": "c1"})
		assert receive_until(on_pc, "unqueue") == {"kind": "unqueue", "conversation": "c1", "key": 1}
		assert receive_until(on_pc, "prompt")["text"] == "Range."


@pytest.mark.usefixtures("impatient")
def test_send_now_does_not_wait_for_ever_for_a_turn_that_never_says_it_ended(client: TestClient, paired: tuple[str, str]) -> None:
	phone, pc = paired
	with client.websocket_connect(phone) as user, machine(client, pc) as on_pc:
		user.send_json({"kind": "prompt", "conversation": "c1", "text": "Range.", "id": "p1"})
		receive_until(on_pc, "prompt")
		user.send_json({"kind": "prompt", "conversation": "c1", "text": "Et le lint.", "id": "p2"})
		receive_queue(user, "Et le lint.")
		user.send_json({"kind": "send_now", "conversation": "c1"})
		receive_until(on_pc, "stop")
		assert receive_until(on_pc, "prompt")["id"] == "p2"


def test_a_prompt_with_no_runner_connected_waits_for_the_first_one(store: Store, client: TestClient) -> None:
	phone, server = store.pair("phone", "client"), store.pair("server", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user:
		user.send_json({"kind": "prompt", "conversation": "", "text": "Bonjour"})
		receive_queue(user, "Bonjour")
		with runner(client, server) as on_server:
			assert receive_until(on_server, "prompt")["text"] == "Bonjour"
			receive_queue(user)


def test_a_prompt_that_was_cancelled_leaves_neither_its_picture_nor_a_way_back(
	store: Store, client: TestClient, paired: tuple[str, str],
) -> None:
	phone, pc = paired
	picture = {"type": "image/png", "data": base64.b64encode(b"\x89PNG fake").decode()}
	written = {"kind": "prompt", "conversation": "c1", "text": "Oublie.", "id": "p1", "images": [picture]}
	with client.websocket_connect(phone) as user:
		user.send_json(written)
		(waiting,) = receive_queue(user, "Oublie.")
		assert store.image(waiting["images"][0])
		user.send_json({"kind": "unqueue", "conversation": "c1", "id": waiting["id"]})
		receive_queue(user)
		assert store.image(waiting["images"][0]) is None
		user.send_json(written)
		assert receive_until(user, "received")["conversation"] == "c1"
		with machine(client, pc) as on_pc:
			user.send_json({"kind": "prompt", "conversation": "c1", "text": "Range.", "id": "p2"})
			assert receive_until(on_pc, "prompt")["id"] == "p2"
	cancelled = store.prompt("p1")
	assert cancelled
	assert cancelled.state == DONE

