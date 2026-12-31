""" A Codex sister session the hub asks to become a conversation. """
# Imports
from pathlib import Path

import pytest
from claude_hooks import event
from hub_clients import decoded
from pc_core import fake, started_core
from PySide6.QtWidgets import QApplication

from clairechan.app.hub_link.bridge import HubBridge
from clairechan.app.hub_link.link import HubLink
from clairechan.conversations.accounts import Account
from clairechan.hub_protocol import to_hub


# Functions
def test_a_codex_sister_becomes_a_conversation_with_all_the_tools_once_its_turn_ends_and_reports_no_more(
	app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	core, _peer = started_core(tmp_path, monkeypatch)
	core.pool.accounts.append(Account("plus", tmp_path, engine="codex"))
	link, told = HubLink("token", "wss://hub.test/ws/runner", local=tmp_path), list[to_hub.Frame]()
	monkeypatch.setattr(link, "send", told.append)
	core.hub = HubBridge(link, core)
	parent = core.focused()
	core.sisters.launch_sister(
		parent.conversation.id, {"name": "Quota", "brief": "Check it", "folder": str(tmp_path), "model": "gpt-6.3-astra"},
	)
	sister = next(entry for entry in core.registry.conversations if entry.parent)
	entry = {"id": sister.id, "title": "Quota", "runner": "pc", "session": "th1", "account": "plus", "model": "gpt-6.3-astra"}
	core.hub.on_message(decoded({"kind": "conversations", "conversations": [entry]}))
	before = fake(core.sessions[sister.id])

	before.busy = True
	core.hub.on_message(decoded({"kind": "promote", "conversation": sister.id}))
	assert isinstance(refused := told[-1], to_hub.Event) and isinstance(refused.event, to_hub.Failed) and refused.event.works
	assert sister.parent and not before.closed

	core.on_hook(sister.id, event("Stop", last_assistant_message="Je change."))
	before.busy, reports = False, len(fake(parent).sent)
	core.hub.on_message(decoded({"kind": "promote", "conversation": sister.id}))
	after = fake(core.sessions[sister.id])
	assert to_hub.Adopt(conversation=sister.id, title="Quota") in told
	assert before.closed and after is not before and not sister.parent and core.registry.get(sister.id) is sister

	core.on_hook(sister.id, event("Stop", last_assistant_message="Et voilà."))
	QApplication.processEvents()
	assert len(fake(parent).sent) == reports

