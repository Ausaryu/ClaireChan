""" The servers of the user's Discord bot, which a paired device reads through the PC: the hub writes nothing there and keeps nothing.

Strangers wrote what goes through here. A file reaches the page as bytes to save, or as one of the picture types it may draw.
"""
# Imports
import asyncio
import uuid
from collections.abc import Callable
from typing import TYPE_CHECKING, Annotated, assert_never

import msgspec
from fastapi import FastAPI, Query, Response
from fastapi.responses import JSONResponse
from starlette.requests import HTTPConnection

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
		match told.answer:
			case discord.Refused(reason=reason):
				return JSONResponse({"error": reason}, status_code=409, headers=PRIVATE)
			case discord.Content(media=kind, data=data):
				return Response(data, media_type=kind if kind in PICTURES else "application/octet-stream", headers=SAVED)
			case discord.Rooms() | discord.Page() | discord.Members():
				return Response(msgspec.json.encode(told.answer), media_type="application/json", headers=PRIVATE)
			case _:
				assert_never(told.answer)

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

