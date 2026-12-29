""" A machine's answer to a fork or a rewind: where the session holds the message, and what becomes of the files changed since. """
# Imports
import asyncio
import json
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest
from hub_clients import decoded
from test_runner import Hub
from waiting import eventually_async

from clairechan.claude_code import branch as claude_branch
from clairechan.claude_code.branch import Patched
from clairechan.conversations.accounts import Account, Pool
from clairechan.engines import branch, restore
from clairechan.hub_protocol import to_runner
from clairechan.hub_protocol.branch import Branched
from clairechan.runner.client import Runner

# Constants
SENT_AT: float = 1_800_000_000.0
""" When the hub sent the message rewound to. """


# Functions
def row(kind: str, uid: str, at: float, **fields: object) -> dict[str, object]:
	return {"type": kind, "uuid": uid, "timestamp": datetime.fromtimestamp(at, UTC).isoformat(), "isSidechain": False} | fields


def created(uid: str, at: float, file: Path, content: str) -> dict[str, object]:
	result = {"type": "create", "filePath": str(file), "content": content, "originalFile": None}
	return row("user", uid, at, message={"content": [{"type": "tool_result", "content": "ok"}]}, toolUseResult=result)


def edited(uid: str, at: float, file: Path, original: str, old: str, new: str) -> dict[str, object]:
	result = {"filePath": str(file), "oldString": old, "newString": new, "originalFile": original, "replaceAll": False}
	return row("user", uid, at, message={"content": [{"type": "tool_result", "content": "ok"}]}, toolUseResult=result)


def session_of_a_site(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Pool, Path, Path]:
	""" A session that made a page, then was asked for a footer, which edited the page and made a style sheet.
	The page has Windows line endings, which a transcript does not keep. """
	page, style = tmp_path / "site" / "page.html", tmp_path / "site" / "footer.css"
	page.parent.mkdir()
	page.write_bytes(b"<h1>Site</h1>\r\n<footer></footer>\r\n")
	style.write_bytes(b"footer {}\n")

	rows = [
		row("user", "a", SENT_AT - 100, message={"content": "Make the page"}),
		row("assistant", "b", SENT_AT - 90, message={"content": []}),
		created("c", SENT_AT - 80, page, "<h1>Site</h1>\n"),
		row("user", "d", SENT_AT + 1, message={"content": "Add a footer"}),
		row("assistant", "e", SENT_AT + 2, message={"content": []}),
		edited("f", SENT_AT + 3, page, "<h1>Site</h1>\n", "</h1>\n", "</h1>\n<footer></footer>\n"),
		created("g", SENT_AT + 4, style, "footer {}\n"),
	]
	projects = tmp_path / "claude" / "projects" / "site"
	projects.mkdir(parents=True)
	(projects / "s1.jsonl").write_text("".join(json.dumps(each) + "\n" for each in rows), encoding="utf-8")

	monkeypatch.setattr(branch, "REWOUND", tmp_path / "rewound")

	def claude_forks(*args: str, **_options: object) -> subprocess.CompletedProcess[str]:
		(projects / f"{args[args.index('--session-id') + 1]}.jsonl").write_text("", encoding="utf-8")
		return subprocess.CompletedProcess(args, 0, "", "")

	monkeypatch.setattr(claude_branch, "run", claude_forks)
	return Pool([Account("test", config=tmp_path / "claude")]), page, style


def asked(pool: Pool, *, cut: bool = False, put_back: bool = False, text: str = "Add a footer") -> Branched:
	message = to_runner.Branch(
		conversation="c1", request="r1", session="s1", account="test", title="Site", text=text, at=SENT_AT, cut=cut, restore=put_back,
	)
	return asyncio.run(branch.answer(message, pool, "pc"))


def test_a_preview_lists_the_files_changed_since_the_message_and_changes_none(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	pool, page, style = session_of_a_site(tmp_path, monkeypatch)
	found = asked(pool)
	assert [(each.path, each.action) for each in found.files] == [(str(page), "restore"), (str(style), "delete")]
	assert (found.exact, found.session, found.backup, found.error) == (True, "", "", "")
	assert page.read_bytes() == b"<h1>Site</h1>\r\n<footer></footer>\r\n"


def test_a_rewind_cuts_a_new_session_and_puts_the_files_back_keeping_a_copy(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	pool, page, style = session_of_a_site(tmp_path, monkeypatch)
	found = asked(pool, cut=True, put_back=True)
	assert found.session not in ("", "s1")
	assert page.read_bytes() == b"<h1>Site</h1>\r\n"
	assert not style.exists()
	kept = sorted(path.read_bytes() for path in Path(found.backup).rglob("*") if path.is_file())
	assert kept == [b"<h1>Site</h1>\r\n<footer></footer>\r\n", b"footer {}\n"]


def test_a_file_something_else_changed_since_is_left_as_it_is(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	pool, page, style = session_of_a_site(tmp_path, monkeypatch)
	page.write_bytes(b"<h1>Mine</h1>\n")
	found = asked(pool, cut=True, put_back=True)
	assert [(each.path, each.action) for each in found.files] == [(str(page), "kept"), (str(style), "delete")]
	assert page.read_bytes() == b"<h1>Mine</h1>\n"


def test_a_message_the_session_does_not_hold_cuts_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	pool, page, _style = session_of_a_site(tmp_path, monkeypatch)
	found = asked(pool, cut=True, put_back=True, text="Something never said")
	assert (found.exact, found.session, found.files, found.error) == (False, "", [], "")
	assert page.exists()


def test_a_runner_answers_the_branch_of_the_hub(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	pool, page, _style = session_of_a_site(tmp_path, monkeypatch)
	hub = Hub()
	message = {"kind": "branch", "conversation": "c1", "request": "r1", "session": "s1", "account": "test", "title": "Site"}

	async def scenario() -> None:
		runner = Runner("server", "sonnet", pool)
		runner.socket = hub
		await runner.handle(decoded(message | {"text": "Add a footer", "at": SENT_AT}))
		await eventually_async(lambda: hub.sent, "the answer to reach the hub")

	asyncio.run(scenario())
	[answer] = hub.sent
	assert (answer["kind"], answer["request"], answer["files"][0]["path"]) == ("branched", "r1", str(page))


@pytest.mark.parametrize(("dated", "action"), [(SENT_AT, "restore"), (SENT_AT + 60, "kept")])
def test_a_patched_file_written_after_its_last_patch_is_left(tmp_path: Path, dated: float, action: str) -> None:
	file = tmp_path / "main.py"
	file.write_bytes(b"a\nB\n")
	os.utime(file, (dated, dated))
	[restored] = restore.planned([Patched(str(file), "@@ -2 +2 @@\n-b\n+B\n", SENT_AT)])
	assert restored.action == action

