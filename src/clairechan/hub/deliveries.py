""" The way of a prompt from a client to its session. The hub keeps it until its machine gives a receipt: it waits for the running turn
or for a machine that is away, and goes again when it was lost on the way or refused, so that it arrives once, whatever breaks. """
# Imports
import logging
import time
import uuid
from collections.abc import Sequence
from typing import TYPE_CHECKING

import msgspec

from clairechan.hub import becoming, from_client, placement, queues, to_client
from clairechan.hub.store import Conversation
from clairechan.hub.store.prompts import DONE, PAUSED, SENT, TAKEN, WAITING, Prompt
from clairechan.hub_protocol import to_runner
from clairechan.hub_protocol.receipts import Taken, Untaken

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.hub")
RETRY_S: tuple[float, ...] = (5, 15, 60, 300)
""" The waits before a prompt goes again to a machine that could not give it to its session, the last one repeated. """
LOST_S: float = 120.0
""" How long a connected machine has to give its receipt, longer than it takes to type into the terminal of a sister session,
and how long a prompt typed there has to show among the steps of that session once at rest. """
STOP_S: float = 20.0
""" How long a stopped turn has to end before what waits for it goes anyway. """
CUT_AGAIN: str = "Its session stopped twice before it answered."


# Functions
async def take(hub: Hub, message: from_client.Prompt, *, by_user: bool = False) -> str:
	""" Keeps a prompt of a client, for `advance` to send, and gives its conversation.
	The hub may have it already, from a page that missed its answer and sends it again. """
	if message.id and (known := hub.store.prompt(message.id)):
		return known.conversation
	# Nothing is awaited until the prompt is kept, as the connection the page left may bring it at the same time
	conversation = hub.store.conversation(message.conversation) or placement.create(hub, message)
	if message.text != to_runner.CLEAR or conversation.child:
		await keep(hub, conversation, message.text, message.images, message.id, by_user=by_user)
		if conversation.id != message.conversation:
			await hub.broadcast(to_client.changed(conversation))
		return conversation.id

	hub.store.add_prompt(Prompt(message.id or uuid.uuid4().hex, conversation.id, state=DONE))
	if conversation.id in hub.busy:
		await hub.broadcast(to_client.Error(conversation=conversation.id, text="It runs a turn: clear it once done."))
	else:
		await placement.clear(hub, conversation)
	return conversation.id


async def keep(
	hub: Hub, conversation: Conversation, text: str, images: Sequence[to_runner.Picture] = (), prompt_id: str = "", origin: str = "",
	*, by_user: bool = False,
) -> None:
	""" Keeps a prompt behind those that wait in its conversation. It takes the place of the one the hub would send
	once the limits of its plan reset. """
	names = hub.store.keep_pictures(images)
	hub.store.add_prompt(Prompt(prompt_id or uuid.uuid4().hex, conversation.id, text, names, origin=origin, by_user=by_user))
	if len(names) < len(images):
		await hub.broadcast(to_client.Error(conversation=conversation.id, text="A picture could not be read."))
	if conversation.resume_at:
		conversation.resume_at = 0
		hub.store.save(conversation)
		await hub.broadcast(to_client.changed(conversation))


async def advance(hub: Hub, conversation_id: str) -> None:
	""" Sends what waits in a conversation unless it runs a turn, and tells the clients what goes on waiting. """
	if conversation_id in hub.busy or not await release(hub, conversation_id):
		await queues.tell_queue(hub, conversation_id)


async def release(hub: Hub, conversation_id: str) -> bool:
	""" Sends the prompts that wait in a conversation, in the order they came, and says whether one left. """
	if conversation_id in hub.releasing:
		return False
	hub.releasing.add(conversation_id)
	left = False
	try:
		while prompt := first(hub, conversation_id):
			try:
				if not await placement.send(hub, prompt):
					break
			except Exception as error:
				LOG.exception("A prompt of the conversation %s could not be sent", conversation_id[:8])
				await postpone(hub, prompt, str(error))
				break
			left = True
	finally:
		hub.releasing.discard(conversation_id)
	if left:
		await queues.tell_queue(hub, conversation_id)
	return left


