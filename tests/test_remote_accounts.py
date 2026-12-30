""" The account a session of the remote control mode starts on. """
# Imports
from pathlib import Path

import pytest
import stouputils as stp
from fake_terminal import FakePty

import clairechan.app.sessions.remote.session as remote_module
from clairechan.app.sessions.remote.session import RemoteSession
from clairechan.config import Config
from clairechan.conversations.accounts import Account
from clairechan.conversations.registry import Conversation


# Functions
def kill_nothing(_pid: int) -> None:
	""" Stands in for `stp.kill_process_tree`, the fake terminal having no process. """


@pytest.mark.parametrize("refused", [False, True])
@pytest.mark.usefixtures("app", "session_files")
def test_the_folder_of_an_account_is_made_ready_before_claude_code_starts_on_it(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, refused: bool,
) -> None:
	account, started_after = Account("max", tmp_path / "config"), list[int]()

	def prepare(prepared: Account) -> None:
		assert prepared == account
		started_after.append(len(FakePty.spawned))
		if refused:
			raise ValueError("The account max cannot be used now")

	monkeypatch.setattr(remote_module, "spawn", FakePty.spawn)
	monkeypatch.setattr(remote_module.logins, "prepare", prepare)
	monkeypatch.setattr(stp, "kill_process_tree", kill_nothing)
	FakePty.spawned.clear()
	session = RemoteSession(Conversation("c1"), account, "http://127.0.0.1:1", "http://127.0.0.1:2", Config.load())
	try:
		assert started_after == [0]
		assert len(FakePty.spawned) == 1
	finally:
		session.close()
		FakePty.spawned[-1].output.put(None)

