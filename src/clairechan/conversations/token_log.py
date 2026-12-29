""" The tokens every session of this machine used, of Claude Code and Codex, terminals included, counted from their transcripts.
Each answer is kept once in a database of its own, as a resumed session copies what came before and Claude Code deletes old ones. """
# Imports
import contextlib
import logging
import os
import sqlite3
import time
from collections.abc import Iterable, Iterator
from compression import zstd
from datetime import datetime
from pathlib import Path
from typing import Literal, Self

import msgspec

from clairechan.paths import APP_DATA

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
FILE: Path = APP_DATA / "tokens.db"
PAUSE_S: float = 0.002
""" What a scan waits after each file, so that a first one of gigabytes leaves room to the conversations. """
COUNTS: tuple[str, ...] = ("input", "output", "cache_read", "cache_write")
SCHEMA: str = """
CREATE TABLE IF NOT EXISTS files (path TEXT PRIMARY KEY, size INTEGER NOT NULL, session TEXT NOT NULL, model TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS answers (
	id TEXT PRIMARY KEY, engine TEXT NOT NULL, session TEXT NOT NULL, day TEXT NOT NULL, model TEXT NOT NULL,
	input INTEGER NOT NULL, output INTEGER NOT NULL, cache_read INTEGER NOT NULL, cache_write INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS answers_by_session ON answers (session);
"""
KEEP: str = (
	"INSERT INTO answers VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (id) DO UPDATE SET session = min(session, excluded.session), "
	+ ", ".join(f"{name} = max({name}, excluded.{name})" for name in COUNTS)
)
""" An answer is written again as it grows. Of the sessions that hold it, the same one is kept whatever is read first. """
type Answer = tuple[str, str, str, str, str, int, int, int, int]


# Classes
class Spent(msgspec.Struct, frozen=True):
	""" What a session used on a day with a model, as the hub is told it. """
	engine: str
	session: str
	day: str
	model: str
	answers: int
	input: int
	output: int
	cache_read: int
	cache_write: int


class ClaudeUsage(msgspec.Struct, frozen=True):
	input_tokens: int = 0
	output_tokens: int = 0
	cache_read_input_tokens: int | None = 0
	cache_creation_input_tokens: int | None = 0


class ClaudeMessage(msgspec.Struct, frozen=True):
	usage: ClaudeUsage
	id: str = ""
	model: str = ""


class ClaudeRow(msgspec.Struct, frozen=True, rename="camel"):
	""" A line of a transcript of Claude Code that holds an answer, any other failing to decode. """
	type: Literal["assistant"]
	timestamp: datetime
	message: ClaudeMessage
	session_id: str = ""
	request_id: str | None = ""


class CodexUsage(msgspec.Struct, frozen=True):
	input_tokens: int = 0
	cached_input_tokens: int = 0
	cache_write_input_tokens: int = 0
	output_tokens: int = 0
	total_tokens: int = 0


class CodexInfo(msgspec.Struct, frozen=True):
	total_token_usage: CodexUsage
	last_token_usage: CodexUsage


class CodexPayload(msgspec.Struct, frozen=True):
	id: str = ""
	model: str = ""
	info: CodexInfo | None = None


class CodexRow(msgspec.Struct, frozen=True):
	""" A line of a rollout of Codex, of a kind that tells its session, its model or its usage. """
	type: Literal["session_meta", "turn_context", "event_msg"]
	timestamp: datetime
	payload: CodexPayload


# Functions
def decoded[Row](lines: Iterable[bytes], decoder: msgspec.json.Decoder[Row], marks: tuple[bytes, ...]) -> Iterator[Row]:
	""" The lines that hold one of the `marks`, the others being left unread, as those the decoder refuses. """
	for line in lines:
		if any(mark in line for mark in marks):
			with contextlib.suppress(msgspec.DecodeError):
				yield decoder.decode(line)


def day_of(moment: datetime) -> str:
	return moment.astimezone().date().isoformat()


