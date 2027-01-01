""" Forks and rewinds a conversation before a message of the user, whose machine cuts the session there and puts files back.

A fork is a new conversation, the first one staying as it was.
A rewind first copies the whole conversation, so that nothing said is lost, then takes the message and what followed out of it.
"""
# Imports
import asyncio
import logging
import uuid
from collections.abc import Callable
from typing import TYPE_CHECKING

import msgspec
from fastapi import FastAPI, Response
from fastapi.responses import JSONResponse
from starlette.requests import HTTPConnection
from stouputils.typing import JsonMap

from clairechan.hub import deliveries, placement, to_client
from clairechan.hub.store import Conversation, Device
from clairechan.hub_protocol import to_hub, to_runner

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.hub")
ANSWER_S: float = 90.0
""" How long the machine has to answer, which reads the session and starts Claude Code or Codex to copy it. """


# Functions
def add_branches(app: FastAPI, authorize: Callable[[HTTPConnection, str], Device | None], hub: Hub) -> None:
	""" Serves what a rewind would do to the files, the rewind, and the fork. """
	def message(connection: HTTPConnection, conversation_id: str, event: int) -> tuple[Conversation, JsonMap] | Response:
		if not authorize(connection, "client"):
			return refusal("unauthorized", 401)
		return sent_by_user(hub, conversation_id, event) or refusal("unknown message", 404)

	@app.get("/api/conversations/{conversation_id}/rewind")
	async def preview(conversation_id: str, event: int, connection: HTTPConnection) -> Response:
		if isinstance(found := message(connection, conversation_id, event), Response):
			return found
		return cannot_rewind(hub, found[0]) or answer(await ask(hub, *found, cut=False))

	@app.post("/api/conversations/{conversation_id}/rewind")
	async def rewind(conversation_id: str, event: int, title: str, connection: HTTPConnection, *, files: bool = False) -> Response:
		if isinstance(found := message(connection, conversation_id, event), Response):
			return found
		return cannot_rewind(hub, found[0]) or await rewind_of(hub, *found, title, files=files)

	@app.post("/api/conversations/{conversation_id}/fork")
	async def fork(conversation_id: str, event: int, title: str, connection: HTTPConnection) -> Response:
		if isinstance(found := message(connection, conversation_id, event), Response):
			return found
		return await fork_of(hub, *found, title)


def sent_by_user(hub: Hub, conversation_id: str, event: int) -> tuple[Conversation, JsonMap] | None:
	""" A conversation and a message the user sent it, None for anything else, a sister session's included. """
	conversation, prompt = hub.store.conversation(conversation_id), hub.store.event(event)
	if not conversation or conversation.child or not prompt or prompt["conversation"] != conversation_id:
		return None
	# The app wrote those with an origin
	return (conversation, prompt) if prompt["kind"] == "prompt" and "origin" not in prompt else None


def cannot_rewind(hub: Hub, conversation: Conversation) -> Response | None:
	if conversation.id in hub.busy:
		return refusal("It runs a turn: rewind once done.", 409)
	if conversation.runner not in hub.runners:
		return refusal("Its machine is out of reach: rewind once back.", 503)
	return None


async def rewind_of(hub: Hub, conversation: Conversation, prompt: JsonMap, title: str, *, files: bool) -> Response:
	""" Keeps the whole conversation under `title`, then takes the message and what followed out of this one. """
	# What the user sends meanwhile waits, then goes to the rewound session
	hub.busy[conversation.id] = conversation.runner
	try:
		found = await ask(hub, conversation, prompt, cut=True, restore=files)
		if not found.error and (current := hub.store.conversation(conversation.id)):
			await take_back(hub, current, prompt, found, title)
	finally:
		hub.busy.pop(conversation.id, None)
		await deliveries.advance(hub, conversation.id)
	return answer(found)


async def take_back(hub: Hub, conversation: Conversation, prompt: JsonMap, found: to_hub.Branched, title: str) -> None:
	kept = hub.store.copy(conversation, title)
	# Named even when the conversation names none, as its copy has another id
	kept.session = conversation.session or conversation.id
	hub.store.save(kept)

	hub.store.delete_events_from(conversation.id, int(prompt["id"]))
	# An empty session would resume the transcript of the conversation's own id, so a new one is a fresh uuid
	conversation.session = found.session or str(uuid.uuid4())
	hub.store.forget_context(conversation.id)
	note = {"from": kept.id, "title": kept.title, "rewound": True, "backup": found.backup}
	hub.store.add_event(conversation.id, "branched", note)
	hub.store.save(conversation)

	await hub.broadcast(to_client.changed(kept))
	await hub.broadcast(msgspec.structs.replace(to_client.changed(conversation), rewritten=True))
	await placement.restart(hub, conversation)


async def fork_of(hub: Hub, conversation: Conversation, prompt: JsonMap, title: str) -> Response:
	""" A conversation that goes on from before the message. Without its machine, its session is told the history instead. """
	found = await ask(hub, conversation, prompt, cut=True)
	if found.error:
		LOG.warning("The fork of the conversation %s is told its history: %s", conversation.id[:8], found.error)

	fork = hub.store.copy(conversation, title, before=int(prompt["id"]))
	fork.session = found.session or str(uuid.uuid4())
	hub.store.save(fork)
	hub.store.add_event(fork.id, "branched", {"from": conversation.id, "title": conversation.title, "rewound": False})
	await hub.broadcast(changed := to_client.changed(fork))
	return Response(msgspec.json.encode(changed), media_type="application/json")


async def ask(hub: Hub, conversation: Conversation, prompt: JsonMap, *, cut: bool, restore: bool = False) -> to_hub.Branched:
	""" What the machine of the conversation answers of its session, the `error` telling why when it could not. """
	request = uuid.uuid4().hex
	asked = to_runner.Branch(
		conversation=conversation.id, request=request, session=hub.store.session_at(conversation, int(prompt["id"])),
		account=conversation.account, title=conversation.title, text=str(prompt["text"]), at=float(prompt["at"]),
		cut=cut, restore=restore,
	)
	future = hub.asked[request] = asyncio.get_running_loop().create_future()
	try:
		if conversation.runner not in hub.runners or not await hub.send_runner(conversation.runner, asked):
			return to_hub.Branched(request=request, error="Its machine is out of reach: rewind once back.")
		found = await asyncio.wait_for(future, ANSWER_S)
	except TimeoutError:
		return to_hub.Branched(request=request, error="The machine did not answer.")
	finally:
		del hub.asked[request]
	assert isinstance(found, to_hub.Branched)
	return found


def answer(found: to_hub.Branched) -> Response:
	if found.error:
		return refusal(found.error, 502)
	return Response(msgspec.json.encode(found), media_type="application/json", headers={"Cache-Control": "no-store"})


def refusal(why: str, status: int) -> JSONResponse:
	return JSONResponse({"error": why}, status_code=status)

