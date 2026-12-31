""" A closed conversation another session writes to opens by itself, to be given the message Claude Code keeps for it. """
# Imports
import time
from dataclasses import replace
from pathlib import Path

import pytest
from claude_hooks import event
from fake_terminal import FakePty
from fastapi.testclient import TestClient
from hub_clients import receive_until, runner, send
from pc_core import fake, started_core
from PySide6.QtWidgets import QApplication
from starlette.testclient import WebSocketTestSession
from waiting import eventually

import clairechan.app.sessions.remote.session as remote_module
from clairechan.app.core import Core
from clairechan.app.hub_link import waking
from clairechan.app.sessions import desktop
from clairechan.app.sessions.remote.session import RemoteSession
from clairechan.conversations.registry import PEERS_OPEN_S, Conversation
from clairechan.hub.store import Store
from clairechan.hub_protocol import to_hub

# Constants
LINK: str = "https://claude.ai/code/session_01AbC"
BLOCK: str = '<cross-session-message from="bridge:session_01Xyz" from-name="{}">\nFini.\n</cross-session-message>'


# Functions
def closed(core: Core, title: str, link: str = "") -> Conversation:
	""" A conversation whose session closed a while ago, named after the title it had then. """
	conversation = Conversation(title, title=title, account="pro", named=f"ClaireChan - {title}", link=link, updated=5.0)
	core.registry.conversations.append(conversation)
	return conversation


def tell_sister(pc: WebSocketTestSession, *steps: dict[str, object]) -> None:
	send(pc, to_hub.Child(conversation="child-ab12", title="Tests", state="running", session="s1", events=list(steps)))


def written(to: str, at: float, message: str = "Fini.") -> dict[str, object]:
	""" The step of a message sent, empty when it only asks to be told once the other session rests. """
	return {"kind": "tool", "tool": "SendMessage", "input": {"to": to, "message": message}, "use": to, "at": at}


def test_the_pc_is_told_whom_the_sessions_write_to_as_soon_as_it_is_there_and_not_of_their_old_messages(
	store: Store, client: TestClient,
) -> None:
	now, phone, writer = time.time(), store.pair("phone", "client"), store.create("Le hub")
	writer.runner = "server"
	store.save(writer)
	steps = [written("Vieux", now - PEERS_OPEN_S - 60), written("Lint", now, ""), written("ClaireChan - Le site", now)]
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, store.pair("server", "runner")) as server:
		tell_sister(server, *steps)
		receive_until(user, "conversation")
		with runner(client, store.pair("pc", "runner")) as pc:
			assert receive_until(pc, "wake")["to"] == "ClaireChan - Le site"
			tell_sister(server, *steps, written("bridge:session_01AbC", now))
			assert receive_until(pc, "wake")["to"] == "bridge:session_01AbC"
			sent = to_hub.Tool(tool="SendMessage", input={"to": "ClaireChan - Le menu", "message": "Fini."})
			send(server, to_hub.Event(conversation=writer.id, event=sent))
			assert receive_until(pc, "wake")["to"] == "ClaireChan - Le menu"


@pytest.mark.parametrize("to", ["ClaireChan - Le site", "ClaireChan - Le site [c4e078]", "bridge:session_01AbC"])
def test_a_closed_conversation_opens_on_its_account_for_a_message_though_it_was_renamed_and_an_open_one_is_left_alone(
	app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, to: str,
) -> None:
	core, _peer = started_core(tmp_path, monkeypatch)
	site, _other = closed(core, "Le site", LINK), closed(core, "Le menu")
	site.title = "Le nouveau site"
	core.pool.update("pro", {"five_hour": 0.99}, {}, allowed=True)

	waking.wake(core, to)
	assert core.sessions.keys() == {core.registry.focused, site.id}
	opened = fake(core.sessions[site.id])
	assert opened.account.name == "pro" and not opened.sent

	waking.wake(core, to)
	assert core.sessions[site.id] is opened


def test_two_closed_conversations_that_answer_one_another_wake_each_other_once(
	app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	core, _peer = started_core(tmp_path, monkeypatch)
	pair = closed(core, "Le site"), closed(core, "Le menu")
	opened: list[object] = []
	for receiver, sender in (pair, pair[::-1]) * 2:
		waking.wake(core, receiver.named)
		opened.append(core.sessions[receiver.id])
		core.on_hook(receiver.id, event("UserPromptSubmit", prompt=BLOCK.format(sender.named)))
		core.on_hook(receiver.id, event("Stop", last_assistant_message="Noté."))
		core.sessions[receiver.id].active_at = time.monotonic() - desktop.IDLE_CLOSE_S - 1
		desktop.close_idle(core)
	assert opened[:2] == opened[2:]


def test_a_session_keeps_the_name_and_the_page_the_others_write_to(
	app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, session_files: None,
) -> None:
	monkeypatch.setattr(remote_module, "spawn", FakePty.spawn)
	core, _peer = started_core(tmp_path, monkeypatch)
	core.engine = RemoteSession
	core.listener.config = replace(core.listener.config, rtk=False)
	site = closed(core, "Le site")
	site.title = "Le menu"
	session = core.session_of(site)
	assert isinstance(session, RemoteSession)
	session.on_linked(session.pty, LINK)
	assert (site.named, site.link) == ("ClaireChan - Le menu", LINK)

	session.watch.stop()
	FakePty.spawned[-1].output.put(None)
	eventually(lambda: site.id not in core.sessions, "the session to end with its test")

