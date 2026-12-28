""" The round tables: voices of different experience, each a conversation of its own on the model picked for it, debate a question
the user decides. The PWA shows the table and the messages that cross it, and changes it by the requests below.

`seats.py` says who sits at a table, `course.py` whom it asks to write and when, `laid.py` what is laid on it,
`tools.py` gives the sessions their part of it over MCP and `wording.py` holds what they are told.
"""
# Imports
from collections.abc import Callable
from typing import TYPE_CHECKING, assert_never, dataclass_transform

import msgspec
from fastapi import APIRouter, Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse
from starlette.requests import HTTPConnection

from clairechan.hub import clients, deliveries, from_client, security
from clairechan.hub.maps import client_of
from clairechan.hub.round_table import course, laid, seats, wording
from clairechan.hub.store import Device
from clairechan.hub.store.round_tables import RoundTable

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
REQUEST_BYTES: int = 200_000
""" The largest request, whose facts are the user's to write. """


# Classes
# Pyright reads `frozen` of a class where it is written, not of its subclasses, which msgspec makes frozen too
@dataclass_transform(frozen_default=True)
class Asked(msgspec.Struct, frozen=True, tag_field="kind"):
	""" What the user does at a table. """


class Amend(Asked, tag="amend"):
	""" Words the question or the facts another way, before the debate. """
	question: str
	facts: str


class Start(Asked, tag="start"):
	facts: str = ""


class Stop(Asked, tag="stop"):
	pass


class Synthesis(Asked, tag="synthesis"):
	pass


class Say(Asked, tag="say"):
	text: str
	to: str = ""


class Decide(Asked, tag="decide"):
	decided: list[str]
	word: str = ""


class Add(Asked, tag="add"):
	voice: seats.Voice


class Change(Asked, tag="change"):
	seat: str
	voice: seats.Voice


class Remove(Asked, tag="remove"):
	seat: str


class Relaunch(Asked, tag="relaunch"):
	seat: str


class Act(msgspec.Struct, frozen=True):
	do: Amend | Start | Stop | Synthesis | Say | Decide | Add | Change | Remove | Relaunch


class Convene(msgspec.Struct, frozen=True):
	""" The subject of a table to prepare, by a new conversation on the machine picked, if any. """
	subject: str
	runner: str = ""


class Shown(msgspec.Struct, frozen=True):
	""" A table as the page shows it. """
	table: RoundTable
	asking: list[str]
	""" The letters of the voices that wait for the user to answer a request in their conversation. """
	models: list[str]
	""" The models at hand for its voices. """


# Functions
async def on_act(hub: Hub, table: RoundTable, act: Act) -> None:
	""" Does what the user asked at a table.

	Raises:
		KeyError:   The table has no such voice.
		ValueError: The debate is not where this can be done, for the reason it tells.
	"""
	match act.do:
		case Amend(question=question, facts=facts):
			if table.round:
				raise ValueError("the voices already wrote on this question")
			table.question, table.facts = question.strip(), facts.strip()
			await course.settle(hub, table)
		case Start(facts=facts):
			await course.start(hub, table, facts)
		case Stop():
			await course.stop(hub, table)
		case Synthesis():
			await course.synthesis(hub, table)
		case Say(text=text, to=to):
			await laid.say(hub, table, text, to)
		case Decide(decided=decided, word=word):
			await laid.decide(hub, table, decided, word)
		case Add(voice=voice):
			await seats.add(hub, table, voice)
		case Change(seat=letter, voice=voice):
			await seats.change(hub, table, letter, voice)
		case Remove(seat=letter):
			await seats.remove(hub, table, letter)
		case Relaunch(seat=letter):
			await course.relaunch(hub, table.id, letter)
		case _:
			assert_never(act.do)


def add_tables(app: FastAPI, authorize: Callable[[HTTPConnection, str], Device | None], hub: Hub) -> None:
	""" Where the PWA has a table prepared, reads it, changes it and deletes it.
	A request answers 409 with the reason when the debate is not where it applies. """
	router = APIRouter(dependencies=[Depends(client_of(authorize))])

	@router.post("/api/tables")
	async def convene(request: Request) -> Response:
		asked = await security.decoded(request, REQUEST_BYTES, Convene)
		if isinstance(asked, Response):
			return asked
		prompt = wording.CONVENE.format(subject=asked.subject.strip())
		conversation = await deliveries.take(hub, from_client.Prompt(text=prompt, runner=asked.runner))
		await deliveries.advance(hub, conversation)
		return JSONResponse({"conversation": conversation})

	@router.get("/api/tables/{table_id}")
	async def read(table_id: str) -> Response:
		try:
			table = hub.store.round_table(table_id)
		except KeyError:
			return JSONResponse({"error": "no such table"}, status_code=404)
		asking = [
			seat.letter for seat in table.seated
			if seat.conversation in hub.busy and hub.store.open_asks(seat.conversation, hub.store.turn_start(seat.conversation).id)
		]
		shown = Shown(table, asking, seats.models(hub, table.runner))
		return Response(msgspec.json.encode(shown), media_type="application/json", headers={"Cache-Control": "no-store"})

	@router.post("/api/tables/{table_id}")
	async def act(table_id: str, request: Request) -> Response:
		asked = await security.decoded(request, REQUEST_BYTES, Act)
		if isinstance(asked, Response):
			return asked
		try:
			await on_act(hub, hub.store.round_table(table_id), asked)
		except KeyError as error:
			return JSONResponse({"error": str(error.args[0])}, status_code=404)
		except ValueError as error:
			return JSONResponse({"error": str(error)}, status_code=409)
		return Response(status_code=204)

	@router.delete("/api/tables/{table_id}")
	async def delete(table_id: str) -> Response:
		""" Deletes a table with the conversations of its voices. The one that convened it stays. """
		made = [name for entry in course.listing(hub).tables if entry.id == table_id for name in entry.conversations]
		hub.store.delete_round_table(table_id)
		for conversation in filter(None, map(hub.store.conversation, made)):
			await clients.on_conversation(hub, conversation, from_client.Delete(conversation=conversation.id))
		await hub.broadcast(course.listing(hub))
		return Response(status_code=204)

	app.include_router(router)

