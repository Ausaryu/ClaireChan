""" When the turns move from a Claude account to another, beyond the examples of `moved`. """
# Imports
import asyncio
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from hub_clients import decoded, receive_until, runner
from test_runner import FAKE_CLAUDE, Hub, wait_for_text
from waiting import eventually_async

import clairechan.engines.engine as engine_module
import clairechan.engines.process as process_module
from clairechan.conversations.accounts import Account, Pool
from clairechan.conversations.rotation import Reading, Rotation, Seat, moved
from clairechan.hub.store import Store
from clairechan.hub_protocol import to_hub
from clairechan.runner import limits, shell_tasks
from clairechan.runner.client import Runner

# Constants
NOW: float = 1_000_000.0
HOUR: float = 3600.0


# Functions
def read(five_hour: float, week: float, week_in_h: float = 100.0, age_s: float = 0.0, failures: int = 0) -> Reading:
	return Reading({"five_hour": (five_hour, NOW + HOUR), "seven_day": (week, NOW + week_in_h * HOUR)}, NOW - age_s, failures)


@pytest.mark.parametrize(("pro", "max_", "seat", "expected"), [
	(read(91, 20), read(82, 20), Seat("pro"), "pro"),  # Less than 10 points better
	(read(91, 20), read(81, 20), Seat("pro"), "max"),
	(read(91, 20), read(20, 20), Seat("pro", moved_at=NOW - 60), "pro"),  # Moved a minute ago
	(read(100, 20), read(89, 20), Seat("pro", moved_at=NOW - 60), "max"),  # At its limit, it does not wait
	(read(96, 20), read(92, 20), Seat("pro"), "max"),  # Both past the line, by 3 points at least
	(read(94, 20), read(92, 20), Seat("pro"), "pro"),
	(read(100, 20), read(100, 20), Seat("pro"), "pro"),
	(read(10, 20, failures=3), read(50, 20), Seat("pro"), "max"),  # Not to be read any more
	(read(10, 20, failures=2), read(50, 20), Seat("pro"), "pro"),
	(read(95, 20), Reading(silent=True), Seat("pro"), "max"),  # Nothing better than one that tells nothing
	(read(95, 20), Reading(), Seat("pro"), "pro"),
])
def test_the_turns_go_to_the_account_with_the_most_room_once_theirs_is_past_the_line(
	pro: Reading, max_: Reading, seat: Seat, expected: str,
) -> None:
	assert moved({"pro": pro, "max": max_}, seat, Rotation(), NOW).account == expected


@pytest.mark.parametrize(("pro", "max_", "seat", "expected"), [
	(read(10, 20, 90), read(10, 60, 20), Seat("pro"), "max"),
	(read(10, 20, 20.5), read(10, 60, 20), Seat("pro"), "pro"),  # Less than an hour sooner
	(read(10, 20, 150), read(10, 60, 96), Seat("pro"), "pro"),  # Neither within 4 days
	(read(10, 20, 90), read(86, 60, 20), Seat("pro"), "pro"),  # Too near the line
	(read(10, 20, 90), read(10, 60, 20, age_s=1000), Seat("pro"), "pro"),  # Read too long ago
	(read(10, 20, 90), read(10, 60, 20), Seat("pro", moved_at=NOW - 600), "pro"),
	(read(10, 20, 90), read(10, 60, 20), Seat("pro", by_hand=True), "pro"),
	(read(92, 20, 90), read(10, 60, 20), Seat("pro", by_hand=True), "max"),
])
def test_the_account_whose_week_resets_the_soonest_is_used_first_when_the_user_says_so(
	pro: Reading, max_: Reading, seat: Seat, expected: str,
) -> None:
	assert moved({"pro": pro, "max": max_}, seat, Rotation(next="weekly"), NOW).account == expected
	assert moved({"pro": pro, "max": max_}, seat, Rotation(at=99), NOW).account == "pro"


def test_past_the_line_the_soonest_week_goes_before_the_most_room() -> None:
	readings = {"pro": read(95, 20), "roomy": read(0, 5, 90), "soon": read(40, 60, 10)}
	assert moved(readings, Seat("pro"), Rotation(), NOW).account == "roomy"
	assert moved(readings, Seat("pro"), Rotation(next="weekly"), NOW).account == "soon"


def test_the_account_just_left_is_not_gone_back_to_until_it_recovers() -> None:
	first = moved({"pro": read(95, 20), "max": read(91, 20)}, Seat("pro"), Rotation(), NOW)
	assert (first.account, first.left, first.left_room) == ("max", "pro", 5.0)
	later = NOW + 600
	assert moved({"pro": read(95, 20), "max": read(98, 20)}, first, Rotation(), later).account == "max"
	assert moved({"pro": read(5, 20), "max": read(98, 20)}, first, Rotation(), later).account == "pro"


def test_an_account_picked_on_the_hub_is_used_until_it_is_full_and_told_again_changes_nothing() -> None:
	pool = Pool([Account("pro"), Account("max"), Account("plus", engine="codex")])
	pool.rotate()
	pool.prefer("max", picked=True)
	assert (pool.seated("pro"), pool.seated("plus")) == ("max", "plus")

	pool.update("max", {"five_hour": 0.95}, {}, allowed=True)
	pool.update("pro", {"five_hour": 0.1}, {}, allowed=True)
	assert pool.rotate()
	assert pool.choose(pool.seated("max")).name == "pro"
	pool.prefer("max", picked=False)
	assert pool.seated("max") == "pro"
	pool.prefer("max", picked=True)
	assert pool.seated("pro") == "max"

	pool.rotation = Rotation(on=False)
	assert not pool.rotate()
	assert (pool.seated("pro"), pool.choose("max").name) == ("pro", "max")