def first(hub: Hub, conversation_id: str) -> Prompt | None:
	""" The next prompt a conversation may be sent. A sister session gets one at a time, as each takes seconds to type. """
	if conversation_id in hub.changing:
		return None
	conversation, prompts = hub.store.conversation(conversation_id), hub.store.prompts(conversation_id, WAITING, SENT)
	if conversation and conversation.child and any(prompt.state == SENT for prompt in prompts):
		return None
	waiting = next((prompt for prompt in prompts if prompt.state == WAITING), None)
	return waiting if waiting and waiting.due <= time.time() else None


async def take_back(hub: Hub, prompt: Prompt, why: str = "") -> None:
	""" A prompt that left did not reach its session, for the reason `why` when it is known: it waits again, out of the history. """
	if prompt.event:
		hub.store.delete_event(prompt.event)
		if conversation := hub.store.conversation(prompt.conversation):
			await hub.broadcast(msgspec.structs.replace(to_client.changed(conversation), rewritten=True))
	if prompt.opens:
		hub.busy.pop(prompt.conversation, None)
	prompt.event, prompt.opens, prompt.why = 0, False, why
	hub.store.set_prompt(prompt, WAITING)
	await queues.tell_queue(hub, prompt.conversation)


async def on_taken(hub: Hub, runner: str, message: Taken) -> None:
	""" A machine has these prompts. The first of these messages of a connection names all of them:
	what it lacks of those sent before leaves again, with what waited for it. """
	arriving = runner in hub.arriving
	for prompt in hub.store.prompts():
		if (conversation := hub.store.conversation(prompt.conversation)) and conversation.runner == runner:
			await settle(hub, conversation, prompt, message, arriving=arriving)
	if arriving:
		hub.arriving.discard(runner)
		await queues.resume_queues(hub, runner)


async def settle(hub: Hub, conversation: Conversation, prompt: Prompt, message: Taken, *, arriving: bool) -> None:
	""" Brings a prompt to where its machine says it is, `arriving` when it names all it has. """
	if prompt.id in message.done:
		await taken(hub, conversation, prompt, DONE)
	elif prompt.id in message.prompts:
		await taken(hub, conversation, prompt, TAKEN)
	elif prompt.state == TAKEN and (prompt.id in message.cut or (arriving and not conversation.child)):
		await cut(hub, prompt)
	elif prompt.state == SENT and arriving:
		await take_back(hub, prompt)


async def taken(hub: Hub, conversation: Conversation, prompt: Prompt, state: str) -> None:
	""" The machine of a prompt has it, and answered it when it is `DONE`. """
	# Taken back as its machine went away with it
	if not conversation.child and not prompt.event:
		await placement.show(hub, conversation, prompt)
	if state == TAKEN and not conversation.child:
		hub.busy[conversation.id] = conversation.runner
	prompt.why = ""
	hub.store.set_prompt(prompt, state)
	# Told after the reply that answered it
	if over := conversation.id in hub.ended and not hub.store.prompts(conversation.id, TAKEN):
		hub.ended.discard(conversation.id)
		hub.busy.pop(conversation.id, None)
	await queues.tell_queue(hub, conversation.id)
	if over:
		await becoming.retry(hub, conversation.id)
	if over or conversation.child:
		await release(hub, conversation.id)


async def cut(hub: Hub, prompt: Prompt) -> None:
	""" The agent of a prompt stopped before it answered: it is sent once more, then again when the user says so,
	as it may be what stops it. """
	prompt.why = CUT_AGAIN if prompt.again else ""
	prompt.again, prompt.event = True, 0
	hub.store.set_prompt(prompt, PAUSED if prompt.why else WAITING)
	await advance(hub, prompt.conversation)


