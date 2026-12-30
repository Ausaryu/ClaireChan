""" What waits for the user, what they are told of the accounts, and the conversations that go on once a limit resets. """
# Imports
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from hub_clients import receive_until, runner
from starlette.testclient import WebSocketTestSession
from stouputils.typing import JsonDict

from clairechan.hub import resume
from clairechan.hub.overview import Glance
from clairechan.hub.server import Hub
from clairechan.hub.store import Conversation, Store

# Constants
ASKED: JsonDict = {"kind": "asked", "request": "r1", "tool": "Bash", "input": {"command": "ls"}}


# Functions
def said(machine: WebSocketTestSession, event: JsonDict) -> None:
	machine.send_json({"kind": "event", "conversation": "c1", "event": event})


def hub_of(client: TestClient) -> Hub:
	assert isinstance(client.app, FastAPI)
	hub = client.app.state.hub
	assert isinstance(hub, Hub)
	return hub


def awaiting(user: WebSocketTestSession) -> dict[str, str]:
	return {name: waiting["why"] for name, waiting in receive_until(user, "overview").get("awaiting", {}).items()}


def test_a_conversation_waits_for_the_user_until_they_answer_or_read_it(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	store.save(Conversation(id="c1", title="Menu", runner="pc", session="s1"))
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as machine:
		said(machine, ASKED)
		assert awaiting(user) == {"c1": "asked"}
		# Read, it still waits for its answer
		user.send_json({"kind": "seen", "conversation": "c1"})
		said(machine, {"kind": "expired", "request": "r1"})
		assert awaiting(user) == {}
		said(machine, {"kind": "reply", "text": "Fait."})
		assert awaiting(user) == {"c1": "reply"}
		assert Glance(hub_of(client)).awaiting.keys() == {"c1"}, "kept through a restart of the hub"
		user.send_json({"kind": "seen", "conversation": "c1"})
		assert awaiting(user) == {}
		said(machine, {"kind": "failed", "text": "Oops."})
		assert awaiting(user) == {"c1": "failed"}
		user.send_json({"kind": "delete", "conversation": "c1"})
		assert awaiting(user) == {}


@pytest.mark.parametrize("on", [True, False])
def test_a_conversation_goes_on_by_itself_after_a_limit_only_when_the_user_chose_so(
	store: Store, client: TestClient, *, on: bool,
) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	store.save(Conversation(id="c1", title="Menu", runner="pc", session="s1"))
	later = int(time.time()) + 3600
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as machine:
		user.send_json({"kind": "choose", "choices": {"resume": on}})
		assert receive_until(user, "overview").get("choices", {}).get("resume", False) is on
		said(machine, {"kind": "failed", "text": "Usage limit reached.", "retry_at": later})
		if on:
			assert receive_until(user, "conversation")["resume_at"] == later + resume.MARGIN_S
			# The turn goes on before, on another account: nothing is left to take up again
			said(machine, {"kind": "said", "text": "Je reprends."})
			assert receive_until(user, "conversation")["resume_at"] == 0
		else:
			assert awaiting(user) == {"c1": "failed"}
			assert [row.resume_at for row in store.conversations()] == [0]


def test_the_user_is_told_of_a_change_of_account_and_of_a_window_nearly_full_then_free(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as machine:
		def limits(used: float) -> None:
			resets = {"five_hour": int(time.time()) + 60}
			machine.send_json({"kind": "event", "conversation": "", "event": {
				"kind": "limits", "account": "max", "used": {"five_hour": used}, "allowed": True, "resets": resets,
			}})

		for account in ("pro", "max"):
			machine.send_json({"kind": "accounts", "names": ["pro", "max"], "in_use": account})
		told = receive_until(user, "alert")
		assert (told["what"], told["left"], told["account"], told["machine"]) == ("account", "pro", "max", "pc")

		# The first reading is no news, nor one that goes a little under the line again
		for used in (0.5, 0.92, 0.88, 0.95, 0.0):
			limits(used)
		assert [(told := receive_until(user, "alert"))["what"] for _ in range(2)] == ["full", "free"]
		assert (told["account"], told["window"]) == ("max", "five_hour")

		# What the user asked not to be told is not, though it is followed
		user.send_json({"kind": "choose", "choices": {"tell_quota": False}})
		receive_until(user, "overview")
		limits(0.95)
		machine.send_json({"kind": "accounts", "names": ["pro", "max"], "in_use": "pro"})
		assert receive_until(user, "alert")["what"] == "account"


def test_an_account_the_user_picks_is_no_news(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as machine:
		machine.send_json({"kind": "accounts", "names": ["pro", "max"], "in_use": "pro"})
		while not receive_until(user, "accounts").get("in_use"):
			pass
		user.send_json({"kind": "prefer", "account": "max"})
		receive_until(machine, "prefer")
		machine.send_json({"kind": "accounts", "names": ["pro", "max"], "in_use": "max"})
		while receive_until(user, "accounts").get("in_use") != {"pc": "max"}:
			pass
		assert hub_of(client).glance.alerts.moves == {}

