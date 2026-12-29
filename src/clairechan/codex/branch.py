""" The turns of a thread as `thread/turns/list` gives them: its prompts, where it is forked before each, and what it patched. """
# Imports
from collections.abc import Iterable, Iterator

import msgspec

from clairechan.claude_code.branch import Edit, Patched, Prompted, Written


# Classes
class Content(msgspec.Struct, frozen=True):
	text: str = ""


class Kind(msgspec.Struct, frozen=True):
	type: str
	move_path: str | None = None


class Change(msgspec.Struct, frozen=True):
	path: str
	kind: Kind
	diff: str
	""" The whole content of a file added or deleted, the unified diff of one updated. """


class Item(msgspec.Struct, frozen=True, rename="camel"):
	type: str
	content: list[object] = []
	""" A list of `Content` for a `userMessage`, of something else for other items. """
	changes: list[Change] = []
	status: str = ""
	started_at_ms: float = 0
	completed_at_ms: float = 0


class Turn(msgspec.Struct, frozen=True):
	id: str
	items: list[Item]


class Page(msgspec.Struct, frozen=True, rename="camel"):
	data: list[Turn]
	next_cursor: str | None = None


# Functions
def listing(thread: str, cursor: str | None) -> dict[str, object]:
	""" The parameters of `thread/turns/list` for the turns of a thread from the first one, with all their items. """
	return {"threadId": thread, "cursor": cursor, "limit": 100, "sortDirection": "asc", "itemsView": "full"}


def forking(thread: str, last_turn: str) -> dict[str, object]:
	""" The parameters of `thread/fork` for a copy of a thread that ends with that turn. """
	return {"threadId": thread, "lastTurnId": last_turn, "excludeTurns": True}


def prompted(turns: Iterable[Turn]) -> Iterator[Prompted]:
	""" The prompts of a thread. One steered into a turn that ran cannot be cut before, as a fork keeps whole turns. """
	previous = ""
	for turn in turns:
		asked = [item for item in turn.items if item.type == "userMessage"]
		for item in asked:
			text = " ".join(part.text for part in msgspec.convert(item.content, list[Content]) if part.text)
			yield Prompted(text, item.started_at_ms / 1000, previous if item is asked[0] else None)
		previous = turn.id


def edits(turns: Iterable[Turn], since: float) -> list[Edit]:
	""" The files the thread patched from `since` on, oldest first, without those it renamed. """
	found: list[Edit] = []
	for item in (item for turn in turns for item in turn.items):
		at = item.completed_at_ms / 1000
		if item.type != "fileChange" or item.status != "completed" or at < since:
			continue
		for change in item.changes:
			match change.kind.type:
				case "add":
					found.append(Written(change.path, None, change.diff, at))
				case "delete":
					found.append(Written(change.path, change.diff, None, at))
				case "update" if not change.kind.move_path:
					found.append(Patched(change.path, change.diff, at))
				case _:
					pass
	return found

