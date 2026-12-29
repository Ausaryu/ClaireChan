""" Where a Claude Code transcript holds a prompt, what its editing tools changed since, and the copy of a session cut there.
Codex's threads are read into the same `Prompted`, `Written` and `Patched` by `codex/branch.py`. """
# Imports
import uuid
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from stouputils.typing import JsonMap

from clairechan.claude_code import environment, run, transcripts

# Constants
FORK_S: int = 60
""" How long Claude Code has to write the copy of a session, which reads all of it first. """


# Classes
@dataclass(frozen=True)
class Prompted:
	""" A prompt a session was given. """
	text: str
	at: float
	before: str | None
	""" Where the session is cut to hold only what came before it, empty when nothing did, None when it cannot be cut there. """


@dataclass(frozen=True)
class Written:
	""" A change of a file known whole, `before` being None for one that was created and `after` for one that was deleted. """
	path: str
	before: str | None
	after: str | None
	at: float


@dataclass(frozen=True)
class Patched:
	""" A change of a file known by its unified diff only, as Codex keeps those of the files it edits. """
	path: str
	diff: str
	at: float


type Edit = Written | Patched


# Functions
def prompted(rows: Iterable[JsonMap]) -> Iterator[Prompted]:
	""" The prompts of a transcript, those sent during a turn included, each cut after the entry that precedes it.

	>>> rows = [
	... 	{"type": "user", "uuid": "a", "timestamp": "2026-01-01T00:00:00Z", "message": {"content": "Un"}},
	... 	{"type": "assistant", "uuid": "b", "message": {"content": []}},
	... 	{"type": "attachment", "uuid": "c", "timestamp": "2026-01-01T00:00:09Z",
	... 		"attachment": {"type": "queued_command", "commandMode": "prompt", "prompt": "Deux"}},
	... ]
	>>> [(each.text, each.before) for each in prompted(rows)]
	[('Un', ''), ('Deux', 'b')]
	"""
	last = ""
	for row in rows:
		if row.get("isSidechain"):
			continue
		match row:
			case {"attachment": {"type": "queued_command", "commandMode": "prompt", "prompt": content}, "timestamp": at}:
				yield Prompted(" ".join(transcripts.texts_of({"message": {"content": content}})), seconds(at), last)
			case {"type": "user", "timestamp": at} if transcripts.is_prompt(dict(row)):
				yield Prompted(" ".join(transcripts.texts_of(dict(row))), seconds(at), last)
			case _:
				pass
		if row.get("type") in ("user", "assistant"):
			last = str(row.get("uuid", ""))


def edits(transcript: Path, since: float) -> list[Edit]:
	""" What Claude and its agents changed with their editing tools from `since` on, oldest first.
	What a command changed is not in a transcript. """
	agents = (transcripts.agent_of(transcript, agent) for agent in transcripts.agent_ids(transcript))
	rows = (row for path in (transcript, *agents) for row in transcripts.read_rows(path))
	found = [edit for row in rows if (edit := edit_of(row)) and edit.at >= since]
	return sorted(found, key=lambda edit: edit.at)


def edit_of(row: JsonMap) -> Written | None:
	""" The change of a file an entry records as the result of `Write` or `Edit`.

	>>> result = {"filePath": "a", "oldString": "x", "newString": "y", "originalFile": "xx", "replaceAll": True}
	>>> edit_of({"timestamp": "1970-01-01T00:00:05Z", "toolUseResult": result})
	Written(path='a', before='xx', after='yy', at=5.0)
	"""
	match row:
		case {"toolUseResult": {"type": "create", "filePath": str(path), "content": str(after)}, "timestamp": at}:
			return Written(path, None, after, seconds(at))
		case {
			"toolUseResult": {"type": "update", "filePath": str(path), "content": str(after), "originalFile": str(before)},
			"timestamp": at,
		}:
			return Written(path, before, after, seconds(at))
		case {"toolUseResult": {
			"filePath": str(path), "oldString": str(old), "newString": str(new), "originalFile": str(before), "replaceAll": every,
		}, "timestamp": at}:
			return Written(path, before, before.replace(old, new, -1 if every else 1), seconds(at))
		case _:
			return None


def seconds(timestamp: str) -> float:
	""" The Unix time of the `timestamp` of an entry. """
	return datetime.fromisoformat(timestamp).timestamp()


def fork(transcript: Path, before: str, title: str, config: Path | None, token: Path | None) -> str:
	""" Has Claude Code write a new session holding what the one of `transcript` holds up to the entry `before`,
	without a call to the model, and returns its id, empty when it wrote none. """
	folder = transcripts.folder_of_session(transcripts.read_rows(transcript))
	cwd = folder if folder and Path(folder).is_dir() else str(Path.home())
	forked = str(uuid.uuid4())
	# A command Claude Code runs by itself: the copy is written without a turn, and `--resume-session-at` only cuts in print mode
	run(
		"-p", f"/rename {' '.join(title.split())[:100] or 'fork'}", "--resume", transcript.stem, "--fork-session",
		"--session-id", forked, "--resume-session-at", before, "--setting-sources", "", "--strict-mcp-config",
		cwd=cwd, timeout=FORK_S, env=environment(config, token, cwd),
	)
	return forked if transcripts.sessions(forked, transcript.parent.parent) else ""

