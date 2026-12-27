""" What a session took of the texts typed into its terminal, as its transcript tells. """
# Imports
import re
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

from clairechan.claude_code import unwrap_pastes
from clairechan.claude_code.transcripts import prompt_in, rows_from_end, texts_of

# Constants
COMMAND: re.Pattern[str] = re.compile(r"<command-name>(.*?)</command-name>(?:.*<command-args>(.*?)</command-args>)?", re.DOTALL)
""" A slash command, as an entry of the transcript holds it. """


# Functions
def taken(transcript: Path, since: float, *, at_work: bool) -> Iterator[str]:
	""" The texts a session took since a time in seconds since 1970, the last one first.

	Args:
		at_work: Whether a turn runs: it reads at its next step those that came during it, which are lost when it ended without.

	>>> transcript, at = getfixture("tmp_path") / "s1.jsonl", '"timestamp": "2026-12-26T10:00:00Z"'
	>>> joined = '{"type": "queued_command", "prompt": "Et le lint ?", "origin": {"kind": "human"}}'
	>>> _ = transcript.write_text('{"type": "user", %s}\\n{"type": "attachment", %s, "attachment": %s}' % (at, at, joined))
	>>> list(taken(transcript, since=1_800_000_000, at_work=False))
	['Et le lint ?']
	"""
	for row in rows_from_end(transcript):
		# A prompt that joined a turn is written with the time of the step before it, and the summary of a compaction with an older one
		dated = row.get("type") != "attachment" and not row.get("isCompactSummary")
		if dated and (at := row.get("timestamp")) and datetime.fromisoformat(at).timestamp() < since:
			return
		if text := text_of(row, at_work=at_work):
			yield text


def text_of(row: dict[str, object], *, at_work: bool) -> str:
	""" The text an entry says was typed, empty for any other entry.

	>>> command = "<command-name>/model</command-name>\\n<command-args>opus</command-args>"
	>>> text_of({"type": "user", "message": {"content": command}}, at_work=False)
	'/model opus'
	>>> waiting = {"type": "queue-operation", "operation": "enqueue", "content": "Et le lint."}
	>>> text_of(waiting, at_work=True), text_of(waiting, at_work=False)
	('Et le lint.', '')
	>>> ended = {"type": "queued_command", "prompt": "<task-notification>Done", "origin": {"kind": "task-notification"}}
	>>> text_of({"type": "attachment", "attachment": ended}, at_work=False)
	'<task-notification>Done'
	"""
	if row.get("type") == "queue-operation":
		return unwrap_pastes(str(row.get("content", ""))) if at_work and row["operation"] == "enqueue" else ""
	if row.get("type") == "user" and (command := COMMAND.search(" ".join(texts_of(row)))):
		return f"{command[1]} {command[2] or ''}".strip()
	if prompt := prompt_in(row):
		return prompt

	# What Claude Code tells the session itself, such as the end of a command in the background
	match row:
		case {"type": "attachment", "attachment": {"type": "queued_command", "prompt": str(told)}}:
			return " ".join(texts_of({"message": {"content": told}}))
		case {"type": "user"}:
			return " ".join(texts_of(row))
		case _:
			return ""

