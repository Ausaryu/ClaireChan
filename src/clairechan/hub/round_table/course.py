""" The course of a round table: whom it asks to write and when, and when its convener goes on from what the voices wrote.

Each change is made to a table at once, without awaiting anything, then `settle` keeps it and has the prompts it calls for sent.
"""
# Imports
import re
import time
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING

from clairechan.claude_code import Choice
from clairechan.hub import deliveries, queues, to_client
from clairechan.hub.round_table import wording
from clairechan.hub.store import Conversation
from clairechan.hub.store.prompts import HELD, SENT, TAKEN, WAITING
from clairechan.hub.store.round_tables import RoundTable, Seat, TableEntry, TableList
from clairechan.hub.store.turns import Step

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
ORIGIN: str = "table"
""" Who writes the prompts of a table, as the history of a conversation tells it. """
SILENT: str = "It ended its turn without writing on the table."
PROPOSE_TOOL: re.Pattern[str] = re.compile(r"(?:__|\.)round_table_propose$")
""" The tool a conversation proposes a table by, as Claude Code, then Codex, name it. """
type Asked = tuple[str, str]
""" A prompt to send: its conversation and its text. """


# Functions
def listing(hub: Hub) -> TableList:
	return TableList(tables=[TableEntry.of(table) for table in hub.store.round_tables()])


async def settle(hub: Hub, table: RoundTable, asked: Sequence[Asked] = ()) -> None:
	""" Keeps a table as it was just changed, tells the clients, then sends what was `asked` and what the table is due to ask. """
	known = {*table.conversations, table.convener}
	prompts = [*asked, *due(hub, table)]
	hub.store.save_round_table(table)
	await hub.broadcast(listing(hub))
	for made in filter(None, map(hub.store.conversation, {*table.conversations, table.convener} - known)):
		await hub.broadcast(to_client.changed(made))
	for conversation_id, text in prompts:
		if conversation := hub.store.conversation(conversation_id):
			await deliveries.keep(hub, conversation, text, origin=ORIGIN)
			await deliveries.advance(hub, conversation_id)


def due(hub: Hub, table: RoundTable) -> list[Asked]:
	""" Has each voice that rests write the round it owes, and the convener go on once none owes any. """
	if table.stopped or not table.round:
		return []
	prompts: list[Asked] = []
	for seat in table.seated:
		if not (seat.running or seat.failed or seat.done >= table.round):
			seat.conversation = conversation_of(hub, table, seat)
			ask(table, seat, seat.done + 1)
			prompts.append((seat.conversation, round_of(hub, table, seat)))

	wrote = any(seat.points for seat in table.seated)
	if wrote and table.told != table.round and not any(seat.running for seat in table.seated):
		table.told = table.round
		prompts.append((convener_of(hub, table), wording.between(table) if table.round == 1 else wording.debated(table)))
	return prompts


def ask(table: RoundTable, seat: Seat, round_number: int) -> None:
	""" A voice writes from now, and the convener is told again once the table rests. """
	seat.running, seat.asked, seat.nudged, table.told = round_number, time.time(), False, 0


def round_of(hub: Hub, table: RoundTable, seat: Seat) -> str:
	""" What a voice is asked for the round it starts, which it writes from nothing. """
	if seat.running == 1:
		seat.points = []
		return wording.first_round(table, seat, folder_of(hub, table))
	seat.answers, seat.priorities = [], []
	return wording.second_round(table, seat)


def folder_of(hub: Hub, table: RoundTable) -> str:
	convener = hub.store.conversation(table.convener)
	return table.folder or (convener.cwd if convener else "")


def conversation_of(hub: Hub, table: RoundTable, seat: Seat) -> str:
	""" The conversation of a voice, made when it has none or when the user deleted it. """
	if hub.store.conversation(seat.conversation):
		return seat.conversation
	conversation = new_conversation(hub, table, f"{seat.name}, {table.title}")
	choice = Choice.offered(seat.model, seat.effort)
	conversation.model, conversation.effort = choice.model, choice.effort
	hub.store.save(conversation)
	table.conversations.append(conversation.id)
	return conversation.id


def convener_of(hub: Hub, table: RoundTable) -> str:
	""" The conversation that moderates the table, a new one when the table has none or when the user deleted it. """
	if not hub.store.conversation(table.convener):
		table.convener = new_conversation(hub, table, table.title).id
	return table.convener


def new_conversation(hub: Hub, table: RoundTable, title: str) -> Conversation:
	conversation = hub.store.create(title)
	conversation.runner, conversation.cwd = table.runner, folder_of(hub, table)
	# The PC would take it back from the server, away from the folder it reads
	conversation.pinned = table.runner == "server"
	hub.store.save(conversation)
	return conversation


