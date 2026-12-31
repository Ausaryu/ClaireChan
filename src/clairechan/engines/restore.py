""" Puts back the files a conversation changed, leaving alone those something else changed since. """
# Imports
import re
import shutil
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from clairechan.claude_code.branch import Edit, Patched, Written
from clairechan.hub_protocol.branch import Action

# Constants
WRITE_S: float = 2.0
""" How long after Codex tells a patch applied its file may still be dated. """
HUNK: re.Pattern[str] = re.compile(r"@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


# Classes
@dataclass(frozen=True)
class Restored:
	path: str
	action: Action
	text: str | None = None
	""" What the file holds once back, None for a file deleted. """


# Functions
def planned(edits: Sequence[Edit]) -> list[Restored]:
	""" What putting back the files of these changes, oldest first, does to each, leaving out those already as before. """
	changed: dict[str, list[Edit]] = {}
	for edit in edits:
		changed.setdefault(edit.path, []).append(edit)
	return [restored for path, changes in changed.items() if (restored := plan_of(path, changes))]


def plan_of(path: str, edits: Sequence[Edit]) -> Restored | None:
	""" The file goes back through its changes, the last first, each of which must find what it wrote. """
	file = Path(path)
	try:
		current = lf(file.read_bytes().decode()) if file.is_file() else None
	except (OSError, UnicodeDecodeError):
		return Restored(path, "kept")

	# A diff only proves the lines it wrote: the date of the file proves that nothing wrote it after the last one
	last = edits[-1]
	if isinstance(last, Patched) and file.is_file() and file.stat().st_mtime > last.at + WRITE_S:
		return Restored(path, "kept")

	text = current
	for edit in reversed(edits):
		match edit:
			case Written(before=before, after=after) if text == lf(after):
				text = lf(before)
			case Patched(diff=diff) if text is not None and (undone := unpatched(text, diff)) is not None:
				text = undone
			case _:
				return Restored(path, "kept")

	if text == current:
		return None
	return Restored(path, "delete" if text is None else "create" if current is None else "restore", text)


def lf(text: str | None) -> str | None:
	return None if text is None else text.replace("\r\n", "\n")


def unpatched(text: str, diff: str) -> str | None:
	r""" `text` without the changes of a unified diff, None when it does not hold what the diff wrote where it wrote it.

	>>> unpatched("a\nB\nc\n", "@@ -2 +2 @@\n-b\n+B\n"), unpatched("a\nc\n", "@@ -2 +1,0 @@\n-b\n")
	('a\nb\nc\n', 'a\nb\nc\n')
	>>> unpatched("a\nX\nc\n", "@@ -2 +2 @@\n-b\n+B\n") is None
	True
	"""
	hunks: list[tuple[int, list[str], list[str]]] = []
	for line in diff.splitlines(keepends=True):
		if found := HUNK.match(line):
			# A hunk that wrote no line names the one it follows
			hunks.append((int(found[1]) - (found[2] != "0"), [], []))
		elif hunks:
			_, old, new = hunks[-1]
			if not line.startswith("+"):
				old.append(line[1:])
			if not line.startswith("-"):
				new.append(line[1:])

	lines = text.splitlines(keepends=True)
	for start, old, new in reversed(hunks):
		if lines[start:start + len(new)] != new:
			return None
		lines[start:start + len(new)] = old
	return "".join(lines)


def apply(plan: Sequence[Restored], backup: Path) -> list[Restored]:
	""" Puts the files back, each as it was kept in `backup` first, and returns what was done to each. """
	done: list[Restored] = []
	for restored in plan:
		try:
			if restored.action != "kept":
				put_back(Path(restored.path), restored.text, backup)
			done.append(restored)
		except OSError:
			done.append(replace(restored, action="kept"))
	return done


def put_back(file: Path, text: str | None, backup: Path) -> None:
	crlf = False
	if file.is_file():
		kept = backup / file.as_posix().replace(":", "").lstrip("/")
		kept.parent.mkdir(parents=True, exist_ok=True)
		shutil.copy2(file, kept)
		crlf = b"\r\n" in file.read_bytes()

	if text is None:
		file.unlink()
		return
	file.parent.mkdir(parents=True, exist_ok=True)
	file.write_bytes((text.replace("\n", "\r\n") if crlf else text).encode())

