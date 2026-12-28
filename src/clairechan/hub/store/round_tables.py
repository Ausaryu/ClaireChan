""" The round tables: the question each one debates, its voices, what each voice laid on it and answered, and how it ended.

A table debates in two rounds. In the first, each voice writes alone, without knowing what the others say.
In the second, once only, each reads the others and answers them. Its conversation then writes the synthesis, and the user decides.
"""
# Imports
import string
import time
import uuid
from typing import Literal

import msgspec

from clairechan.hub.store.database import Database

# Constants
type Verdict = Literal["objects", "concedes", "completes"]
""" How a voice takes a point of another one. An objection stands until a fact lifts it, there being no vote. """
type Fate = Literal["", "keeps", "rephrases", "withdraws"]
""" What a voice does of a point of its own once it read the others, empty until it says so. """
type Stage = Literal["proposed", "first", "between", "second", "debated", "concluded", "decided", "stopped"]
""" Where a debate is: its voices wait for the user's word, write alone, all wrote, answer one another, all answered,
the synthesis is written, or the user decided. """
SEATS: int = 8
""" The most voices a table seats: each one reads all the others. """


# Classes
class Point(msgspec.Struct, frozen=True, omit_defaults=True):
	""" A claim a voice lays on the table, which another may attack alone. """
	id: str
	""" The letter of its voice and its number, as `A2`. """
	title: str
	text: str
	at: float
	fate: Fate = ""
	revised: str = ""
	""" Its new wording, or why its voice keeps or withdraws it. """


class Answer(msgspec.Struct, frozen=True):
	""" What a voice says of a point of another one, or of a remark of the user. """
	to: str
	""" The id of the point or of the remark. """
	verdict: Verdict
	text: str
	at: float


class Remark(msgspec.Struct, frozen=True, omit_defaults=True):
	""" What the user said at the table. """
	id: str
	""" `U1`, `U2` and so on, which the voices answer. """
	text: str
	at: float
	to: str = ""
	""" The letter of the voice it is for, empty for all of them. """


class Position(msgspec.Struct, frozen=True):
	""" A side of a disagreement, with the letters of the voices that hold it. """
	claim: str
	voices: list[str]


class Disagreement(msgspec.Struct, frozen=True, omit_defaults=True):
	question: str
	positions: list[Position]
	decided: str = ""
	""" What the user decided, empty until they do. """


class Conclusion(msgspec.Struct, frozen=True, omit_defaults=True):
	""" The synthesis of the debate. """
	agreed: list[str]
	disagreements: list[Disagreement]
	recommendation: str
	at: float
	word: str = ""
	""" What the user added to their decisions. """
	settled: bool = False
	""" Whether the user decided, were it to follow the recommendation. """


# Changes as the debate goes on
class Seat(msgspec.Struct, omit_defaults=True):
	""" A voice of the table: a conversation of its own, that knows and defends something else than the others. """
	id: str
	""" What the voice names itself by when it writes on the table, which the other voices are not told. """
	letter: str
	name: str
	knows: str
	defends: str
	model: str
	effort: str
	conversation: str = ""
	points: list[Point] = []
	numbered: int = 0
	""" The number of its last point, which a point written again never takes. """
	answers: list[Answer] = []
	priorities: list[str] = []
	""" What it would do first, in order, whoever said it. """
	done: int = 0
	""" The rounds it ended. """
	running: int = 0
	""" The round it writes now, 0 when it rests. """
	asked: float = 0
	""" When it was last asked to write. """
	nudged: bool = False
	""" Whether it was told that its turn ended with nothing on the table. """
	failed: str = ""
	""" Why it is not waited for, empty while it is. """
	gone: bool = False
	""" Whether the user took it off the table, what it wrote staying readable. """

	@property
	def wrote(self) -> bool:
		""" Whether it wrote on the table since it was last asked to. """
		written = self.points if self.running == 1 else self.answers
		return any(each.at >= self.asked for each in written)


