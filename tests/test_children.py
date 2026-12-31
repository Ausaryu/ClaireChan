""" Starting a sister session, and what its end tells her and the user. """
# Imports
import json
import os
import subprocess
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import psutil
import pytest
from fake_terminal import FakeTerminal
from pc_app import sent_by
from stouputils.typing import JsonDict

from clairechan.claude_code import attached, background, terminal, transcripts
from clairechan.conversations.accounts import Pool
from clairechan.face import notices, turn
from clairechan.face.actions.agents import asked, children, ending, service as agents
from clairechan.face.assistant import Assistant
from clairechan.hub_protocol import sister_asks, sister_jobs
from clairechan.hub_protocol.events import asked_of
from clairechan.hub_protocol.session_messages import session_prompt, started_by
from clairechan.link import to_core, to_face


# Functions
def sister_ending(**changes: object) -> ending.Ending:
	told = ending.Ending(
		name="tests", id="c-1", asked="Lance les tests.", status="🟢 Ils passent.", to_do=("🔴 Patch : à appliquer.",),
		decisions=("Garder ?",), failed=False, quiet=False, wake=False,
	)
	return replace(told, **changes)


def started(*_: object, **__: object) -> subprocess.CompletedProcess[str]:
	return subprocess.CompletedProcess([], 0, "backgrounded - ab12 - Reticle", "")


def listed_done(_config: Path | None = None) -> dict[str, background.Row]:
	return {"ab12": background.Row("done", "ab12-0000")}


def never_watched(*_: object) -> None:
	return None


def test_a_process_that_ends_as_its_priority_is_lowered_leaves_the_others_lowered(monkeypatch: pytest.MonkeyPatch) -> None:
	class Process:
		def __init__(self, session: str, *, ended: bool = False) -> None:
			self.info = {"cmdline": ["claude", "--session-id", session]}
			self.ended = ended

		def nice(self, value: int) -> None:
			if self.ended:
				raise psutil.NoSuchProcess(1)
			lowered.append(value)

	def running(_attributes: list[str]) -> list[Process]:
		return [Process("ab12-0000", ended=True), Process("cd34-0000"), Process("ab12-0000")]

	lowered: list[int] = []
	monkeypatch.setattr(psutil, "process_iter", running)
	asked.lower_priority("ab12")
	assert lowered == [getattr(psutil, "IDLE_PRIORITY_CLASS", 19)]


@pytest.mark.parametrize("wake", [True, False])
def test_whether_a_sister_wakes_her_survives_her_face_starting_again(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, wake: bool,
) -> None:
	monkeypatch.setattr(children, "WAITING", tmp_path / "children.json")
	monkeypatch.setattr(children, "POLL_S", 0)
	monkeypatch.setattr(children, "run", started)
	monkeypatch.setattr(children, "lower_priority", never_watched)
	monkeypatch.setattr(agents, "USAGE_LOG", tmp_path / "usage.jsonl")
	monkeypatch.setattr(children.Children, "start_watching", never_watched)
	children.Children().start("Reticle", "Fais le point.", str(tmp_path), wake=wake)

	# Her face starts again and reads the file it left
	monkeypatch.setattr(background, "live", listed_done)
	monkeypatch.setattr(children.Children, "start_watching", children.Children.watch)
	restarted = children.Children()
	done: list[ending.Ending] = []
	restarted.finished.connect(done.append)
	restarted.resume()

	assert [(told.name, told.wake, told.quiet) for told in done] == [("Reticle", wake, False)]