def claude_answers(lines: Iterable[bytes]) -> Iterator[Answer]:
	for row in decoded(lines, CLAUDE, (b'"usage"',)):
		used, model = row.message.usage, row.message.model
		if model != "<synthetic>":
			yield (
				f"{row.message.id}:{row.request_id}", "claude", row.session_id, day_of(row.timestamp), model, used.input_tokens,
				used.output_tokens, used.cache_read_input_tokens or 0, used.cache_creation_input_tokens or 0,
			)


class CodexThread:
	""" Where a rollout is, which names its session and model once and then only its usage. """

	def __init__(self, session: str, model: str) -> None:
		self.session, self.model = session, model

	def answers(self, lines: Iterable[bytes]) -> Iterator[Answer]:
		for row in decoded(lines, CODEX, (b'"token_count"', b'"turn_context"', b'"session_meta"')):
			if row.type == "session_meta":
				self.session = self.session or row.payload.id
			elif row.type == "turn_context":
				self.model = row.payload.model or self.model
			elif info := row.payload.info:
				last, cached = info.last_token_usage, info.last_token_usage.cached_input_tokens
				written = last.cache_write_input_tokens
				# The same usage is told again with each reading of the limits, its running total unchanged
				yield (
					f"codex:{self.session}:{info.total_token_usage.total_tokens}", "codex", self.session, day_of(row.timestamp),
					self.model, max(0, last.input_tokens - cached - written), last.output_tokens, cached, written,
				)


# Constants
CLAUDE: msgspec.json.Decoder[ClaudeRow] = msgspec.json.Decoder(ClaudeRow)
CODEX: msgspec.json.Decoder[CodexRow] = msgspec.json.Decoder(CodexRow)


# Functions
def appended(path: Path, start: int) -> tuple[bytes, int]:
	""" What follows `start` in a transcript up to its last whole line, and where that ends. """
	if path.suffix == ".zst":
		return zstd.decompress(path.read_bytes()), path.stat().st_size
	with path.open("rb") as file:
		file.seek(start)
		data = file.read()
	whole = data.rfind(b"\n") + 1
	return data[:whole], start + whole


class TokenLog:
	""" The answers counted so far, read and written on the thread that made it. """

	def __init__(self, path: Path = FILE) -> None:
		path.parent.mkdir(parents=True, exist_ok=True)
		self.db = sqlite3.connect(path)
		self.db.executescript(SCHEMA)

	def __enter__(self) -> Self:
		return self

	def __exit__(self, *_: object) -> None:
		self.db.close()

	def scan(self, claude: Iterable[Path], codex: Iterable[Path]) -> set[str]:
		""" Counts what the transcripts of the folders gained, and returns the sessions that changed. """
		changed: set[str] = set()
		for engine, folders in (("claude", claude), ("codex", codex)):
			for path in sorted({path.resolve() for folder in folders for path in folder.rglob("*.jsonl*")}):
				try:
					changed |= self.count(path, engine)
				except (OSError, zstd.ZstdError) as error:
					LOG.warning("The tokens of %s were not counted: %r", path, error)
		return changed

	def count(self, path: Path, engine: str) -> set[str]:
		known = self.db.execute("SELECT size, session, model FROM files WHERE path = ?", (str(path),)).fetchone()
		size = os.stat(path).st_size
		read, session, model = known or (0, "", "")
		if read == size:
			return set()
		if size < read:
			read, session, model = 0, "", ""

		data, end = appended(path, read)
		thread = CodexThread(session, model)
		answers = list((thread.answers if engine == "codex" else claude_answers)(data.splitlines()))
		with self.db:
			self.db.executemany(KEEP, answers)
			self.db.execute("INSERT OR REPLACE INTO files VALUES (?, ?, ?, ?)", (str(path), end, thread.session, thread.model))
		time.sleep(PAUSE_S)
		return {answer[2] for answer in answers}

	def spent(self, sessions: Iterable[str] | None = None) -> list[Spent]:
		""" What each session used by day and model, of `sessions` or of all. """
		wanted = None if sessions is None else set(sessions)
		rows = self.db.execute(
			f"SELECT engine, session, day, model, COUNT(*), {', '.join(f'SUM({name})' for name in COUNTS)} FROM answers "
			"GROUP BY engine, session, day, model",
		)
		return [Spent(*row) for row in rows if wanted is None or row[1] in wanted]

