""" The prompts waiting for a turn or a runner, which the clients see and may cancel. """
# Imports
import asyncio
import uuid
from typing import TYPE_CHECKING

from clairechan.hub import becoming, deliveries, placement, to_client
from clairechan.hub.store import Conversation
from clairechan.hub.store.prompts import DONE, HELD, ONCE_MADE, PAUSED, SENT, TAKEN, WAITING, Prompt
from clairechan.hub_protocol import to_runner
from clairechan.hub_protocol.events import echoes

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
QUEUED: tuple[str, ...] = (HELD, WAITING, PAUSED)
""" The states of the prompts that wait, which the user may still cancel. """


# Functions
def wait_for_runner(hub: Hub, conversation: Conversation) -> None:
	""" The conversation's prompts wait for the runner that holds it while it is away, the clients told it is late after `grace`. """
	if conversation.id not in hub.waits and conversation.id not in hub.late:
		hub.waits[conversation.id] = asyncio.create_task(release_later(hub, conversation.id))


async def release_later(hub: Hub, conversation_id: str) -> None:
	""" Once `grace` passed, tells the clients the runner is late, its queue still waiting for it. """
	await asyncio.sleep(hub.grace)
	hub.waits.pop(conversation_id, None)
	conversation = hub.store.conversation(conversation_id)
	if conversation and conversation.runner not in hub.runners:
		hub.late.add(conversation_id)
		await tell_queue(hub, conversation_id)
		hub.copying.late(conversation_id)
	elif conversation_id not in hub.busy:
		await deliveries.release(hub, conversation_id)


async def resume_queues(hub: Hub, runner: str) -> None:
	""" Sends a runner that came back the prompts that waited for it. """
	for conversation_id in {prompt.conversation: 0 for prompt in hub.store.prompts("", WAITING)}:
		conversation = hub.store.conversation(conversation_id)
		if conversation and placement.place(hub, conversation) == runner and conversation_id not in hub.busy:
			if wait := hub.waits.pop(conversation_id, None):
				wait.cancel()
			await deliveries.hurry(hub, conversation_id)


async def hold(hub: Hub, conversation_id: str, text: str, key: int) -> None:
	""" Shows a prompt a runner holds during a turn, such as one said to the PC, until its session takes it.
	Cancelled here, the runner is told to drop it by its `key`. """
	hub.store.add_prompt(Prompt(uuid.uuid4().hex, conversation_id, text, state=HELD, key=key))
	await tell_queue(hub, conversation_id)


async def took(hub: Hub, conversation_id: str, kind: str, text: str = "") -> None:
	""" Drops the held prompts the session took: all of them once its turn ended, else the one a turn started with,
	even if the user stopped the turn before it just then. """
	held: list[Prompt] = []
	if kind == "prompt":
		held = [each for each in hub.store.prompts(conversation_id, *QUEUED) if each.key and echoes(text, each.text)][:1]
	elif kind in ("reply", "failed", "died"):
		held = hub.store.prompts(conversation_id, HELD)
	for prompt in held:
		hub.store.set_prompt(prompt, DONE)
	if held:
		await tell_queue(hub, conversation_id)


async def unqueue(hub: Hub, conversation_id: str, number: int) -> None:
	""" Drops a waiting prompt, which the runner that holds it is told. """
	conversation = hub.store.conversation(conversation_id)
	for prompt in hub.store.prompts(conversation_id, *QUEUED):
		if conversation and prompt.number == number:
			held = prompt.state == HELD
			hub.store.cancel_prompt(prompt)
			if held:
				await hub.tell_runner(conversation, to_runner.Unqueue(conversation=conversation_id, key=prompt.key))
	await tell_queue(hub, conversation_id)


async def tell_queue(hub: Hub, conversation_id: str) -> None:
	""" Tells the clients the conversation's queue, and whether its runner is late: an emptied queue waits for it no more. """
	if not hub.store.prompts(conversation_id, WAITING):
		hub.late.discard(conversation_id)
		if wait := hub.waits.pop(conversation_id, None):
			wait.cancel()
	await hub.broadcast(to_client.Queue(
		conversation=conversation_id, items=queue_of(hub, conversation_id),
		late=conversation_id in hub.late, busy=conversation_id in hub.busy,
	))


def queue_of(hub: Hub, conversation_id: str) -> list[to_client.Queued]:
	""" What a client is shown below a conversation's thread: the prompts that wait.
	Those that left are in its history, but for a sister session's, shown here until they come among its steps. """
	conversation = hub.store.conversation(conversation_id)
	shown = (*QUEUED, SENT, TAKEN) if conversation and conversation.child else QUEUED
	return [
		to_client.Queued(
			id=prompt.number, prompt=prompt.id, text=prompt.text, images=prompt.images,
			state=prompt.state, at=prompt.since, why=prompt.why,
		) for prompt in hub.store.prompts(conversation_id, *shown)
	]


async def follow_turn(hub: Hub, conversation_id: str, kind: str, runner: str, text: str = "") -> None:
	""" Keeps track of the conversation's running turn at a step of this `kind` and `text`, and sends its queue there,
	or once the turn ended. """
	# A machine that gives receipts told already which prompts the turn answered
	if kind in ("reply", "failed") and runner not in hub.receipts:
		hub.store.end_prompts(conversation_id, TAKEN)
	if kind in ("prompt", "said", "tool", "died"):
		hub.ended.discard(conversation_id)
	if kind == "prompt":
		hub.busy[conversation_id] = runner
	elif kind in ("reply", "failed", "died"):
		hub.after_turn.discard(conversation_id)
		hub.stopping.pop(conversation_id, None)
		if kind != "died" and hub.store.prompts(conversation_id, TAKEN):
			hub.ended.add(conversation_id)
		else:
			hub.busy.pop(conversation_id, None)
			await becoming.retry(hub, conversation_id)
	await took(hub, conversation_id, kind, text)
	if kind == "failed" and hub.changing.pop(conversation_id, None):
		hub.store.end_prompts(conversation_id, ONCE_MADE)
	if kind in ("said", "tool", "reply", "failed", "died") and conversation_id not in hub.after_turn:
		await deliveries.release(hub, conversation_id)


async def forget_turns(hub: Hub, runner: str) -> None:
	""" The turns a runner ran are lost with it, and its background commands. What it gave no receipt of waits again. """
	for conversation_id in list(hub.live):
		if (conversation := hub.store.conversation(conversation_id)) and conversation.runner == runner:
			del hub.live[conversation_id]
	for conversation_id in [conversation for conversation, by in hub.busy.items() if by == runner]:
		del hub.busy[conversation_id]
		hub.after_turn.discard(conversation_id)
		hub.ended.discard(conversation_id)
		await took(hub, conversation_id, "died")

	for prompt in hub.store.prompts("", WAITING, SENT):
		conversation = hub.store.conversation(prompt.conversation)
		if conversation and conversation.runner == runner:
			if prompt.state == SENT:
				await deliveries.take_back(hub, prompt)
			wait_for_runner(hub, conversation)

