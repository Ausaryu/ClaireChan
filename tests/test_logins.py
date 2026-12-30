""" The accounts each machine is signed in to, and its terminals, which follow the account in use. """
# Imports
import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

import msgspec
import pytest
from fastapi.testclient import TestClient
from hub_clients import receive_until, runner
from test_runner import Hub

from clairechan.claude_code import swap
from clairechan.claude_code.swap import Slot, Used, Window
from clairechan.conversations import accounts, logins
from clairechan.conversations.accounts import Account, Pool
from clairechan.conversations.logins import Login
from clairechan.conversations.rotation import Rotation, Seat
from clairechan.engines.codex_process import account_list
from clairechan.hub.store import Store
from clairechan.runner import limits
from clairechan.runner.client import Runner
from clairechan.runner.terminals import limits_of


# Classes
class Swap:
	""" A claude-swap that holds `emails`, the terminals being signed in as the first. """

	def __init__(self, *emails: str) -> None:
		self.emails, self.active, self.asked, self.fails = list(emails), 1, list[str](), False

	def slots(self) -> list[Slot]:
		return [Slot(at, email, "org", active=at == self.active) for at, email in enumerate(self.emails, 1)]

	def switch(self, slot: Slot) -> bool:
		self.asked.append(f"switch {slot.number}")
		if not self.fails:
			self.active = slot.number
		return not self.fails

	def add(self) -> bool:
		self.asked.append("add")
		return False

	def take_in(self, folder: Path) -> bool:
		email = json.loads((folder / ".claude.json").read_bytes())["oauthAccount"]["emailAddress"]
		self.asked.append(f"take in {email}")
		if not self.fails and email not in self.emails:
			self.emails.append(email)
		return not self.fails

	def prepare(self, slot: int) -> bool:
		self.asked.append(f"prepare {slot}")
		return not self.fails


# Functions
def signed_in(folder: Path, email: str) -> Path:
	folder.mkdir(parents=True, exist_ok=True)
	(folder / ".claude.json").write_text(json.dumps({"oauthAccount": {"emailAddress": email, "organizationUuid": "org"}}))
	return folder


@pytest.fixture
def held(monkeypatch: pytest.MonkeyPatch) -> Swap:
	swapped = Swap("pro@x.org", "max@x.org")
	for name in ("slots", "switch", "add", "take_in", "prepare"):
		monkeypatch.setattr(swap, name, getattr(swapped, name))
	monkeypatch.setattr(swap, "folder_of", folder_of)
	return swapped


def folder_of(slot: Slot) -> Path:
	return logins.CONFIG.parent / f"{slot.number}-{slot.email}"


def machine(*accounts: Account) -> Runner:
	return Runner("server", "", Pool([Account("default"), *accounts], swaps=True))


def test_the_terminals_follow_each_move_of_the_account_in_use_and_keep_what_the_user_picks_in_between(held: Swap) -> None:
	async def scenario() -> None:
		runner = machine()
		pool, follow = runner.pool, runner.terminals.follow
		pool.prefer("max", picked=True)
		await follow(runner)
		assert held.asked == []  # Off as they are
		assert [(account.name, account.config is None) for account in pool.accounts] == [("pro", True), ("max", False)]
		pool.prefer("max", picked=True)
		pool.rotation = Rotation(terminals=True)
		await follow(runner)
		assert held.asked == ["switch 2"]
		assert account_list(pool).terminals == {"pro@x.org": False, "max@x.org": True}
		assert [(account.name, account.config is None) for account in pool.accounts] == [("pro", False), ("max", True)]

		held.active = 1
		await follow(runner)
		assert held.asked == ["switch 2"]
		held.fails = True
		pool.prefer("pro", picked=True)
		await follow(runner)
		pool.prefer("max", picked=True)
		await follow(runner)
		assert held.asked == ["switch 2", "switch 1", "switch 2"][:len(held.asked)]

	asyncio.run(scenario())


