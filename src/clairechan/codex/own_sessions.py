""" The Codex sessions the user ran by hand in a terminal, as their rollout files tell them. """
# Imports
from collections.abc import Iterable, Iterator
from contextlib import suppress
from pathlib import Path

import msgspec

# Constants
TERMINALS: tuple[str, ...] = ("codex-tui", "codex_cli_rs")
""" What the user starts by hand, `codex exec` and the app's own sessions having other names. """


# Classes
class Past(msgspec.Struct, frozen=True):
	id: str
	cwd: str
	prompt: str
	""" The first one, empty when nobody typed any. """


class Part(msgspec.Struct, frozen=True):
	""" A piece of a message, of which a picture has no text. """
	text: str = ""


class Payload(msgspec.Struct, frozen=True):
	""" What an entry holds: the session itself in the first one, a message in others. """
	type: str = ""
	id: str = ""
	cwd: str = ""
	originator: str = ""
	role: str = ""
	content: list[Part] = []


class Row(msgspec.Struct, frozen=True):
	type: str = ""
	timestamp: str = ""
	payload: Payload = Payload()


# Functions
def past(rollout: Path) -> Past | None:
	""" What the start of a rollout tells, None for a session no user started in a terminal. """
	with rollout.open("rb") as file:
		meta = next(rows_of([file.readline()]), Row())
		if meta.type != "session_meta" or meta.payload.originator not in TERMINALS:
			return None
		first = next((text for role, text, _ in messages(file) if role == "user"), "")
	return Past(meta.payload.id, meta.payload.cwd, first)


def messages(lines: Iterable[bytes]) -> Iterator[tuple[str, str, str]]:
	""" Who wrote each message of a rollout, `user` or `assistant`, its text and when, what Codex adds to the prompts left out.

	>>> said = b'{"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"text": "%s"}]}}'
	>>> list(messages([said % b"<environment_context>", said % b"Lance les tests."]))
	[('user', 'Lance les tests.', '')]
	"""
	for row in rows_of(line for line in lines if b'"message"' in line):
		told = row.payload
		if row.type != "response_item" or told.type != "message" or told.role not in ("user", "assistant"):
			continue
		texts = [part.text.strip() for part in told.content]
		if text := "\n".join(each for each in texts if each and not each.startswith(("<", "# AGENTS.md"))):
			yield told.role, text, row.timestamp


def rows_of(lines: Iterable[bytes]) -> Iterator[Row]:
	for line in lines:
		# The last line may still be written, and other entries hold other shapes
		with suppress(msgspec.DecodeError):
			yield msgspec.json.decode(line, type=Row)