def test_the_chatgpt_accounts_change_by_the_same_rules_on_their_own() -> None:
	pool = Pool([Account("pro"), Account("plus", engine="codex"), Account("team", engine="codex")])
	assert not pool.rotate(), "the first seats given are no move"
	assert (pool.seat.account, pool.codex_seat.account, pool.seated("team")) == ("pro", "plus", "plus")
	pool.update("plus", {"five_hour": 0.95}, {}, allowed=True)
	pool.update("team", {"five_hour": 0.1}, {}, allowed=True)
	assert pool.rotate()
	assert (pool.seat.account, pool.seated("plus"), pool.seated("pro")) == ("pro", "team", "pro")

	pool.prefer("plus", picked=True)
	assert (pool.codex_seat.account, pool.seat.account) == ("plus", "pro")


def test_a_turn_a_chatgpt_account_refused_may_go_on_at_once_when_another_has_room(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(limits, "SEAT", tmp_path / "seat.json")
	later = int(time.time()) + 3000
	refused = to_hub.Failed("Usage limit reached.", retry_at=later)

	async def scenario(*names: str) -> int:
		runner = Runner("server", "", Pool([Account(name, tmp_path / name, engine="codex") for name in names]))
		runner.socket = Hub()
		for name in names:
			runner.pool.update(name, {"five_hour": 0.5}, {}, allowed=True)
		limits.rotate(runner)
		return limits.sooner(runner, runner.pool.accounts[0], "c1", refused).retry_at

	assert asyncio.run(scenario("plus")) == later
	assert asyncio.run(scenario("plus", "team")) <= time.time()
	assert (tmp_path / "seat_codex.json").exists()


def test_a_conversation_follows_the_rotation_between_two_turns_and_keeps_an_account_its_commands_still_run_on(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(process_module, "COMMAND", (sys.executable, str(FAKE_CLAUDE), str(tmp_path / "claude.jsonl")))
	monkeypatch.setattr(engine_module, "HOME", tmp_path / "home")
	prompt = {"kind": "prompt", "conversation": "c1", "session": "", "account": ""}
	at_work = True

	async def running(_runner: Runner, _conversation: str) -> bool:
		return at_work

	monkeypatch.setattr(shell_tasks, "running", running)

	async def scenario() -> None:
		nonlocal at_work
		hub = Hub()
		runner = Runner("server", "", Pool([Account("pro", tmp_path / "pro"), Account("max", tmp_path / "max")]))
		runner.socket = hub
		await runner.handle(decoded(prompt | {"text": "Un."}))
		await wait_for_text(hub, "Done: Un.")
		runner.pool.update("max", {"five_hour": 0.1}, {}, allowed=True)
		runner.pool.update("pro", {"five_hour": 0.95}, {}, allowed=True)
		limits.rotate(runner)
		told = await eventually_async(lambda: [sent for sent in hub.sent if sent["kind"] == "accounts"], "the account in use told")
		assert told[-1]["in_use"] == "max"

		await runner.handle(decoded(prompt | {"text": "Deux.", "account": "pro"}))
		await wait_for_text(hub, "Done: Deux.")
		assert runner.processes["c1"].account.name == "pro"
		at_work = False
		await runner.handle(decoded(prompt | {"text": "Trois.", "account": "pro"}))
		await wait_for_text(hub, "Done: Trois.")
		assert runner.processes["c1"].account.name == "max"
		await eventually_async(lambda: "context" in hub.types()[::-1][:hub.types()[::-1].index("reply")], "the turn to end")
		await runner.close()

		# The next start goes on with the account in use
		again = Runner("server", "", Pool(runner.pool.accounts))
		follow = asyncio.create_task(limits.follow(again))
		await asyncio.sleep(0)
		assert again.pool.seat == runner.pool.seat
		follow.cancel()

	asyncio.run(scenario())


def test_the_limits_read_first_are_those_of_the_account_in_use_then_the_oldest(tmp_path: Path) -> None:
	accounts = [Account(name, tmp_path / name) for name in ("pro", "max", "team")]
	runner, now = Runner("server", "", Pool(accounts)), time.time()
	runner.pool.seat = Seat("max")
	runner.pool.read_at = {"pro": now - 400, "max": now - 400, "team": now - 500}
	assert limits.due(runner, accounts, {}) == accounts[1]
	assert limits.due(runner, accounts, {"max": now}) is None
	runner.pool.read_at |= {"team": now - 700}
	assert limits.due(runner, accounts, {"max": now}) == accounts[2]


def test_the_phone_sets_the_rotation_for_every_runner_and_the_hub_keeps_it(store: Store, client: TestClient) -> None:
	phone, server = store.pair("phone", "client"), store.pair("server", "runner")
	picked = {"at": 80, "next": "weekly"}
	with client.websocket_connect(f"/ws/client?token={phone}") as user:
		with runner(client, server) as on_server:
			on_server.send_json({"kind": "accounts", "names": ["pro", "max"], "in_use": "max"})
			assert receive_until(user, "accounts")["in_use"] == {"server": "max"}
			user.send_json({"kind": "rotate", "rotation": picked | {"on": True}})
			assert receive_until(on_server, "prefer") == {"kind": "prefer", "account": "", "rotation": picked}
			assert receive_until(user, "accounts")["rotation"] == picked
		with runner(client, server) as on_server:
			on_server.send_json({"kind": "accounts", "names": ["pro", "max"]})
			assert receive_until(on_server, "prefer")["rotation"] == picked

