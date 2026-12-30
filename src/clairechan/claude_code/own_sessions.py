""" The Claude Code sessions the user runs or ran by hand, in a terminal or an editor, as the files of an account tell them. """
# Imports
import json
from collections.abc import Iterator
from contextlib import suppress
from pathlib import Path

import msgspec
import psutil

from clairechan.claude_code import transcripts

# Constants
HEAD_BYTES: int = 400_000
""" How far a transcript is read for its first prompt, which a pasted picture may put far. """
TAIL_BYTES: int = 64_000
""" How much of its end is read for its title, which Claude Code writes again as the session goes on. """
STEPS_BYTES: int = 6_000_000
""" How much of its end is read to show the session. """
STARTED_S: float = 5.0
""" How much later than its file says a process may have started, and still be the one that wrote it. """


# Classes
class Open(msgspec.Struct, frozen=True, rename="camel"):
	""" The file a running session keeps in the `sessions` folder of its account. """
	pid: int
	session_id: str
	cwd: str = ""
	kind: str = ""
	entrypoint: str = ""
	""" Such as `cli`, or `sdk-cli` for one a program started. """
	status: str = ""
	""" What it does: "busy", "idle" or "waiting" for a permission or an answer. """
	started_at: int = 0
	status_updated_at: int = 0
	name: str = ""
	job_id: str = ""
	""" The id of a background session, empty for another. """


class Past(msgspec.Struct, frozen=True):
	""" What a transcript tells of its session. """
	cwd: str
	prompt: str
	""" The first one, empty when nobody typed any. """


# Functions
def by_hand(entrypoint: str) -> bool:
	""" Whether the user started the session, rather than a program.

	>>> by_hand("cli"), by_hand("claude-vscode"), by_hand("sdk-cli")
	(True, True, False)
	"""
	return not entrypoint.startswith("sdk")


def opened(account: Path) -> Iterator[Open]:
	""" The sessions that run in an account's folder, those of programs and the background ones left out. """
	for file in (account / "sessions").glob("*.json"):
		# One that ends takes its file away, and one being written is read the next time
		with suppress(OSError, msgspec.DecodeError, psutil.Error):
			found = msgspec.json.decode(file.read_bytes(), type=Open)
			if found.job_id or found.kind != "interactive" or not by_hand(found.entrypoint):
				continue
			# A crash leaves the file behind, whose number another process may have since
			if psutil.Process(found.pid).create_time() <= found.started_at / 1000 + STARTED_S:
				yield found


def past(transcript: Path) -> Past | None:
	""" What the start of a transcript tells, None for a session no user started. """
	cwd = ""
	with transcript.open("rb") as file:
		for row in rows_of(file.read(HEAD_BYTES)):
			if not by_hand(str(row.get("entrypoint") or "")):
				return None
			cwd = cwd or str(row.get("cwd") or "")
			if prompt := transcripts.prompt_in(row):
				return Past(cwd, prompt)
	return Past(cwd, "")


def title(transcript: Path) -> str:
	""" The last title the user or Claude Code gave the session, empty when its end holds none. """
	found = [row for row in rows_of(end_of(transcript, TAIL_BYTES)) if str(row.get("type")) in ("custom-title", "ai-title")]
	given = [str(row["customTitle"]) for row in found if row.get("customTitle")]
	return (given or [str(row.get("aiTitle") or "") for row in found] or [""])[-1]


def end_of(file: Path, size: int) -> bytes:
	""" The whole lines among the last `size` bytes of a file. """
	with file.open("rb") as stream:
		start = max(file.stat().st_size - size, 0)
		stream.seek(start)
		data = stream.read()
	return data.split(b"\n", 1)[-1] if start else data


def rows_of(data: bytes) -> Iterator[dict[str, object]]:
	""" The entries of a piece of transcript, a line cut short left out. """
	for line in data.splitlines():
		with suppress(json.JSONDecodeError):
			if isinstance(row := json.loads(line), dict):
				yield row

