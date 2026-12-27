""" The queue of a headless session: a prompt that comes during a turn waits there for the next step, or for the next turn. """
# Imports
from collections.abc import Mapping
from dataclasses import dataclass


# Classes
@dataclass(frozen=True)
class Read:
	""" The agent took up the prompt sent to it under this `name`. """
	name: str


# Functions
def read(row: Mapping[str, object]) -> list[Read]:
	""" What a `command_lifecycle` line tells, whose states are queued, started and completed.

	>>> read({"type": "command_lifecycle", "command_uuid": "u1", "state": "started"})
	[Read(name='u1')]
	>>> read({"type": "command_lifecycle", "command_uuid": "u1", "state": "queued"})
	[]
	"""
	return [Read(str(row["command_uuid"]))] if row.get("type") == "command_lifecycle" and row["state"] == "started" else []

