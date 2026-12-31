""" The servers of the user's Discord bot, which a paired device reads and writes in. The bot runs beside the hub or on the PC, as
the user picks: through the PC, the hub writes nothing there and keeps nothing.

Strangers wrote what goes through here. A file reaches the page as bytes to save, or as one of the picture types it may draw.
"""
# Imports
import asyncio
import uuid
from collections.abc import Callable
from typing import TYPE_CHECKING, Annotated, assert_never

import msgspec
from fastapi import FastAPI, Query, Request, Response
from fastapi.responses import JSONResponse
from starlette.requests import HTTPConnection

from clairechan.discord_bot.refusals import RefusedError
from clairechan.hub import security
from clairechan.hub.discord import choices, pages
from clairechan.hub.store import Device
from clairechan.hub_protocol import discord, to_hub

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
ANSWER_S: float = 65.0
""" How long the PC may take, a little more than the 60 s its bot has to fetch a file. """
PICTURES: frozenset[str] = frozenset({"image/png", "image/jpeg", "image/gif", "image/webp"})
""" The types the page draws. An SVG is not one, as it may hold a script. """
WORDS_CHARS: int = 200
CHOICE_BYTES: int = 12 * 1024 * 1024
""" The largest choice read: a message with 8 MB of files in base64. """
PRIVATE: dict[str, str] = {"Cache-Control": "no-store"}
SAVED: dict[str, str] = {
	**PRIVATE, "Content-Disposition": "attachment", "X-Content-Type-Options": "nosniff",
	"Content-Security-Policy": "default-src 'none'; sandbox",
}
""" The headers of a file, which no browser then runs, even opened at its address. """
Id = Annotated[int, Query(ge=0, lt=2**63)]


# Functions
def add_discord(app: FastAPI, authorize: Callable[[HTTPConnection, str], Device | None], hub: Hub) -> None:
	async def asked(connection: HTTPConnection, what: discord.Ask) -> Response:
		if not authorize(connection, "client"):
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		if hub.discord.kept.now.server:
			return response(await pages.answer(hub.discord, what))
		return await from_pc(hub, what)

	@app.get("/api/discord/rooms")
	async def rooms(connection: HTTPConnection) -> Response:
		return await asked(connection, discord.ListRooms())

	@app.get("/api/discord/messages")
	async def messages(
		connection: HTTPConnection, room: Id = 0, before: Id = 0, words: Annotated[str, Query(max_length=WORDS_CHARS)] = "",
	) -> Response:
		return await asked(connection, discord.ReadRoom(room, before, words))

	@app.get("/api/discord/file")
	async def file(connection: HTTPConnection, message: Id, file: Id) -> Response:
		return await asked(connection, discord.OpenFile(message, file))

	@app.get("/api/discord/members")
	async def members(connection: HTTPConnection, room: Id) -> Response:
		return await asked(connection, discord.ListMembers(room))

	@app.get("/api/discord/avatar")
	async def avatar(connection: HTTPConnection, user: Id) -> Response:
		return await asked(connection, discord.OpenAvatar(user))

	@app.get("/api/discord/state")
	async def state(connection: HTTPConnection) -> Response:
		if not authorize(connection, "client"):
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		return Response(msgspec.json.encode(choices.state(hub.discord)), media_type="application/json", headers=PRIVATE)

	@app.get("/api/discord/people")
	async def people(connection: HTTPConnection, words: Annotated[str, Query(max_length=WORDS_CHARS)] = "") -> Response:
		if not authorize(connection, "client"):
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		return Response(msgspec.json.encode(choices.found(hub.discord, words)), media_type="application/json", headers=PRIVATE)

	@app.post("/api/discord/choice")
	async def choice(request: Request) -> Response:
		if not authorize(request, "client"):
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		return await choose(hub, request)


async def choose(hub: Hub, request: Request) -> Response:
	""" Does what the user chose on the page, and tells why when it is refused. """
	chosen = await security.decoded(request, CHOICE_BYTES, choices.Chosen)
	if isinstance(chosen, Response):
		return chosen
	try:
		done = await choices.make(hub.discord, chosen.choice)
	except (RefusedError, KeyError, ValueError) as error:
		reason = "Nobody has this id." if isinstance(error, KeyError) else str(error)
		return JSONResponse({"error": reason}, status_code=409, headers=PRIVATE)
	return Response(msgspec.json.encode(done), media_type="application/json", headers=PRIVATE)


async def from_pc(hub: Hub, what: discord.Ask) -> Response:
	""" What a device gets of what the bot of the PC answers. """
	request = uuid.uuid4().hex
	waiting = hub.asked[request] = asyncio.get_running_loop().create_future()
	try:
		if not await hub.send_runner("pc", discord.Browse(request, what)):
			return JSONResponse({"error": "The PC is not connected."}, status_code=503)
		told = await asyncio.wait_for(waiting, ANSWER_S)
	except TimeoutError:
		return JSONResponse({"error": "The PC did not answer."}, status_code=504)
	finally:
		del hub.asked[request]

	assert isinstance(told, to_hub.Browsed)
	return response(told.answer)


def response(answer: discord.Answer) -> Response:
	""" What a device gets of what the bot answered. """
	match answer:
		case discord.Refused(reason=reason):
			return JSONResponse({"error": reason}, status_code=409, headers=PRIVATE)
		case discord.Content(media=kind, data=data):
			return Response(data, media_type=kind if kind in PICTURES else "application/octet-stream", headers=SAVED)
		case discord.Rooms() | discord.Page() | discord.Members():
			return Response(msgspec.json.encode(answer), media_type="application/json", headers=PRIVATE)
		case _:
			assert_never(answer)

