""" The MCP tools of the round tables, which `hub/mcp.py` serves beside those of the mind maps:
a conversation proposes a table and moderates it, and its voices write on it. """
# Imports
from typing import TYPE_CHECKING, assert_never

import msgspec

from clairechan.hub.round_table import binned, course, laid, seats, wording
from clairechan.hub.store.round_tables import Disagreement, RoundTable

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
INSTRUCTIONS: str = (
	'A round table ("table ronde") has several models of different experience debate a question before the user decides it. '
	"When the user asks for one, or for who could sit at one, prepare it with round_table_propose, whose description says how. "
	"Suggest one yourself only for a decision that is costly to undo."
)
PROPOSED: str = (
	"The table is ready and shown to the user: {table}. Tell them its voices in a line each, with their models, "
	"and what each one would see that the others miss. They change the voices and launch the debate from the page, or tell you to: "
	"then use round_table_seat and round_table_start. Do not launch it before they say so. "
	"The hub writes to you when each round is over. End your turn meanwhile, and never wait for it."
)
""" What the conversation that proposed a table is told. """


# Classes
class Propose(msgspec.Struct, frozen=True):
	""" Prepares a round table: several voices debate a question before the user decides it. It launches nothing.

	First gather the facts and check each one, in the files, by a measure or in a source.
	Then choose the voices, 3 as a rule and 5 at most:
	- Different experiences, not temperaments: each one knows and defends something the others would miss.
	- At least two makers of models, Claude and GPT, when both are at hand: a model debating itself mostly agrees.
	- Add none that would repeat another. If the user named the voices or the models, take theirs.
	Voices see `question` and `facts` only, and the user reads all of it: write everything in the user's language. """
	title: str
	""" Two to five words. """
	question: str
	""" What is to be decided, with what it weighs and what cannot change. Never the answer you favour. """
	facts: str
	""" What is established, each with its source, and what nobody knows yet, in Markdown. Leave out your opinion and your proposal:
	a model that read one hardly thinks past it. """
	voices: list[seats.Voice]
	folder: str = ""
	""" The whole path of the folder the voices read, the one of this conversation when empty. """


class SeatVoice(msgspec.Struct, frozen=True):
	""" Seats one more voice at a round table, or changes or removes one. """
	table: str
	seat: str = ""
	""" The letter of the voice to change or remove, empty to add one. """
	voice: seats.Voice | None = None
	""" The voice as it should be, whole, or nothing to remove it. """


class Start(msgspec.Struct, frozen=True):
	""" Launches a round table once the user agreed to it, opens its second round once the first is over,
	or goes on after a stop. """
	table: str
	facts: str = ""
	""" For the second round: the facts the voices lacked or got wrong, each checked and with its source. No opinion. """


class Stop(msgspec.Struct, frozen=True):
	""" Stops a round table, when the user asks for it. What its voices wrote stays. """
	table: str


class Read(msgspec.Struct, frozen=True):
	""" Reads a round table: its question, its voices and the titles of their points, or all that one voice wrote. """
	table: str = ""
	""" Its id. Empty to list the tables, and the models at hand for the voices. """
	voice: str = ""
	""" The letter of a voice, to read all it wrote. """


class Say(msgspec.Struct, frozen=True):
	""" Says something at a round table in the user's name, when they ask you to: their words, not yours. """
	table: str
	text: str
	to: str = ""
	""" The letter of a voice, empty for all of them, who hear it once the blind round is over. """


class Points(msgspec.Struct, frozen=True):
	""" Lays your points on the round table you are a voice of, one or several at a time, in the language of its question. """
	seat: str
	points: list[laid.Claim]


class Answers(msgspec.Struct, frozen=True):
	""" Answers the other voices of the round table you are a voice of, and the user, in its second round.
	Write in the language of its question. """
	seat: str
	answers: list[laid.Reply] = []
	own: list[laid.Revision] = []
	""" What becomes of your own points once you read the others. """
	priorities: list[str] = []
	""" The five things at most you would do first, in order. """


class Conclude(msgspec.Struct, frozen=True):
	""" Lays the synthesis of a round table you moderate on it, where the user decides each disagreement.
	Write in the language of its question. """
	table: str
	agreed: list[str]
	""" What all the voices hold and the decision rests on, six at most, a sentence each. """
	disagreements: list[Disagreement]
	""" What they do not agree on: the question in a sentence the user can decide, and each position with the letters that hold it. """
	recommendation: str
	""" What you would do, whole in the first sentence, then why and the objections that stand against it, in short paragraphs. """


# Constants
type Arguments = Propose | SeatVoice | Start | Stop | Read | Say | Points | Answers | Conclude
TOOLS: dict[str, type[Arguments]] = {
	"round_table_propose": Propose, "round_table_seat": SeatVoice, "round_table_start": Start, "round_table_stop": Stop,
	"round_table_read": Read, "round_table_say": Say, "round_table_points": Points, "round_table_answers": Answers,
	"round_table_conclude": Conclude,
}
""" Each tool by its name, as the struct of its arguments. """


# Functions
async def call(hub: Hub, name: str, raw: dict[str, object], machine: str) -> str:
	""" What a tool answers to a session of `machine`.

	Raises:
		KeyError:   There is no such table or voice.
		ValueError: The arguments are not those of the tool, or the debate is not where the tool applies.
	"""
	arguments = msgspec.convert(raw, TOOLS[name])
	match arguments:
		case Points(seat=seat, points=points):
			return f"On the table: {', '.join(await laid.lay(hub, seat, points))}."
		case Answers(seat=seat):
			await laid.answer(hub, seat, arguments.answers, arguments.own, arguments.priorities)
			return "On the table."
		case Propose(title=title, question=question, facts=facts, voices=voices, folder=folder):
			table = RoundTable("", title.strip(), question.strip(), facts.strip(), folder.strip(), machine, [])
			await seats.propose(hub, table, voices)
			return PROPOSED.format(table=table.id)
		case Read(table=""):
			tables = [f"{entry.id}  {entry.title}  ({entry.stage})" for entry in course.listing(hub).tables if not entry.deleted]
			return "\n".join([*tables, f"Models at hand for the voices: {', '.join(seats.models(hub, machine))}."])
		case _:
			return await on_table(hub, binned.in_use(hub, arguments.table), arguments)


async def on_table(hub: Hub, table: RoundTable, arguments: SeatVoice | Start | Stop | Read | Say | Conclude) -> str:
	""" What a tool that names a table does with it. """
	match arguments:
		case SeatVoice(seat="", voice=None):
			raise ValueError("neither a seat nor a voice")
		case SeatVoice(seat="", voice=voice) if voice:
			return f"Seated as {await seats.add(hub, table, voice)}."
		case SeatVoice(seat=letter, voice=voice):
			await (seats.change(hub, table, letter, voice) if voice else seats.remove(hub, table, letter))
			return "Done."
		case Start(facts=facts):
			await course.start(hub, table, facts)
			return "The voices write. The hub tells you once they are done: end your turn."
		case Stop():
			await course.stop(hub, table)
			return "Stopped."
		case Read(voice=letter):
			return wording.voice(table, table.seat(letter)) if letter else wording.overview(table)
		case Say(text=text, to=to):
			return "The voices hear it." if await laid.say(hub, table, text, to) else "They hear it once the blind round is over."
		case Conclude():
			await laid.conclude(hub, table, arguments.agreed, arguments.disagreements, arguments.recommendation)
			return "The user reads it at the table and decides there. Now tell them in a few lines."
		case _:
			assert_never(arguments)

