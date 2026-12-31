""" Who sits at a round table: the voices proposed for it, those the user adds, changes or takes off, and the models they may run. """
# Imports
import uuid
from collections.abc import Sequence
from pathlib import PurePosixPath, PureWindowsPath
from typing import TYPE_CHECKING

import msgspec

from clairechan.claude_code import EFFORTS, MODELS
from clairechan.hub.round_table.course import halt, settle
from clairechan.hub.store.round_tables import SEATS, RoundTable, Seat

if TYPE_CHECKING:
	from clairechan.hub.server import Hub


# Classes
class Voice(msgspec.Struct, frozen=True):
	""" A voice as it is proposed: someone with an experience of their own, not a temperament. """
	name: str
	""" Two or three words that say its experience, as "Database maintainer", never its model. """
	knows: str
	""" The experience it speaks from, in a sentence or two: what it lived through and what it reads first. """
	defends: str
	""" What it holds to and the others would give up too easily, in a sentence. """
	model: str
	""" One of the models at hand. """
	effort: str = "high"

	@classmethod
	def of(cls, seat: Seat) -> Voice:
		return cls(seat.name, seat.knows, seat.defends, seat.model, seat.effort)


# Functions
def models(hub: Hub, runner: str) -> list[str]:
	""" The models a voice may run on a machine, Claude's by their alias. """
	offered = hub.accounts.get(runner)
	if offered is None:
		return list(MODELS)
	claude = MODELS if any(name not in offered.models for name in offered.names) else ()
	return [*claude, *dict.fromkeys(model for catalog in offered.models.values() for model in catalog)]


def seat_of(hub: Hub, table: RoundTable, letter: str, voice: Voice, numbered: int = 0) -> Seat:
	""" A seat for a voice, which wrote nothing yet.

	Raises:
		ValueError: The machine has no such model, or there is no such effort.
	"""
	offered = hub.accounts.get(table.runner)
	versions = offered.versions if offered else {}
	full_ids = {f"claude-{alias}-{version.replace('.', '-')}": alias for alias, version in versions.items()}
	model = full_ids.get(voice.model, voice.model)
	if model not in (at_hand := models(hub, table.runner)):
		raise ValueError(f"no model {model} on {table.runner}, which has {', '.join(at_hand)}")
	if voice.effort not in EFFORTS:
		raise ValueError(f"no effort {voice.effort}, but {', '.join(EFFORTS)}")
	return Seat(
		uuid.uuid4().hex[:8], letter, voice.name.strip(), voice.knows.strip(), voice.defends.strip(), model, voice.effort,
		numbered=numbered,
	)


async def propose(hub: Hub, table: RoundTable, voices: Sequence[Voice]) -> None:
	""" Seats the voices proposed at a new table, which waits for the user to launch it.

	Raises:
		ValueError: Its folder is not a whole path, or a voice cannot be seated.
	"""
	if table.folder and not (PurePosixPath(table.folder).is_absolute() or PureWindowsPath(table.folder).is_absolute()):
		raise ValueError(f"{table.folder} is not the whole path of a folder")
	for voice in voices:
		table.seats.append(seat_of(hub, table, table.free_letter(), voice))
	table.convener = table.convener or hub.store.last_caller("round_table_propose", table.title)
	await settle(hub, table)


async def add(hub: Hub, table: RoundTable, voice: Voice) -> str:
	""" Seats one more voice, which writes its blind round first however far the debate is, and gives its letter. """
	if len(table.seated) >= SEATS:
		raise ValueError(f"a table seats {SEATS} voices at most")
	table.seats.append(seat_of(hub, table, table.free_letter(), voice))
	await settle(hub, table)
	return table.seats[-1].letter


async def change(hub: Hub, table: RoundTable, letter: str, voice: Voice) -> None:
	""" Makes a voice another one. One that already wrote for another experience or on another model writes again from the start,
	in a conversation of its own. """
	seat = table.seat(letter)
	if not seat.conversation or msgspec.structs.replace(Voice.of(seat), name=voice.name) != voice:
		table.seats[table.seats.index(seat)] = seat_of(hub, table, seat.letter, voice, numbered=seat.numbered)
		await settle(hub, table)
		await halt(hub, [seat.conversation])
	else:
		seat.name = voice.name.strip()
		await settle(hub, table)


async def remove(hub: Hub, table: RoundTable, letter: str) -> None:
	""" Takes a voice off the table. What it wrote stays readable, and nobody waits for it. """
	seat = table.seat(letter)
	seat.gone, seat.running = True, 0
	if not seat.conversation:
		table.seats.remove(seat)
	await settle(hub, table)
	await halt(hub, [seat.conversation])

