""" The tokens of every session of the machines, counted from their transcripts and added up by the hub. """
# Imports
import json
import time
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from hub_clients import runner
from waiting import eventually

from clairechan.conversations.token_log import Spent, TokenLog
from clairechan.hub.store import Store


# Functions
def answer(at: str, message: str, output: int, session: str = "s1") -> str:
	usage = {"input_tokens": 1, "output_tokens": output, "cache_read_input_tokens": 100, "cache_creation_input_tokens": 10}
	return json.dumps({
		"type": "assistant", "timestamp": at, "sessionId": session, "requestId": "r",
		"message": {"id": message, "model": "claude-opus-5-6", "usage": usage},
	}) + "\n"


def used(at: str, total: int, last: tuple[int, int, int]) -> str:
	usage = dict(zip(("input_tokens", "cached_input_tokens", "output_tokens"), last, strict=True))
	info = {"total_token_usage": {"total_tokens": total}, "last_token_usage": usage}
	return json.dumps({"type": "event_msg", "timestamp": at, "payload": {"type": "token_count", "info": info}}) + "\n"


def test_an_answer_counts_once_as_it_grows_in_a_resumed_session_and_once_its_transcript_is_deleted(tmp_path: Path) -> None:
	folder = tmp_path / "projects"
	(folder / "a").mkdir(parents=True)
	first, resumed = folder / "a" / "s1.jsonl", folder / "a" / "s2.jsonl"
	day = "2026-12-20T12:00:00.000Z"
	first.write_text(answer(day, "m1", 5) + answer(day, "m1", 40) + answer(day, "m2", 7)[:50])

	with TokenLog(tmp_path / "tokens.db") as log:
		assert log.scan([folder], []) == {"s1"}
		assert log.spent() == [Spent("claude", "s1", "2026-12-20", "claude-opus-5-6", 1, 1, 40, 100, 10)]

		first.write_text(answer(day, "m1", 5) + answer(day, "m1", 40) + answer(day, "m2", 7))  # The line it was writing
		resumed.write_text(answer(day, "m1", 40, "s2") + answer("2026-12-21T12:00:00.000Z", "m3", 3, "s2") + "not JSON \"usage\"\n")
		assert log.scan([folder, tmp_path / "none"], []) == {"s1", "s2"}
		assert {(each.session, each.day, each.answers, each.output) for each in log.spent()} == {
			("s1", "2026-12-20", 2, 47), ("s2", "2026-12-21", 1, 3),
		}
		first.unlink()
		assert log.scan([folder], []) == set()
		assert sum(each.output for each in log.spent()) == 50
		assert [each.session for each in log.spent({"s2"})] == ["s2"]


def test_codex_tells_its_cached_tokens_among_those_read_and_repeats_its_last_usage(tmp_path: Path) -> None:
	at, rollout = "2026-12-20T12:00:00.000Z", tmp_path / "rollout-1.jsonl"
	rollout.write_text(
		json.dumps({"type": "session_meta", "timestamp": at, "payload": {"id": "c1"}}) + "\n"
		+ json.dumps({"type": "turn_context", "timestamp": at, "payload": {"model": "gpt-6.3-astra"}}) + "\n"
		+ used(at, 110, (100, 80, 10)),
	)

	with TokenLog(tmp_path / "tokens.db") as log:
		log.scan([], [tmp_path])
	with rollout.open("a") as file:
		file.write(used("2026-12-20T12:00:09.000Z", 110, (100, 80, 10)) + used(at, 230, (110, 90, 10)))
	with TokenLog(tmp_path / "tokens.db") as log:
		assert log.scan([], [tmp_path]) == {"c1"}
		assert log.spent() == [Spent("codex", "c1", "2026-12-20", "gpt-6.3-astra", 2, 40, 20, 170, 0)]


@pytest.mark.parametrize("last", ["laptop", "server"])
def test_the_hub_adds_up_the_machines_and_counts_a_conversation_that_moved_once(store: Store, client: TestClient, last: str) -> None:
	today = time.strftime("%Y-%m-%d")

	def tell(name: str, *spent: tuple[str, int, int]) -> None:
		rows = [
			{"engine": "claude", "session": session, "day": today, "model": "claude-opus-5-6", "answers": answers, "input": 0,
				"output": output, "cache_read": 0, "cache_write": 0} for session, answers, output in spent
		]
		with runner(client, store.pair(name, "runner")) as machine:
			machine.send_json({"kind": "tokens", "spent": rows})
			machine.send_json({"kind": "accounts", "names": [name]})
			held = "SELECT COUNT(*) FROM tokens WHERE runner = ?"
			eventually(lambda: store.db.execute(held, (name,)).fetchone()[0], "its tokens")

	told = {"laptop": [("moved", 2, 20), ("own", 1, 5)], "server": [("moved", 3, 30)]}
	for name in sorted(told, key=lambda each: each == last):
		tell(name, *told[name])
	authorized = {"Authorization": f"Bearer {store.pair('phone', 'client')}"}
	page: dict[str, Any] = client.get("/api/usage?days=7", headers=authorized).json()["tokens"]
	assert page["total"] == {"answers": 4, "input": 0, "output": 35, "cache_read": 0, "cache_write": 0}
	assert [(row["runner"], row["output"]) for row in page["machines"]] == [("server", 30), ("laptop", 5)]
	assert [(row["day"], row["output"]) for row in page["days"]] == [(today, 35)]
	alone: dict[str, Any] = client.get("/api/usage?days=7&machine=laptop", headers=authorized).json()
	assert (alone["tokens"]["total"]["output"], alone["machines"]) == (5, ["laptop", "server"])


@pytest.mark.parametrize("missing", ["tokens", "meetings"])
def test_a_hub_whose_last_step_was_the_tokens_or_the_meetings_gains_the_table_of_the_other(tmp_path: Path, missing: str) -> None:
	path = tmp_path / "hub.db"
	with closing(Store(path).db) as old, old:
		old.execute(f"DROP TABLE {missing}")
	with closing(Store(path).db) as again:
		assert again.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (missing,)).fetchone()


def test_the_tokens_of_a_session_are_summed(tmp_path: Path) -> None:
	path = tmp_path / "hub.db"
	store = Store(path)
	with closing(store.db):
		store.add_tokens("server", [Spent("codex", "c1", "2999-01-01", "gpt", 1, 2, 3, 4, 5)])
		assert store.token_usage(0)["total"] == {"answers": 1, "input": 2, "output": 3, "cache_read": 4, "cache_write": 5}

