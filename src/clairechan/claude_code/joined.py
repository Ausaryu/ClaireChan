""" Who wrote to the turn a session runs, as its transcript tells. """
# Imports
from pathlib import Path

import msgspec

from clairechan.claude_code.transcripts import is_prompt, rows_from_end

# Constants
OF_THE_USER: tuple[str, ...] = ("", "human")
""" The `origin` of what the user or the app typed: the end of a background task and the message of a session name theirs. """


# Classes
class Origin(msgspec.Struct, frozen=True):
	kind: str = ""


class Attached(msgspec.Struct, frozen=True, rename="camel"):
	""" What joined a turn: a `queued_command` is a prompt or the end of a task, and the other types are Claude Code's own. """
	type: str = ""
	origin: Origin | None = None
	command_mode: str = "prompt"


class Row(msgspec.Struct, frozen=True, rename="camel"):
	origin: Origin | None = None
	attachment: Attached | None = None
	is_compact_summary: bool = False

	@property
	def typed(self) -> bool:
		queued = self.attachment if self.attachment and self.attachment.type == "queued_command" else Attached()
		origin = queued.origin or self.origin or Origin()
		return not self.is_compact_summary and origin.kind in OF_THE_USER and queued.command_mode == "prompt"


# Functions
def only_the_user_joined(transcript: Path) -> bool:
	""" Whether the running turn holds nothing but what was typed, False when its transcript cannot be read.

	>>> transcript = getfixture("tmp_path") / "s1.jsonl"
	>>> asked = '{"type": "user", "message": {"content": "Write to Ada."}}\\n'
	>>> joined = '{"type": "attachment", "attachment": {"type": "queued_command", "prompt": "Hi", %s}}\\n'
	>>> def turn(*rows: str) -> bool:
	... 	_ = transcript.write_text("".join(rows), encoding="utf-8")
	... 	return only_the_user_joined(transcript)
	>>> turn(asked), turn(asked, joined % '"origin": {"kind": "human"}'), turn(asked, joined % '"commandMode": "prompt"')
	(True, True, True)
	>>> turn(asked, joined % '"origin": {"kind": "peer"}'), turn(asked, joined % '"commandMode": "task-notification"')
	(False, False)
	>>> turn('{"type": "user", "origin": {"kind": "peer"}, "message": {"content": "Write to Ada."}}'), turn()
	(False, False)
	"""
	try:
		for row in rows_from_end(transcript):
			if not msgspec.convert(row, Row).typed:
				return False
			if is_prompt(row):
				return True
	except (OSError, msgspec.ValidationError):
		pass
	return False