def test_a_runner_hands_its_logins_over_once_and_keeps_no_copy_of_those_taken(
	held: Swap, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(logins, "PROJECTS", tmp_path / "projects")
	folders = {name: signed_in(tmp_path / "logins" / name, f"{name}@x.org") for name in ("pro", "work")}
	mine = signed_in(tmp_path / "mine", "mine@x.org")
	for folder in (*folders.values(), mine):
		(folder / ".credentials.json").write_text("{}")
	transcript = folders["work"] / "projects" / "site" / "a.jsonl"
	transcript.parent.mkdir(parents=True)
	transcript.write_text("{}")
	added = [Account("Old", folders["pro"]), Account("Work", folders["work"]), Account("Mine", mine)]
	accounts.FILE.write_text("# Kept\n" + "".join(
		f"\n[[account]]\nname = {json.dumps(account.name)}\nconfig = {json.dumps(str(account.config))}\n" for account in added
	))

	held.fails = True
	runner = machine(*added)
	asyncio.run(runner.terminals.follow(runner))
	assert (folders["work"] / ".credentials.json").exists()
	assert [account.name for account in runner.pool.accounts] == ["pro", "max", "Work", "Mine"]

	held.fails = False
	runner = machine(*added)
	runner.pool.prefer("Work", picked=True)
	asyncio.run(runner.terminals.follow(runner))
	assert runner.pool.seat.account == "work"
	assert [account.name for account in runner.pool.accounts] == ["pro", "max", "work", "Mine"]
	assert not any((folder / ".credentials.json").exists() for folder in folders.values())
	assert (mine / ".credentials.json").exists()
	assert (tmp_path / "projects" / "site" / "a.jsonl").exists()
	assert [account.name for account in Pool.load(accounts.FILE).accounts] == ["Mine"]
	assert accounts.FILE.read_text().startswith("# Kept")


def test_a_runner_that_starts_goes_on_with_the_account_it_was_on_which_only_claude_swap_tells(held: Swap) -> None:
	async def started(runner: Runner) -> None:
		following = asyncio.create_task(limits.follow(runner))
		async with asyncio.timeout(5):
			while runner.pool.unlisted:
				await asyncio.sleep(0.01)
		following.cancel()

	limits.SEAT.write_bytes(msgspec.json.encode(Seat("max")))
	runner = machine()
	runner.pool.unlisted = True
	limits.rotate(runner)
	asyncio.run(started(runner))
	assert runner.pool.seat.account == "max"
	assert msgspec.json.decode(limits.SEAT.read_bytes(), type=Seat).account == "max"

	held.active = 2
	limits.SEAT.write_bytes(msgspec.json.encode(Seat("default")))
	runner = machine()
	runner.pool.unlisted = True
	asyncio.run(started(runner))
	assert msgspec.json.decode(limits.SEAT.read_bytes(), type=Seat).account in ("pro", "max")


def test_an_agent_starts_on_the_folder_its_account_has_since_the_terminals_were_moved_by_hand(
	held: Swap, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	async def scenario() -> None:
		runner = machine()
		await runner.terminals.follow(runner)
		held.active = 2
		monkeypatch.setattr(logins, "CONFIG", signed_in(tmp_path / "me", "max@x.org") / ".claude")
		await runner.terminals.catch_up(runner)
		pro, most = runner.pool.find("pro"), runner.pool.find("max")
		assert pro.config
		assert most.config is None
		logins.prepare(most)  # The terminals' folder is always ready
		logins.prepare(pro)
		assert held.asked == ["prepare 1"]
		held.fails = True
		with pytest.raises(ValueError, match="sign in to it again"):
			logins.prepare(pro)

	asyncio.run(scenario())


def test_the_login_of_the_terminals_is_added_once_when_claude_swap_does_not_hold_it(
	held: Swap, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(logins, "CONFIG", signed_in(tmp_path / "me", "new@x.org") / ".claude")
	held.active = 0
	runner = machine()
	asyncio.run(runner.terminals.follow(runner))
	assert held.asked == ["add"]
	assert [account.name for account in runner.pool.accounts] == ["pro", "max", "default"]


def test_the_limits_of_an_account_are_those_claude_swap_lists() -> None:
	when = datetime.fromtimestamp(2_000_000_000, UTC)
	used = Used(Window(34.0, when), Window(100.0))
	told = limits_of(Slot(1, "pro@x.org", usage=used), "pro")
	assert told
	assert (told.used, told.allowed, told.resets) == ({"five_hour": 0.34, "seven_day": 1.0}, False, {"five_hour": 2_000_000_000})
	assert limits_of(Slot(1, "pro@x.org"), "pro") is None


def test_the_limits_already_read_are_told_again_to_a_hub_that_comes_back(held: Swap) -> None:
	used, when = Used(Window(34.0, datetime.fromtimestamp(2_000_000_000, UTC)), None), datetime.fromtimestamp(1_000_000_000, UTC)
	slots = [Slot(1, "pro@x.org", active=True, usage=used, usage_fetched_at=when)]

	async def scenario() -> None:
		runner = machine()
		# Read while the hub is out of reach, then told once on each connection
		await runner.terminals.take(runner, slots)
		for _ in range(2):
			runner.socket = hub = Hub()
			await runner.terminals.take(runner, slots)
			await runner.terminals.take(runner, slots)
			assert [sent["event"]["used"] for sent in hub.sent if sent["kind"] == "event"] == [{"five_hour": 0.34}]
		await runner.close()

	asyncio.run(scenario())


def test_the_machines_own_login_is_no_other_account_when_one_of_the_file_is_signed_in_as_it(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(logins, "CONFIG", signed_in(tmp_path / "me", "pro@x.org") / ".claude")
	accounts = [Account("default"), *(Account(name, signed_in(tmp_path / name, f"{name}@x.org")) for name in ("max", "pro"))]
	pool = Pool(accounts)
	pool.prefer("default", picked=True)
	pool.rotate()
	assert pool.seat.account == "pro"
	assert Pool(accounts[:2]).rotating() == (["default", "max"], {})


def test_a_login_that_nothing_tells_is_empty_and_claude_swaps_answers_are_read_whatever_they_hold(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	assert logins.login_of(Account("away", tmp_path / "away")) == Login()
	(tmp_path / ".claude.json").write_text('{"oauthAccount": null}')
	assert logins.login_of(Account("out", tmp_path)) == Login()
	assert logins.login_of(Account("token", token=tmp_path / "token")) == Login()

	answers: list[bytes | None] = [
		None, b'{"schemaVersion": 9, "accounts": "?"}',
		b'{"schemaVersion": 1, "accounts": [{"number": 1, "email": "a@x.org", "organizationUuid": "org", "active": true}]}',
	]

	def answer(*_command: str) -> bytes | None:
		return answers.pop(0)

	monkeypatch.setattr(swap, "call", answer)
	assert swap.slots() is None
	assert swap.slots() is None
	assert swap.slots() == [Slot(1, "a@x.org", "org", active=True)]


def test_two_accounts_of_one_address_have_names_of_their_own(monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(swap, "folder_of", folder_of)
	listed = [Slot(1, "me@x.org", "abcdef", active=True), Slot(2, "me@x.org", "123456"), Slot(3, "you@x.org")]
	assert [account.name for account in logins.accounts_of(listed)] == ["me-abcd", "me-1234", "you"]


def test_a_machine_is_offered_the_accounts_of_the_others_even_away_until_they_are_forgotten(store: Store, client: TestClient) -> None:
	def told(names: dict[str, str], terminals: dict[str, bool] | None = None) -> dict[str, object]:
		return {"kind": "accounts", "names": list(names), "logins": names, "terminals": terminals or {}}

	phone, laptop, server = store.pair("phone", "client"), store.pair("laptop", "runner"), store.pair("server", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as page:
		with runner(client, laptop) as on_laptop:
			on_laptop.send_json(told({"Max": "max@x.org"}, {"max@x.org": True, "jo.b+c@x.org": False}))
			assert receive_until(page, "accounts")["missing"] == {
				"laptop": [{"engine": "claude", "name": "jo.b-c", "email": "jo.b+c@x.org"}],
			}
		assert "missing" not in receive_until(page, "accounts")
		with runner(client, server) as on_server:
			on_server.send_json(told({"Pro": "jo.b+c@x.org"}))
			wanted = {"engine": "claude", "name": "Max", "email": "max@x.org"}
			assert receive_until(page, "accounts")["missing"] == {"server": [wanted]}
			page.send_json({"kind": "sign_in", "runner": "server", "engine": "claude", "name": "Max", "email": "max@x.org"})
			assert receive_until(on_server, "sign_in")["email"] == "max@x.org"
			page.send_json({"kind": "name_machine", "machine": "laptop", "name": ""})
			assert "missing" not in receive_until(page, "accounts")
			assert list(msgspec.json.decode(store.path.with_name("logins.json").read_bytes())) == ["server"]


def test_an_account_is_lent_once_its_folder_holds_its_login_as_last_renewed(held: Swap) -> None:
	pro, most = logins.accounts_of(held.slots())
	assert most.config
	assert not logins.is_ready(pro)
	assert not logins.is_ready(most)
	most.config.mkdir(parents=True)
	(most.config / ".credentials.json").write_text("{}")
	assert logins.is_ready(most)
	(most.config / ".cswap-stale-credentials").touch()
	assert not logins.is_ready(most)