def test_a_sister_of_an_account_with_its_own_folder_is_started_followed_and_read_there(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	folder = tmp_path / "max"
	(tmp_path / "accounts.toml").write_text(f"[[account]]\nname = 'max'\nconfig = '{folder.as_posix()}'\n", encoding="utf-8")
	(tmp_path / ".claude.json").write_text("{}", encoding="utf-8")
	(folder / "projects" / "p").mkdir(parents=True)
	rows = [{"type": "assistant", "message": {"content": [{"type": "text", "text": "Rangé."}]}}]
	(folder / "projects" / "p" / "ab12-0000.jsonl").write_text(json.dumps(rows[0]), encoding="utf-8")
	launched_in: list[str] = []

	def run(*_: object, env: dict[str, str], **__: object) -> subprocess.CompletedProcess[str]:
		launched_in.append(env["CLAUDE_CONFIG_DIR"])
		return started()

	def listed_there(config: Path | None) -> dict[str, background.Row]:
		return listed_done() if config == folder else {}

	monkeypatch.setattr(children, "WAITING", tmp_path / "children.json")
	monkeypatch.setattr(children, "POLL_S", 0)
	monkeypatch.setattr(children, "run", run)
	monkeypatch.setattr(children, "lower_priority", never_watched)
	monkeypatch.setattr(agents, "USAGE_LOG", tmp_path / "usage.jsonl")
	monkeypatch.setattr(children.Children, "start_watching", never_watched)
	children.Children().start("Reticle", "Fais le point.", str(tmp_path), account="max")

	# Her face starts again: only the list of that folder has the child
	monkeypatch.setattr(background, "live", listed_there)
	monkeypatch.setattr(children.Children, "start_watching", children.Children.watch)
	restarted = children.Children()
	done: list[ending.Ending] = []
	restarted.finished.connect(done.append)
	restarted.resume()

	assert launched_in == [str(folder)]
	assert [(told.name, told.status) for told in done] == [("Reticle", "Rangé.")]
	assert json.loads((folder / ".claude.json").read_text(encoding="utf-8"))["hasCompletedOnboarding"]


def test_a_sister_with_a_process_is_followed_from_its_files_without_starting_claude(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	asked: list[Path | None] = []

	def asks_claude(config: Path | None) -> dict[str, background.Row]:
		asked.append(config)
		return {"gone": background.Row("failed", "gone-0")}

	monkeypatch.setattr(background, "sessions", asks_claude)
	(tmp_path / "sessions").mkdir()
	(tmp_path / "sessions" / "print.json").write_text(json.dumps({"pid": os.getpid(), "sessionId": "print-0"}), encoding="utf-8")
	# A process number Windows and Linux never give stands for a session that crashed
	for child_id, status, pid in (("busy", "busy", os.getpid()), ("asks", "waiting", os.getpid()), ("gone", "busy", 2**31 - 1)):
		(tmp_path / "jobs" / child_id).mkdir(parents=True)
		(tmp_path / "jobs" / child_id / "state.json").write_text('{"state": "blocked"}', encoding="utf-8")
		told = {"pid": pid, "sessionId": f"{child_id}-0", "name": child_id, "jobId": child_id, "status": status}
		(tmp_path / "sessions" / f"{child_id}.json").write_text(json.dumps(told), encoding="utf-8")

	assert background.row_of("busy", tmp_path) == background.Row("working", "busy-0", "busy", "busy")
	assert background.row_of("asks", tmp_path) == background.Row("blocked", "asks-0", "asks", "waiting")
	assert asked == []
	assert (background.row_of("gone", tmp_path).state, asked) == ("failed", [tmp_path])


@pytest.mark.parametrize("found", ["refused", "cut"])
def test_a_job_claude_code_is_rewriting_is_read_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, found: str) -> None:
	job = tmp_path / "jobs" / "ab12" / "state.json"
	job.parent.mkdir(parents=True)
	job.write_text(json.dumps({"respawnFlags": ["--effort", "max"]}), encoding="utf-8")
	read_text, rewritten = Path.read_text, [found]

	def rewritten_once(path: Path, encoding: str) -> str:
		text = read_text(path, encoding=encoding)
		if not rewritten:
			return text
		if rewritten.pop() == "refused":
			raise PermissionError(13, "Permission denied")
		return text[:20]

	monkeypatch.setattr(Path, "read_text", rewritten_once)
	assert background.flags_of("ab12", {"CLAUDE_CONFIG_DIR": str(tmp_path)}) == ["--effort", "max"]


def test_a_sister_that_ends_while_the_files_are_read_leaves_the_others_followed(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	(tmp_path / "sessions").mkdir()
	for child_id in ("ended", "removed", "busy"):
		job = tmp_path / "jobs" / child_id / "state.json"
		job.parent.mkdir(parents=True)
		job.write_text(json.dumps({"state": "working", "sessionId": child_id, "updatedAt": "2026-01-01T00:00:00Z"}), encoding="utf-8")
		told = {"pid": os.getpid(), "sessionId": child_id, "jobId": child_id, "status": "idle" if child_id == "removed" else "busy"}
		(tmp_path / "sessions" / f"{child_id}.json").write_text(json.dumps(told), encoding="utf-8")
	read_text = Path.read_text

	def gone_once_listed(path: Path, encoding: str) -> str:
		if path in (tmp_path / "sessions" / "ended.json", tmp_path / "jobs" / "removed" / "state.json"):
			path.unlink(missing_ok=True)
		return read_text(path, encoding=encoding)

	monkeypatch.setattr(Path, "read_text", gone_once_listed)
	assert list(background.live(tmp_path)) == ["busy"]
	assert set(background.jobs(tmp_path)) == {"ended", "busy"}


@pytest.mark.parametrize("working", [True, False])
def test_a_sister_given_new_settings_is_respawned_with_them_and_told_to_go_on_if_it_was_working(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, working: bool,
) -> None:
	job = tmp_path / "jobs" / "ab12" / "state.json"
	job.parent.mkdir(parents=True)
	flags = ["--model", "claude-opus-5-6", "--settings", '{"autoCompactWindow": 400000, "env": {}}']
	job.write_text(json.dumps({"respawnFlags": flags}), encoding="utf-8")
	commands: list[tuple[str, ...]] = []
	typed: list[str] = []

	def run(*arguments: str, **_: object) -> subprocess.CompletedProcess[str]:
		commands.append(arguments)
		return subprocess.CompletedProcess(arguments, 0, "", "")

	def type_into(_child_id: str, text: str, _config: Path | None) -> bool:
		typed.append(text)
		return True

	def listed(_pool: Pool, **_: object) -> dict[str, sister_jobs.Listed]:
		return {"ab12": sister_jobs.Listed(tmp_path, "Reticle", waiting=False, awake=working)}

	monkeypatch.setattr(sister_jobs, "run", run)
	monkeypatch.setattr(asked, "lower_priority", never_watched)
	monkeypatch.setattr(sister_jobs, "listed", listed)
	monkeypatch.setattr(attached, "type_into", type_into)
	asked.do(children.Children(), to_face.RestartChild(id="ab12", model="opus", effort="high", window=700_000))

	given = json.loads(job.read_text(encoding="utf-8"))["respawnFlags"]
	settings = json.loads(given.pop(3))
	assert given == ["--model", "claude-opus-5-6", "--settings", "--effort", "high"]
	assert settings == {"autoCompactWindow": 700_000, "env": {}, **sister_asks.settings()}
	assert (commands, len(typed)) == ([("respawn", "ab12")], working)

	asked.do(children.Children(), to_face.RestartChild(id="ab12", model="sonnet", effort="", window=0))
	assert json.loads(job.read_text(encoding="utf-8"))["respawnFlags"][:2] == ["--model", "sonnet"]


@pytest.mark.parametrize(("waiting", "awake", "typed"), [(False, True, [terminal.BACKGROUND]), (True, True, []), (False, False, [])])
def test_the_command_a_sister_waits_for_is_left_to_run_by_a_key_unless_it_asks_a_permission_or_rests(
	monkeypatch: pytest.MonkeyPatch, *, waiting: bool, awake: bool, typed: list[str],
) -> None:
	claude = FakeTerminal()
	claude.show_box()

	def spawn(*_: object, **__: object) -> FakeTerminal:
		return claude

	def listed(_pool: Pool, **_: object) -> dict[str, sister_jobs.Listed]:
		return {"ab12": sister_jobs.Listed(None, "Reticle", waiting=waiting, awake=awake)}

	monkeypatch.setattr(attached, "spawn", spawn)
	monkeypatch.setattr(sister_jobs, "listed", listed)
	monkeypatch.setattr(attached, "SUBMIT_S", 0)
	asked.do(children.Children(), to_face.PressChild(id="ab12", key=terminal.BACKGROUND))
	assert claude.keys == typed


@pytest.mark.parametrize(("missed", "sent"), [(0, ["continue"]), (2, ["continue"]), (1000, [])])
def test_a_message_reaches_a_sister_that_first_asks_how_to_resume_and_misses_enters(
	monkeypatch: pytest.MonkeyPatch, missed: int, sent: list[str],
) -> None:
	class Asking(FakeTerminal):
		def write(self, text: str) -> None:
			super().write(text)
			if self.box is None and text == terminal.ENTER:
				self.show_box()

	claude = Asking(missed)
	claude.output.put(f"{terminal.PROMPT} 1. Resume from summary\r\n  2. {terminal.RESUME_DIALOG}\r\n esc to cancel")

	def spawn(*_: object, **__: object) -> FakeTerminal:
		return claude

	monkeypatch.setattr(attached, "spawn", spawn)
	monkeypatch.setattr(attached, "TYPE_S", 2)
	assert attached.type_into("ab12", "continue", None) is bool(sent)
	assert claude.sent == sent


@pytest.mark.parametrize(("status", "returncode", "stopped", "told"), [
	("idle", 0, True, "released"), ("idle", 1, True, "refused"), ("shell", 0, False, "works"), ("busy", 0, False, "works"),
	("", 0, False, "released"),
])
def test_a_sister_made_a_conversation_is_stopped_first_unless_it_or_its_command_still_works(
	monkeypatch: pytest.MonkeyPatch, *, status: str, returncode: int, stopped: bool, told: str,
) -> None:
	commands: list[tuple[str, ...]] = []
	heard: list[str] = []

	def run(*arguments: str, **_: object) -> subprocess.CompletedProcess[str]:
		commands.append(arguments)
		return subprocess.CompletedProcess(arguments, returncode, "", "")

	def live(_config: Path | None) -> dict[str, background.Row]:
		return {"ab12": background.Row("working" if status == "busy" else "done", "ab12-0", "Tests", status)} if status else {}

	def note_changed(child: to_core.Child | to_core.ChildRefused) -> None:
		heard.append(child.state if isinstance(child, to_core.Child) else "works" if child.works else "refused")

	monkeypatch.setattr(sister_jobs, "run", run)
	monkeypatch.setattr(background, "live", live)
	sisters = children.Children()
	sisters.changed.connect(note_changed)
	asked.do(sisters, to_face.ReleaseChild(id="ab12"))
	assert (commands, heard) == ([("stop", "ab12")] if stopped else [], [told])


def test_a_sister_that_ends_is_read_from_its_report_and_what_was_last_asked_of_it(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	report = tmp_path / "rapport.md"
	report.write_text(
		"# Lot\n\n🟢 Les tests passent.\n\n## À toi\n\n- 🔴 **Patch** : à appliquer.\n  - Quand : ce soir.\n"
		"- 🟡 **Pages** : plus lentes.\n\n## Décisions\n\n1. **Garder le seuil ?**\n   - A. Oui.\n\n## Ce qui change\n\n- Rien.\n",
		encoding="utf-8",
	)
	rows = [
		{"type": "user", "timestamp": "2026-01-01T00:00:00Z", "message": {"content": f"Fais le lot. Le rapport est dans {report}."}},
		{"type": "assistant", "message": {"content": [{"type": "text", "text": "Fini."}]}},
		{"type": "user", "timestamp": "2026-01-01T00:01:00Z", "message": {"content": "Et les pages ?"}},
		{"type": "assistant", "message": {"content": [{"type": "text", "text": "Voilà."}]}},
	]
	(tmp_path / "project").mkdir()
	(tmp_path / "project" / "ab12-0000.jsonl").write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
	monkeypatch.setattr(transcripts, "PROJECTS", tmp_path)

	told = ending.read("Lot", "ab12", "ab12-0000", failed=False, quiet=True, wake=False)

	assert told.status == "🟢 Les tests passent."
	assert told.to_do == ("🔴 Patch : à appliquer.", "🟡 Pages : plus lentes.")
	assert told.decisions == ("Garder le seuil ?",)
	assert told.asked == "Et les pages ?"
	assert "Et les pages ?" in told.note and "Les tests passent." in told.note
	assert "Fais le lot" not in told.shown


def test_a_sister_that_wrote_no_report_is_summed_up_by_its_last_reply(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	rows = [
		{"type": "user", "timestamp": "2026-01-01T00:00:00Z", "message": {"content": "Range."}},
		{"type": "assistant", "message": {"content": [{"type": "text", "text": "Rangé.\nTrois fichiers."}]}},
	]
	(tmp_path / "project").mkdir()
	(tmp_path / "project" / "ab12-0000.jsonl").write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
	monkeypatch.setattr(transcripts, "PROJECTS", tmp_path)

	told = ending.read("Range", "ab12", "ab12-0000", failed=False, quiet=False, wake=False)

	assert (told.status, told.to_do, told.decisions) == ("Rangé.", (), ())


def test_a_report_an_earlier_session_left_is_not_told_as_this_one_s(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	report = tmp_path / "rapport.md"
	report.write_text("# Rêve\n\n🟢 4 propositions.\n", encoding="utf-8")
	started = datetime.fromtimestamp(report.stat().st_mtime, UTC) + timedelta(hours=1)
	rows = [
		{"type": "user", "timestamp": started.isoformat(), "message": {"content": f"Rêve. Le rapport est dans {report}."}},
		{"type": "assistant", "message": {"content": [{"type": "text", "text": "Le digest échoue."}]}},
	]
	(tmp_path / "project").mkdir()
	(tmp_path / "project" / "ab12-0000.jsonl").write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
	monkeypatch.setattr(transcripts, "PROJECTS", tmp_path)

	told = ending.read("Rêve", "ab12", "ab12-0000", failed=False, quiet=False, wake=False)

	assert told.status == "Le digest échoue."


@pytest.mark.parametrize(("prompt", "asked"), [
	({"message": {"content": "commit push"}}, "commit push"),
	({"message": {"content": session_prompt("Tests", "Fini.")}}, ""),
	({"origin": {"kind": "peer"}, "message": {"content": "<cross-session-message>Fini.</cross-session-message>"}}, ""),
])
def test_a_sister_that_goes_on_after_its_report_is_told_by_its_last_reply_and_only_the_user_is_said_to_have_asked(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch, prompt: JsonDict, asked: str,
) -> None:
	report = tmp_path / "rapport.md"
	report.write_text("# Lot\n\n🟢 Rien n'est commité.\n\n## Décisions\n\n1. **Commiter ?**\n", encoding="utf-8")
	written = datetime.fromtimestamp(report.stat().st_mtime, UTC)
	started, went_on = (written - timedelta(hours=1)).isoformat(), (written + timedelta(hours=1)).isoformat()
	rows = [
		{"type": "user", "timestamp": started, "message": {"content": f"Fais le lot. Le rapport est dans {report}."}},
		{"type": "assistant", "message": {"content": [{"type": "text", "text": "Fini."}]}},
		{"type": "user", "timestamp": went_on, **prompt},
		{"type": "assistant", "message": {"content": [{"type": "text", "text": "Commité."}]}},
	]
	(tmp_path / "project").mkdir()
	(tmp_path / "project" / "ab12-0000.jsonl").write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
	monkeypatch.setattr(transcripts, "PROJECTS", tmp_path)

	told = ending.read("Lot", "ab12", "ab12-0000", failed=False, quiet=True, wake=False)

	assert (told.status, told.decisions, told.asked) == ("Commité.", (), asked)
	assert ("utilisateur" in told.note or "user" in told.note) == bool(asked)


def test_a_sister_that_ends_is_told_to_the_user_without_a_turn_of_hers_and_learned_with_her_next_one(assistant: Assistant) -> None:
	sent = sent_by(assistant)

	notices.tell_sister_ended(assistant, sister_ending())

	assert sent == []
	for line in ("Ils passent.", "🔴 Patch : à appliquer.", "Garder ?"):
		assert line in assistant.avatar.bubble.text

	assistant.on_command("ouvre Spotify")
	assistant.on_command("/compact")
	assert sent[0].startswith("ouvre Spotify") and "tests (c-1)" in sent[0] and "🟢 Ils passent." in sent[0]
	assert sent[1] == "/compact"


def test_what_a_sister_asks_is_told_aloud_once_but_not_while_she_asks_something_herself(assistant: Assistant) -> None:
	assistant.config = replace(assistant.config, voice=True)
	lines: list[str] = []

	def record(text: str, _style: int) -> None:
		lines.append(text)

	assistant.speak.connect(record)
	sisters = children.Children()
	sisters.asks.connect(partial(notices.tell_sister_asks, assistant))
	command = asked_of("r1", "Bash", {"command": "git push"})
	question = asked_of("r2", "AskUserQuestion", {"questions": [{"question": "Which one?", "options": [{"label": "Red"}]}]})
	told: set[str] = set()

	sisters.tell_asks("Reticle", [command], told)
	assert "git push" in assistant.avatar.bubble.text
	sisters.tell_asks("Reticle", [command, question], told)
	assert "Which one?" in assistant.avatar.bubble.text
	assert len(lines) == 2 and all(line.startswith("Reticle") for line in lines)

	assistant.permissions.on_request(to_face.Permission(request=1, tool="Bash", input={"command": "ls"}, title=""))
	lines.clear()
	sisters.tell_asks("Reticle", [asked_of("r3", "Bash", {"command": "rm a.txt"})], told)
	assert lines == []


def test_a_sister_end_she_has_not_learned_yet_survives_her_face_starting_again(assistant: Assistant) -> None:
	def restarted() -> Assistant:
		return Assistant(assistant.avatar, assistant.pill, assistant.config)

	notices.tell_sister_ended(assistant, sister_ending())

	after = restarted()
	sent = sent_by(after)
	after.on_command("ouvre Spotify")
	assert "tests (c-1)" in sent[0]

	later = restarted()
	sent = sent_by(later)
	later.on_command("ouvre Spotify")
	assert sent == ["ouvre Spotify"]


@pytest.mark.parametrize("wake", [True, False])
def test_the_end_of_a_sister_goes_to_the_conversation_that_started_it_and_not_to_the_one_she_talks_to(
	assistant: Assistant, monkeypatch: pytest.MonkeyPatch, *, wake: bool,
) -> None:
	sent = sent_by(assistant)
	ended: list[to_core.SisterEnded] = []
	monkeypatch.setattr(turn, "PEER", SimpleNamespace(send=ended.append))

	notices.tell_sister_ended(assistant, sister_ending(wake=wake, parent="c-post", report="C:/reports/rapport.md"))
	assert not sent and "Ils passent" in assistant.avatar.bubble.text
	assistant.on_command("ouvre Spotify")

	[message] = ended
	assert (message.parent, message.wake) == ("c-post", wake)
	assert "Ils passent." in message.text and "C:/reports/rapport.md" in message.text
	assert "Ils passent" not in sent[0]


def test_a_sister_no_conversation_started_wakes_nobody_but_for_the_dream(assistant: Assistant) -> None:
	sent = sent_by(assistant)
	notices.tell_sister_ended(assistant, sister_ending(wake=True))
	assert not sent and "Ils passent" in assistant.avatar.bubble.text
	notices.tell_sister_ended(assistant, sister_ending(wake=True, dream=True))
	assert "Patch : à appliquer." in sent[0]


def test_the_transcript_of_a_sister_tells_who_started_it_and_where_its_report_is(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	report = tmp_path / "rapport.md"
	report.write_text("# Lot\n\n🟢 Fini.\n", encoding="utf-8")
	brief = f"Fais le lot. Le rapport est dans {report}." + started_by("Un post (Discord)", "c-post")
	rows = [
		{"type": "user", "timestamp": "2026-01-01T00:00:00Z", "message": {"content": brief}},
		{"type": "assistant", "message": {"content": [{"type": "text", "text": "Fini."}]}},
	]
	(tmp_path / "project").mkdir()
	(tmp_path / "project" / "ab12-0000.jsonl").write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
	monkeypatch.setattr(transcripts, "PROJECTS", tmp_path)

	told = ending.read("Lot", "ab12", "ab12-0000", failed=False, quiet=False, wake=True)

	assert (told.parent, told.report) == ("c-post", str(report))


def test_what_the_user_asked_a_sister_themselves_reaches_her_next_turn_and_is_not_announced(assistant: Assistant) -> None:
	sent = sent_by(assistant)

	notices.tell_sister_ended(assistant, sister_ending(quiet=True))
	assistant.on_command("ouvre Spotify")

	assert "Ils passent" not in assistant.avatar.bubble.text
	assert "Lance les tests." in sent[0] and "🟢 Ils passent." in sent[0]

