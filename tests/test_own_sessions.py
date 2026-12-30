""" The sessions the user runs by hand: what a machine tells of them, and what the hub does with them. """
# Imports
import asyncio
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psutil
import pytest
from fastapi.testclient import TestClient
from hub_clients import decoded, receive_until, runner
from test_runner import FAKE_CLAUDE, Hub, wait_for_text

import clairechan.engines.engine as engine_module
import clairechan.engines.process as process_module
from clairechan.conversations.accounts import Account, Pool
from clairechan.hub.store import Store
from clairechan.hub_protocol.overview import ReadSession
from clairechan.runner.client import Runner
from clairechan.runner.own_sessions import Own

# Constants
AT: str = "2026-01-02T03:04:05Z"


# Functions
def write(file: Path, *rows: dict[str, object]) -> Path:
	file.parent.mkdir(parents=True, exist_ok=True)
	file.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
	return file


def turn(prompt: str, reply: str, entrypoint: str = "cli") -> list[dict[str, object]]:
	return [
		{"type": "user", "entrypoint": entrypoint, "cwd": "/work", "timestamp": AT, "message": {"role": "user", "content": prompt}},
		{"type": "assistant", "timestamp": AT, "message": {"role": "assistant", "content": [{"type": "text", "text": reply}]}},
	]


def running(folder: Path, session: str, status: str, **changes: object) -> None:
	""" The file Claude Code keeps while a session runs, here in this process. """
	told = {
		"pid": os.getpid(), "sessionId": session, "cwd": "/work", "kind": "interactive", "entrypoint": "cli", "status": status,
		"startedAt": int(psutil.Process().create_time() * 1000), "statusUpdatedAt": 5000,
	}
	write(folder / "sessions" / f"{session}.json", told | changes)


def test_a_machine_lists_what_was_started_by_hand_and_reads_only_that(tmp_path: Path) -> None:
	projects, own = tmp_path / "projects" / "work", Own()
	write(projects / "open.jsonl", *turn("Lance les tests.", "Ils passent."), {"type": "ai-title", "aiTitle": "Les tests"})
	write(projects / "closed.jsonl", *turn("Range le menu.", "Fait."))
	write(projects / "crashed.jsonl", *turn("Encore.", "Oui."))
	write(projects / "program.jsonl", *turn("Un robot.", "Oui.", entrypoint="sdk-cli"))
	write(projects / "ours.jsonl", *turn("Une conversation.", "Oui."))
	os.utime(write(projects / "old.jsonl", *turn("Il y a longtemps.", "Oui.")), (1.0, 1.0))
	running(tmp_path, "open", "waiting")
	running(tmp_path, "crashed", "busy", startedAt=1000)

	listed = {session.id: session for session in own.scan([Account("pro", tmp_path)], {"ours"})}
	assert {name: (session.title, session.state) for name, session in listed.items()} == {
		"open": ("Les tests", "waiting"), "closed": ("Range le menu", "ended"), "crashed": ("Encore", "ended"),
	}
	assert (listed["open"].since, listed["open"].cwd) == (5.0, "/work")
	assert own.open == {"open"}

	told = own.read(ReadSession("r", "open"))
	assert (told.events[0]["kind"], told.events[0]["text"], told.account) == ("prompt", "Lance les tests.", "pro")
	assert told.events[-1]["kind"] == "reply"
	assert own.read(ReadSession("r", "program")).session is None
	assert own.read(ReadSession("r", "../../secret")).session is None


def test_a_codex_session_of_a_terminal_is_listed_and_one_of_a_program_is_not(tmp_path: Path) -> None:
	def message(role: str, text: str) -> dict[str, object]:
		return {"type": "response_item", "timestamp": AT, "payload": {"type": "message", "role": role, "content": [{"text": text}]}}

	day, own = tmp_path / "sessions" / "2026" / "01" / "02", Own()
	for name, originator in (("t1", "codex-tui"), ("e1", "codex_exec")):
		file = write(
			day / f"rollout-{name}.jsonl", {"type": "session_meta", "payload": {"id": name, "cwd": "/work", "originator": originator}},
			message("user", "<environment_context>"), message("user", "Lis le plan."), message("assistant", "Lu."),
			message("user", "Et ?"),
		)
		os.utime(file, (time.time() - 60, time.time() - 60))
	listed = own.scan([Account("plus", tmp_path, engine="codex")], set())
	assert [(each.id, each.title, each.state, each.engine) for each in listed] == [
		("t1", "Lis le plan", "ended", "codex"),
	]
	assert [event["kind"] for event in own.read(ReadSession("r", "t1")).events] == ["prompt", "reply", "prompt"]