async def on_untaken(hub: Hub, message: Untaken) -> None:
	prompt = hub.store.prompt(message.prompt)
	if prompt and prompt.state in (SENT, TAKEN):
		await postpone(hub, prompt, message.text)


async def postpone(hub: Hub, prompt: Prompt, why: str) -> None:
	""" Takes back a prompt that could not be given to its session, to try again after a wait. """
	prompt.due = time.time() + RETRY_S[min(prompt.tries, len(RETRY_S) - 1)]
	prompt.tries += 1
	await take_back(hub, prompt, why)


async def hurry(hub: Hub, conversation_id: str) -> None:
	""" Sends at once what a conversation refused, which now takes it: a permission it waited for was answered. """
	for prompt in hub.store.prompts(conversation_id, WAITING):
		prompt.due = 0
		hub.store.set_prompt(prompt, WAITING)
	await advance(hub, conversation_id)


async def retry(hub: Hub) -> None:
	""" Sends again what is due: what a machine refused, or lost, or what waits for a turn that does not end once stopped. """
	now = time.time()
	for conversation_id in [name for name, at in hub.stopping.items() if name in hub.after_turn and now - at > STOP_S]:
		del hub.stopping[conversation_id]
		hub.after_turn.discard(conversation_id)
		hub.busy.pop(conversation_id, None)
	# A machine that stopped meanwhile never says what became of the change
	hub.changing = {name: at for name, at in hub.changing.items() if now - at < LOST_S}

	for prompt in hub.store.prompts("", SENT, TAKEN):
		conversation = hub.store.conversation(prompt.conversation)
		if not conversation or conversation.runner not in hub.runners or now - prompt.since < LOST_S:
			continue
		if prompt.state == SENT:
			await take_back(hub, prompt)
		elif conversation.child and conversation.child != "running":
			await unread(hub, prompt)

	for conversation_id in {prompt.conversation for prompt in hub.store.prompts("", WAITING)} - hub.busy.keys():
		await release(hub, conversation_id)


async def unread(hub: Hub, prompt: Prompt) -> None:
	""" A sister session ended its turn without a prompt typed into it among its steps: its machine is asked once more,
	which types it again only if the session never read it. A command never shows there. """
	conversation = hub.store.conversation(prompt.conversation)
	if prompt.again or prompt.text.startswith("/") or not conversation or conversation.runner not in hub.receipts:
		hub.store.set_prompt(prompt, DONE)
		await queues.tell_queue(hub, prompt.conversation)
	else:
		prompt.again = True
		await take_back(hub, prompt)


async def stop(hub: Hub, conversation: Conversation) -> None:
	""" Stops the conversation's turn. What waited for it stays, for the user to send or cancel. """
	for prompt in hub.store.prompts(conversation.id, *queues.QUEUED):
		hub.store.set_prompt(prompt, PAUSED)
	await interrupt(hub, conversation)
	await queues.tell_queue(hub, conversation.id)


async def send_now(hub: Hub, conversation: Conversation) -> None:
	""" Interrupts the running turn, whose end sends what waits, or sends it at once when nothing runs. """
	for prompt in hub.store.prompts(conversation.id, *queues.QUEUED):
		# Its machine, which holds it for a turn of its own, would give it too
		if prompt.state == queues.HELD:
			await hub.tell_runner(conversation, to_runner.Unqueue(conversation=conversation.id, key=prompt.key))
		prompt.due = 0
		hub.store.set_prompt(prompt, WAITING)
	if conversation.id in hub.busy:
		hub.after_turn.add(conversation.id)
		await interrupt(hub, conversation)
	await advance(hub, conversation.id)


async def interrupt(hub: Hub, conversation: Conversation) -> None:
	# A terminal session, which no runner holds even on a machine that has one, is stopped by its next hook
	hub.stopping[conversation.id] = time.time()
	await hub.tell_runner(conversation, to_runner.Stop(conversation=conversation.id))

