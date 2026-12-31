""" Which conversation the core tells the end of a Claude sister session. """
# Imports
from pathlib import Path

import pytest
from pc_core import fake, started_core
from PySide6.QtWidgets import QApplication

from clairechan.conversations.accounts import Account
from clairechan.link import to_core


# Functions
def test_the_end_of_a_sister_wakes_its_parent_alone_and_nobody_once_it_is_gone(
	app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	core, _peer = started_core(tmp_path, monkeypatch)
	focused = core.focused()
	parent = core.registry.adopt("phone-1", "Site")

	core.on_message(to_core.SisterEnded(parent.id, "Tests ended.", wake=True))
	woken = fake(core.sessions[parent.id])
	assert woken.sent == ["Tests ended."]

	core.on_message(to_core.SisterEnded(parent.id, "Lint ended.", wake=False))
	core.on_message(to_core.SisterEnded("gone", "Build ended.", wake=True))
	core.on_message(to_core.SisterEnded("gone", "Build ended.", wake=False))
	assert len(woken.sent) == 1 and not fake(focused).sent and set(core.sessions) == {focused.conversation.id, parent.id}
	assert [core.hooks.sister_notes.take(each) for each in (focused.conversation.id, "gone", parent.id)] == ["", "", "Lint ended."]


def test_a_chatgpt_parent_which_reads_no_note_is_woken(
	app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	core, _peer = started_core(tmp_path, monkeypatch)
	core.pool.accounts.append(Account("plus", tmp_path, engine="codex"))
	core.registry.adopt("phone-1", "Quota").account = "plus"
	core.on_message(to_core.SisterEnded("phone-1", "Tests ended.", wake=False))
	assert fake(core.sessions["phone-1"]).sent == ["Tests ended."]