class RoundTable(msgspec.Struct, omit_defaults=True):
	id: str
	title: str
	question: str
	facts: str
	""" What is established, without the opinion of the conversation that convened it. """
	folder: str
	""" The folder the voices read, empty for the one of that conversation. """
	runner: str
	""" The machine its voices run on. """
	seats: list[Seat]
	convener: str = ""
	""" The conversation that moderates it, empty until the hub knows which one proposed it. """
	round: int = 0
	""" The last round opened, 0 before the user launches the debate. """
	new_facts: str = ""
	""" The facts the voices lacked, given to them as the second round opens. """
	remarks: list[Remark] = []
	told: int = 0
	""" The last round whose end its convener was told, so that it is told each once. """
	stopped: bool = False
	conclusion: Conclusion | None = None
	conversations: list[str] = []
	""" Every conversation it made for its voices, those of the seats that changed included. """
	revision: int = 0
	created: float = 0
	updated: float = 0
	deleted: float = 0
	""" When it went to the bin, in seconds since 1970, 0 for a table in use. """

	@property
	def seated(self) -> list[Seat]:
		return [seat for seat in self.seats if not seat.gone]

	@property
	def stage(self) -> Stage:
		if self.conclusion and not any(seat.running for seat in self.seated):
			return "decided" if self.conclusion.settled else "concluded"
		if self.stopped:
			return "stopped"
		if not self.round:
			return "proposed"
		awaited = any(seat.done < self.round and not seat.failed for seat in self.seated)
		if self.round == 1:
			return "first" if awaited else "between"
		return "second" if awaited or any(seat.running for seat in self.seated) else "debated"

	def seat(self, name: str) -> Seat:
		""" A voice by its id or its letter.

		Raises:
			KeyError: The table has no such voice.
		"""
		if found := next((seat for seat in self.seated if name in (seat.id, seat.letter)), None):
			return found
		raise KeyError(f"no voice {name} at this table")

	def free_letter(self) -> str:
		""" The letter of the next voice, `U` being the user's.

		>>> table = RoundTable("t", "Site", "", "", "", "pc", [Seat("s", "A", "Reader", "", "", "opus", "high")])
		>>> table.free_letter()
		'B'
		"""
		taken = {seat.letter for seat in self.seats} | {"U"}
		return next(letter for letter in string.ascii_uppercase if letter not in taken)

	def standing(self) -> list[tuple[Point, Seat, Answer]]:
		""" The objections nothing lifted: each to a point its voice did not withdraw, with who objects. """
		points = {point.id: point for seat in self.seated for point in seat.points if point.fate != "withdraws"}
		return [
			(points[answer.to], seat, answer) for seat in self.seated for answer in seat.answers
			if answer.verdict == "objects" and answer.to in points
		]


class TableEntry(msgspec.Struct, frozen=True):
	""" A round table as the list of tables shows it. """
	id: str
	title: str
	stage: Stage
	revision: int
	updated: float
	deleted: float
	convener: str
	seats: list[str]
	""" The names of its voices. """
	conversations: list[str]
	""" The conversations of its voices, which are shown at the table rather than among the user's. """

	@classmethod
	def of(cls, table: RoundTable) -> TableEntry:
		return cls(
			id=table.id, title=table.title, stage=table.stage, revision=table.revision, updated=table.updated,
			deleted=table.deleted, convener=table.convener, seats=[seat.name for seat in table.seated],
			conversations=table.conversations,
		)


# The message the clients are told, kept here with the entries it lists
class TableList(msgspec.Struct, frozen=True, tag_field="kind", tag="tables"):
	""" The round tables, told each time one of them changes: a page that shows one reads it again when its revision rose. """
	tables: list[TableEntry]


class RoundTables(Database):
	def round_tables(self) -> list[RoundTable]:
		""" The round tables, the last changed first. """
		rows = self.db.execute("SELECT data FROM round_tables ORDER BY updated DESC")
		return [msgspec.json.decode(row["data"], type=RoundTable) for row in rows]

	def round_table(self, table_id: str) -> RoundTable:
		"""
		Raises:
			KeyError: The hub has no such table.
		"""
		row = self.db.execute("SELECT data FROM round_tables WHERE id = ?", (table_id,)).fetchone()
		if row is None:
			raise KeyError(f"no round table {table_id}")
		return msgspec.json.decode(row["data"], type=RoundTable)

	def seated_at(self, name: str) -> tuple[RoundTable, Seat] | None:
		""" The table and the voice of a seat's id or conversation, None for any other. """
		for row in self.db.execute("SELECT data FROM round_tables WHERE instr(data, ?)", (name,)):
			table = msgspec.json.decode(row["data"], type=RoundTable)
			if seat := next((seat for seat in table.seated if name in (seat.id, seat.conversation)), None):
				return table, seat
		return None

	def save_round_table(self, table: RoundTable) -> None:
		""" Keeps a table as it is now, under the next revision. """
		table.id = table.id or uuid.uuid4().hex[:12]
		table.revision, table.updated = table.revision + 1, time.time()
		table.created = table.created or table.updated
		with self.db:
			self.db.execute(
				"INSERT OR REPLACE INTO round_tables (id, updated, data) VALUES (?, ?, ?)",
				(table.id, table.updated, msgspec.json.encode(table).decode()),
			)

	def forget_round_table(self, table_id: str) -> None:
		with self.db:
			self.db.execute("DELETE FROM round_tables WHERE id = ?", (table_id,))

	def last_caller(self, tool: str, title: str) -> str:
		""" The conversation whose last call of a tool named that `title`, empty when no history tells one yet. """
		row = self.db.execute(
			"SELECT conversation FROM events WHERE kind = 'tool' AND at > ? AND json_extract(data, '$.tool') LIKE ? "
			"AND json_extract(data, '$.input.title') = ? ORDER BY id DESC LIMIT 1",
			(time.time() - 600, f"%{tool}", title),
		).fetchone()
		return row["conversation"] if row else ""

