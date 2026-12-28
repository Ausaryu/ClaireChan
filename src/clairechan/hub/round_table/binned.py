""" The bin of the round tables: a deleted one waits there with the conversations of its voices, until it is restored or forgotten. """
# Imports
import time
from typing import TYPE_CHECKING

from clairechan.hub import clients, from_client
from clairechan.hub.round_table import course
from clairechan.hub.store.map_history import BIN_S
from clairechan.hub.store.round_tables import RoundTable

if TYPE_CHECKING:
	from clairechan.hub.server import Hub


# Functions
async def put(hub: Hub, table_id: str) -> None:
	""" Puts a table in the bin, which stops the voices that write. """
	table = in_use(hub, table_id)
	table.deleted = time.time()
	await (course.stop if any(seat.running for seat in table.seated) else course.settle)(hub, table)


async def restore(hub: Hub, table_id: str) -> None:
	table = hub.store.round_table(table_id)
	table.deleted = 0
	await course.settle(hub, table)


def in_use(hub: Hub, table_id: str) -> RoundTable:
	""" A table that can be changed.

	Raises:
		KeyError:   There is no such table.
		ValueError: It is in the bin.
	"""
	table = hub.store.round_table(table_id)
	if table.deleted:
		raise ValueError("the user put this round table in the bin")
	return table


async def forget_old(hub: Hub) -> None:
	""" Forgets the tables in the bin for `BIN_S`, with the conversations of their voices. Those that convened them stay. """
	old = [table for table in hub.store.round_tables() if 0 < table.deleted < time.time() - BIN_S]
	for table in old:
		for conversation in filter(None, map(hub.store.conversation, table.conversations)):
			await clients.on_conversation(hub, conversation, from_client.Delete(conversation=conversation.id))
		hub.store.forget_round_table(table.id)
	if old:
		await hub.broadcast(course.listing(hub))

