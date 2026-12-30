""" The meetings page: a phone records one or the PC transcribes it, then its voices are told apart and its report is written.

`course.py` follows each meeting to its end, `recording.py` takes the sound of a phone, `closing.py` does what comes after it
and `from_pc.py` copies the transcriptions of the PC.
"""
# Imports
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Annotated, Literal

import msgspec
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from starlette.requests import HTTPConnection

from clairechan.hub import security
from clairechan.hub.ears import Transcriber
from clairechan.hub.maps import client_of
from clairechan.hub.meetings import from_pc
from clairechan.hub.meetings.course import SOUND_S, Meetings
from clairechan.hub.store import Device
from clairechan.hub.store.meetings import Meeting, MeetingEntry

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
REQUEST_BYTES: int = 20_000
OVER: int = 4410
""" The WebSocket close code of a meeting that takes no more sound: it is over, or was deleted. """


# Classes
class Where(msgspec.Struct, frozen=True):
	""" What records a meeting: the phone that asks, or the PC, which starts or stops as `on` says. """
	source: Literal["phone", "pc"]
	on: bool = True


class Changes(msgspec.Struct, frozen=True):
	""" What the user writes on a meeting, None for what they leave. """
	title: str | None = None
	names: dict[str, str] | None = None


class Shown(msgspec.Struct, frozen=True):
	""" A meeting as its page shows it. """
	meeting: Meeting
	sound_until: float
	""" When its sound is erased, in Unix seconds, 0 when it has none to hear. """


# Functions
async def record(meetings: Meetings, where: Where) -> Response:
	""" Starts a meeting, whose id is told when the phone that asks is to record it. """
	if where.source == "phone":
		return JSONResponse({"id": await meetings.record()})
	refused = await from_pc.ask(meetings, on=where.on)
	return JSONResponse({"error": refused}, status_code=409) if refused else JSONResponse({"id": ""})


async def change(meetings: Meetings, meeting: Meeting, changes: Changes) -> None:
	if changes.title is not None:
		meeting.title = changes.title.strip()
	if changes.names is not None:
		meeting.names = {who: name.strip() for who, name in changes.names.items() if name.strip()}
	await meetings.keep(meeting)


async def listen(meetings: Meetings, socket: WebSocket, meeting_id: str) -> None:
	""" Takes the sound of the phone that records a meeting, whose end it tells. """
	try:
		recording = meetings.recording(meeting_id)
	except (KeyError, ValueError):
		await socket.close(OVER)
		return
	try:
		if await recording.listen(socket):
			meetings.close(meeting_id)
			await socket.close()
	except WebSocketDisconnect:
		pass


async def done(changed: Awaitable[None]) -> Response:
	""" The answer to a change of a meeting: 409 with the reason when it is not where the change applies. """
	try:
		await changed
	except ValueError as error:
		return JSONResponse({"error": str(error)}, status_code=409)
	return Response(status_code=204)


def add_meetings(app: FastAPI, authorize: Callable[[HTTPConnection, str], Device | None], hub: Hub, ears: Transcriber) -> None:
	""" Where the PWA lists the meetings, records one, reads it and changes it. """
	meetings, router = hub.meetings, APIRouter(dependencies=[Depends(client_of(authorize))])
	meetings.ears = ears

	async def found(meeting_id: str) -> Meeting:
		try:
			return hub.store.meeting(meeting_id)
		except KeyError as error:
			raise HTTPException(404, "no such meeting") from error

	@router.get("/api/meetings")
	async def listing() -> Response:
		entries = [MeetingEntry.of(meeting) for meeting in hub.store.meetings() if not meeting.deleted]
		return Response(msgspec.json.encode(entries), media_type="application/json", headers={"Cache-Control": "no-store"})

	@router.post("/api/meetings")
	async def start(request: Request) -> Response:
		asked = await security.decoded(request, REQUEST_BYTES, Where)
		return asked if isinstance(asked, Response) else await record(meetings, asked)

	@router.get("/api/meetings/{meeting_id}")
	async def read(meeting: Annotated[Meeting, Depends(found)], after: int = 0) -> Response:
		# A page that follows a recording has the first lines already
		meeting.lines = meeting.lines[after if meeting.stage == "recording" else 0:]
		sound = meetings.sound(meeting.id).with_suffix(".mp3")
		shown = Shown(meeting, sound.stat().st_mtime + SOUND_S if sound.exists() else 0)
		return Response(msgspec.json.encode(shown), media_type="application/json", headers={"Cache-Control": "no-store"})

	@router.patch("/api/meetings/{meeting_id}")
	async def write(meeting: Annotated[Meeting, Depends(found)], request: Request) -> Response:
		asked = await security.decoded(request, REQUEST_BYTES, Changes)
		return asked if isinstance(asked, Response) else await done(change(meetings, hub.store.meeting(meeting.id), asked))

	@router.post("/api/meetings/{meeting_id}/end")
	async def end(meeting: Annotated[Meeting, Depends(found)]) -> Response:
		if meeting.source == "phone" and meeting.stage == "recording":
			meetings.close(meeting.id)
		return Response(status_code=204)

	@router.post("/api/meetings/{meeting_id}/report")
	async def report(meeting: Annotated[Meeting, Depends(found)]) -> Response:
		return await done(meetings.report(meeting.id))

	@router.delete("/api/meetings/{meeting_id}")
	async def delete(meeting: Annotated[Meeting, Depends(found)]) -> Response:
		return await done(meetings.delete(meeting.id))

	@router.get("/api/meetings/{meeting_id}/sound")
	async def sound(meeting: Annotated[Meeting, Depends(found)]) -> Response:
		path = meetings.sound(meeting.id).with_suffix(".mp3")
		if not path.exists():
			return JSONResponse({"error": "no sound"}, status_code=404)
		return FileResponse(path, media_type="audio/mpeg", headers={"Cache-Control": "no-store"})

	app.include_router(router)
	add_recording(app, authorize, meetings)


def add_recording(app: FastAPI, authorize: Callable[[HTTPConnection, str], Device | None], meetings: Meetings) -> None:
	""" Where a phone sends the sound of the meeting it records. """
	@app.websocket("/ws/meeting/{meeting_id}")
	async def recorded(socket: WebSocket, meeting_id: str) -> None:
		# Accepted before being refused, so that a browser reads why
		await socket.accept()
		if authorize(socket, "client"):
			await listen(meetings, socket, meeting_id)
		else:
			await socket.close(security.UNAUTHORIZED)