async def start(hub: Hub, table: RoundTable, facts: str = "") -> None:
	""" Launches the debate, opens its second round with the `facts` the voices lacked, or goes on after a stop.

	Raises:
		ValueError: The voices still write, or already answered one another.
	"""
	match table.stage:
		case _ if table.stopped:
			table.stopped = False
		case "proposed" if len(table.seated) < 2:
			raise ValueError("a debate takes two voices at least")
		case "proposed":
			table.round = 1
		case "between":
			table.round, table.new_facts = 2, facts
		case stage:
			raise ValueError(f"nothing to start, the debate is at the stage {stage}")
	await settle(hub, table)


async def stop(hub: Hub, table: RoundTable) -> None:
	""" Stops the debate with the turns of its voices. What they laid on the table stays. """
	running = [seat for seat in table.seated if seat.running]
	table.stopped = True
	for seat in running:
		seat.running = 0
	await settle(hub, table)
	await halt(hub, [seat.conversation for seat in running])


async def halt(hub: Hub, conversations: Sequence[str]) -> None:
	""" Stops the turns of voices that are asked nothing more, and drops what waits for them. """
	for conversation in filter(None, map(hub.store.conversation, conversations)):
		hub.store.end_prompts(conversation.id, WAITING)
		if conversation.id in hub.busy:
			await deliveries.stop(hub, conversation)
		else:
			await queues.tell_queue(hub, conversation.id)


async def relaunch(hub: Hub, table_id: str, letter: str) -> None:
	""" Asks a voice once more for the round it writes, failed or ended last. """
	table = hub.store.round_table(table_id)
	if table.stopped or not table.round:
		raise ValueError("the debate does not run")
	if table.seat(letter).running:
		await halt(hub, [table.seat(letter).conversation])

	# Read again, as the table went on while the turn was being stopped
	table = hub.store.round_table(table_id)
	seat = table.seat(letter)
	if not seat.running and not seat.failed:
		seat.done -= 1
	seat.running, seat.failed = 0, ""
	await settle(hub, table)


async def synthesis(hub: Hub, table: RoundTable) -> None:
	""" Has the convener write the synthesis from what the voices wrote so far. """
	table.told = table.round
	await settle(hub, table, [(convener_of(hub, table), wording.debated(table))])


async def follow(hub: Hub, conversation_id: str, step: Mapping[str, object]) -> None:
	""" Follows a step a machine told of a conversation: the one that proposed a table convenes it, and a turn that ends
	may be that of a voice. """
	match step:
		case {"kind": "tool", "tool": str(tool), "input": {"title": str(title)}} if PROPOSE_TOOL.search(tool):
			await convened(hub, conversation_id, title.strip())
		case {"kind": "reply" | "failed" | "died"}:
			await rest(hub)
		case _:
			pass


async def convened(hub: Hub, conversation_id: str, title: str) -> None:
	""" A conversation called `round_table_propose`: its table, which the call could not tell whose it is, takes it as convener. """
	for table in hub.store.round_tables():
		if table.title == title and not table.convener:
			table.convener = conversation_id
			await settle(hub, table)
			return


async def rest(hub: Hub) -> None:
	""" Goes on from the voices whose turn ended, as their machine tells it: by a reply, then by the receipt of its prompts. """
	running = [seat.conversation for table in hub.store.round_tables() for seat in table.seated if seat.running]
	for conversation_id in running:
		if end := ended(hub, conversation_id):
			# Read as it is now, the table having gone on with the voice before
			table, seat = hub.store.seated_at(conversation_id) or (None, None)
			if table and seat and seat.running and end.at >= seat.asked:
				await rested(hub, table, seat, "" if end.kind == "reply" else end.text or deliveries.CUT_AGAIN)


def ended(hub: Hub, conversation_id: str) -> Step | None:
	""" What ended the last turn of a conversation, None while it runs or while a prompt is on its way there. """
	if conversation_id in hub.busy or hub.store.prompts(conversation_id, WAITING, SENT, TAKEN, HELD):
		return None
	return next(iter(hub.store.steps(conversation_id, 0, ("reply", "failed", "died"), 1)), None)


async def rested(hub: Hub, table: RoundTable, seat: Seat, failure: str) -> None:
	""" The round of a voice is over once it wrote on the table, and it is told once when it did not. """
	asked: list[Asked] = []
	if seat.wrote:
		seat.done, seat.running = max(seat.done, seat.running), 0
	elif failure or seat.nudged:
		seat.failed, seat.running = failure or SILENT, 0
	else:
		seat.nudged, seat.asked = True, time.time()
		asked.append((seat.conversation, wording.nudge(seat)))
	await settle(hub, table, asked)

