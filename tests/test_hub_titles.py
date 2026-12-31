# Imports
import json
import os
import sys
import threading
from collections.abc import Callable
from functools import partial
from typing import TYPE_CHECKING, cast  # noqa: TID251 # starlette types an app's state as Any
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from hub_clients import receive_until, runner
from starlette.testclient import WebSocketTestSession
from waiting import eventually

from clairechan.claude_code import stream
from clairechan.hub.store import Store
from clairechan.hub.titles import Titles, ask_haiku

if TYPE_CHECKING:
	from clairechan.hub.server import Hub


# Classes
class Titler:
	""" Stands in for Haiku: each title waits until the test lets it go. """

	def __init__(self, title: str) -> None:
		self.title, self.starts = title, list[str]()
		self.asked, self.written = threading.Event(), threading.Event()

	def __call__(self, start: str) -> str:
		self.starts.append(start)
		self.asked.set()
		assert self.written.wait(10)
		return self.title


# Functions
def titled_by(client: TestClient, titler: Callable[[str], str]) -> Titles:
	titles = cast("Hub", cast(FastAPI, client.app).state.hub).titles
	titles.titler = titler
	return titles


def started(user: WebSocketTestSession, on_pc: WebSocketTestSession, text: str) -> str:
	user.send_json({"kind": "prompt", "conversation": "", "text": text})
	conversation: str = receive_until(on_pc, "prompt")["conversation"]
	return conversation


def tell(on_pc: WebSocketTestSession, conversation: str, kind: str, text: str) -> None:
	on_pc.send_json({"kind": "event", "conversation": conversation, "event": {"kind": kind, "text": text}})


def test_a_new_conversation_is_named_by_its_subject_once_something_is_said_back(store: Store, client: TestClient) -> None:
	titler = Titler("Titre : Tests du site.\n")
	titler.written.set()
	titled_by(client, titler)
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		conversation = started(user, on_pc, "Regarde pourquoi ça casse depuis ce matin.")
		tell(on_pc, conversation, "said", "Je lance les tests du site.")
		assert receive_until(on_pc, "rename") == {"kind": "rename", "conversation": conversation, "title": "Tests du site"}
		assert store.conversations()[0].title == "Tests du site"

		tell(on_pc, conversation, "reply", "Un import manquait.")
		receive_until(user, "event", "reply")
	assert titler.starts == [
		"<conversation>User: Regarde pourquoi ça casse depuis ce matin.\n\nAssistant: Je lance les tests du site.</conversation>",
	]


@pytest.mark.parametrize("answer", ["", "Bonjour ! Je peux regarder ce qui casse, mais il me faut d'abord le journal du site."])
def test_an_answer_that_is_no_title_leaves_the_first_words(store: Store, client: TestClient, answer: str) -> None:
	titler = Titler(answer)
	titler.written.set()
	titles = titled_by(client, titler)
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		conversation = started(user, on_pc, "Le site casse.")
		tell(on_pc, conversation, "reply", "Un import manquait.")
		receive_until(user, "event", "reply")
		assert titler.asked.wait(10)
		eventually(lambda: not titles.asked, "the end of the title's request")
	assert store.conversations()[0].title == "Le site casse"


def test_a_failure_of_haiku_is_no_title(
	store: Store, client: TestClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
	# What `claude` prints as it ends with the exit code 1, on an account signed out
	failure = json.dumps({"type": "result", "is_error": True, "result": "Not logged in · Please run /login"})
	failing = [sys.executable, "-c", f"print({failure!r}); raise SystemExit(1)"]
	monkeypatch.setattr(stream, "helper", Mock(return_value=failing))
	titled_by(client, partial(ask_haiku, dict(os.environ)))
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		conversation = started(user, on_pc, "Le site casse.")
		tell(on_pc, conversation, "reply", "Un import manquait.")
		eventually(lambda: "No title for the conversation" in caplog.text, "the failure of the title's request")
	assert store.conversations()[0].title == "Le site casse"


def test_a_title_written_while_the_pc_is_away_stays_once_it_is_back(store: Store, client: TestClient) -> None:
	titler = Titler("Tests du site")
	titled_by(client, titler)
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user:
		with runner(client, pc) as on_pc:
			conversation = started(user, on_pc, "Le site casse.")
			tell(on_pc, conversation, "reply", "Un import manquait.")
			assert titler.asked.wait(10)
		while receive_until(user, "runners")["runners"]:
			pass
		titler.written.set()
		eventually(lambda: store.conversations()[0].title == "Tests du site", "the title")

		with runner(client, pc) as on_pc:
			# The PC tells the conversations it holds as it connects, this one still by the first words
			on_pc.send_json({"kind": "adopt", "conversation": conversation, "title": "Le site casse"})
			assert receive_until(on_pc, "rename")["title"] == "Tests du site"
			assert store.conversations()[0].title == "Tests du site"

			# A name given by voice while the hub was out of reach comes the same way
			on_pc.send_json({"kind": "adopt", "conversation": conversation, "title": "Refonte"})
			eventually(lambda: store.conversations()[0].title == "Refonte", "the name given on the PC")


def test_a_name_given_while_the_title_is_written_stays(store: Store, client: TestClient) -> None:
	titler = Titler("Tests du site")
	titles = titled_by(client, titler)
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		conversation = started(user, on_pc, "Le site casse.")
		tell(on_pc, conversation, "reply", "Un import manquait.")
		assert titler.asked.wait(10)
		user.send_json({"kind": "rename", "conversation": conversation, "title": "Refonte"})
		assert receive_until(on_pc, "rename")["title"] == "Refonte"
		titler.written.set()
		eventually(lambda: not titles.asked, "the end of the title's request")

		# A second exchange asks for no other title
		user.send_json({"kind": "prompt", "conversation": conversation, "text": "Et le menu ?"})
		receive_until(on_pc, "prompt")
		tell(on_pc, conversation, "reply", "Refait.")
		while receive_until(user, "event", "reply")["text"] != "Refait.":
			pass
	assert (store.conversations()[0].title, len(titler.starts)) == ("Refonte", 1)