def test_a_client_reads_a_session_and_goes_on_with_it_once(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("laptop", "runner")
	session = {"id": "t1", "title": "Les tests", "state": "idle", "since": 5.0, "cwd": "/work"}
	headers = {"Authorization": f"Bearer {phone}"}
	assert client.get("/api/sessions/laptop/t1").status_code == 401
	assert client.post("/api/sessions/laptop/t1").status_code == 401
	assert client.get("/api/sessions/laptop/t1", headers=headers).status_code == 404
	with client.websocket_connect(f"/ws/client?token={phone}") as user:
		with runner(client, pc) as machine:
			machine.send_json({"kind": "own_sessions", "sessions": [session]})
			assert receive_until(user, "overview")["sessions"] == {"laptop": [session]}

			# The machine answers from this thread, once each request reached it
			with ThreadPoolExecutor() as pool:
				asked = pool.submit(client.post, "/api/sessions/laptop/t1", headers=headers)
				request = receive_until(machine, "read_session")
				steps = [{"kind": "prompt", "text": "Lance.", "at": 1.0}, {"kind": "reply", "text": "Fait.", "at": 2.0}]
				machine.send_json({
					"kind": "session_steps", "request": request["request"], "session": session, "account": "pro", "events": steps,
					"cut": False,
				})
				taken = asked.result(10).json()["conversation"]
			assert client.post("/api/sessions/laptop/t1", headers=headers).json() == {"conversation": taken}
		kept = store.conversation(taken)
		assert kept
		assert (kept.runner, kept.session, kept.account, kept.cwd, kept.title) == ("laptop", "t1", "pro", "/work", "Les tests")
		assert [(event["kind"], event["text"]) for event in store.events(taken)] == [("prompt", "Lance."), ("reply", "Fait.")]
		while receive_until(user, "overview").get("sessions"):
			pass


def test_a_session_of_an_account_claire_does_not_have_is_no_conversation(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("laptop", "runner")
	session = {"id": "t1", "title": "Le plan", "state": "ended", "since": 5.0, "engine": "codex"}
	with runner(client, pc) as machine, ThreadPoolExecutor() as pool:
		asked = pool.submit(client.post, "/api/sessions/laptop/t1", headers={"Authorization": f"Bearer {phone}"})
		request = receive_until(machine, "read_session")["request"]
		machine.send_json({"kind": "session_steps", "request": request, "session": session, "account": "", "events": [], "cut": False})
		assert asked.result(10).status_code == 409
	assert store.conversations() == []


@pytest.mark.parametrize("entrypoint", ["sdk-cli", "sdk-py"])
def test_what_a_program_runs_is_no_terminal(tmp_path: Path, entrypoint: str) -> None:
	write(tmp_path / "projects" / "work" / "s1.jsonl", *turn("Un robot.", "Oui.", entrypoint))
	running(tmp_path, "s1", "busy", entrypoint=entrypoint)
	assert Own().scan([Account("pro", tmp_path)], set()) == []


def test_a_conversation_goes_on_with_a_copy_of_a_session_its_terminal_still_holds(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(process_module, "COMMAND", (sys.executable, str(FAKE_CLAUDE), str(tmp_path / "claude.jsonl")))
	monkeypatch.setattr(engine_module, "HOME", tmp_path / "home")
	account = Account("pro", tmp_path / "pro")
	for session in ("open", "closed"):
		write(tmp_path / "pro" / "projects" / "work" / f"{session}.jsonl", *turn("Lance les tests.", "Ils passent."))
	running(tmp_path / "pro", "open", "idle")

	async def scenario() -> None:
		hub = Hub()
		runner = Runner("server", "", Pool([account]))
		runner.socket = hub
		runner.own.scan([account], set())
		for session in ("open", "closed"):
			prompt = {"kind": "prompt", "conversation": f"c-{session}", "session": session, "account": "pro", "text": session}
			await runner.handle(decoded(prompt))
			await wait_for_text(hub, f"Done: {session}")
		await runner.close()

	asyncio.run(scenario())
	starts = [json.loads(line) for line in (tmp_path / "claude.argv").read_text(encoding="utf-8").splitlines()]
	assert [("--fork-session" in start, start[start.index("--resume") + 1]) for start in starts if "--resume" in start] == [
		(True, "open"), (False, "closed"),
	]

