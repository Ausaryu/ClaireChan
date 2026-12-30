""" What the clients are shown at a glance: the sessions run by hand on the machines, the conversations that wait for the user,
and what they chose for all the machines. """
# Imports
import asyncio
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

import msgspec
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from starlette.requests import HTTPConnection

from clairechan.hub import resume, to_client
from clairechan.hub.alerts import Alerts
from clairechan.hub.store import Conversation, Device
from clairechan.hub_protocol import to_hub
from clairechan.hub_protocol.events import STOPPED
from clairechan.hub_protocol.overview import (
	Awaiting,
	Choices,
	Choose,
	Overview,
	OwnSession,
	OwnSessions,
	ReadSession,
	Seen,
	SessionSteps,
	Why,
)

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
ANSWER_S: float = 15.0
""" How long a machine has to answer with the steps of a session. """


# Classes
class Glance:
	""" The `Overview` of a hub, kept beside its database but for the sessions, which each machine tells as it connects. """

	def __init__(self, hub: Hub) -> None:
		self.hub, self.alerts = hub, Alerts(hub)
		self.sessions: dict[str, list[OwnSession]] = {}
		self.choices = read(self.file("choices.json"), Choices) or Choices()
		self.awaiting = read(self.file("awaiting.json"), dict[str, Awaiting]) or {}

	def file(self, name: str) -> Path:
		return self.hub.store.path.with_name(name)

	def told(self) -> Overview:
		return Overview(sessions=self.sessions, awaiting=self.awaiting, choices=self.choices)

	async def on_machine(self, runner: str, message: OwnSessions | None) -> None:
		""" Takes the sessions of a machine, None once it left. """
		if message:
			self.sessions[runner] = message.sessions
		elif self.sessions.pop(runner, None) is None:
			return
		await self.hub.broadcast(self.told())

	async def on_message(self, message: Seen | Choose) -> None:
		match message:
			case Seen(conversation=conversation):
				if (waiting := self.awaiting.get(conversation)) and waiting.why != "asked":
					await self.wait(conversation, None)
			case Choose(choices=choices):
				self.choices = choices
				self.file("choices.json").write_bytes(msgspec.json.encode(choices))
				await self.hub.broadcast(self.told())

	async def wait(self, conversation: str, why: Why | None) -> None:
		""" Has a conversation wait for the user since now, for the reason `why`, or no more. """
		before = self.awaiting.get(conversation)
		if (before.why if before else None) == why:
			return
		self.awaiting.pop(conversation, None)
		if why:
			self.awaiting[conversation] = Awaiting(why, time.time())
		self.file("awaiting.json").write_bytes(msgspec.json.encode(self.awaiting))
		await self.hub.broadcast(self.told())

	async def on_event(self, conversation: Conversation, event: to_hub.Events) -> None:
		""" Follows what waits for the user, and what waits for the limits of a plan. A sister session answers to who started it,
		as one of a plugin does, and the voices of a round table to its convener: only what they ask is for the user. """
		alone = not conversation.child and not conversation.plugin and not self.hub.store.seated_at(conversation.id)
		retry_at = event.retry_at if isinstance(event, to_hub.Failed) and self.choices.resume and alone else 0
		await self.wait(conversation.id, self.why(conversation.id, event, alone=alone and not retry_at))
		if retry_at:
			await resume.ask(self.hub, conversation, retry_at)
		elif conversation.resume_at and isinstance(event, to_hub.Said | to_hub.Tool | to_hub.Reply):
			# A turn the limits stopped went on by itself, on another account: nothing is left to take up again
			await resume.ask(self.hub, conversation, 0)

	def why(self, conversation: str, event: to_hub.Events, *, alone: bool) -> Why | None:
		""" What a conversation waits for the user for after an event, None for nothing. """
		held = self.awaiting.get(conversation)
		now: Why | None = held.why if held else None
		match event:
			case to_hub.Asked():
				return "asked"
			case to_hub.Answered() | to_hub.Expired() if now == "asked" and not self.hub.store.open_asks(conversation, 0):
				return None
			case to_hub.Said() | to_hub.Tool():
				return "asked" if now == "asked" else None
			case to_hub.Reply(text=text) if text and alone:
				return "reply"
			case to_hub.Failed(text=text) if alone and text != STOPPED:
				return "failed"
			case to_hub.Died() if alone:
				return "failed"
			case to_hub.Prompt() | to_hub.Reply() | to_hub.Failed() | to_hub.Died():
				return None
			case _:
				return now

	async def read(self, runner: str, session: str) -> SessionSteps | None:
		""" The last steps of a session run by hand, None when its machine is away, has it no more or does not answer. """
		request = uuid.uuid4().hex
		answer = self.hub.asked[request] = asyncio.get_running_loop().create_future()
		try:
			if not await self.hub.send_runner(runner, ReadSession(request, session)):
				return None
			told = await asyncio.wait_for(answer, ANSWER_S)
		except TimeoutError:
			return None
		finally:
			del self.hub.asked[request]
		return told if isinstance(told, SessionSteps) and told.session else None

	async def take_up(self, runner: str, steps: SessionSteps) -> Conversation:
		""" Makes a session run by hand a conversation of its machine, with its last steps as its history. """
		assert steps.session
		session, store = steps.session, self.hub.store
		conversation = Conversation(
			str(uuid.uuid4()), title=session.title, runner=runner, session=session.id, account=steps.account, updated=time.time(),
			cwd=session.cwd, pinned=runner == "server",
		)
		store.save(conversation)
		store.add_events(conversation.id, [
			(str(event["kind"]), {key: value for key, value in event.items() if key != "kind"}) for event in steps.events
		])
		await self.hub.broadcast(to_client.changed(conversation))
		return conversation


# Functions
def read[T](file: Path, shape: type[T]) -> T | None:
	return msgspec.json.decode(file.read_bytes(), type=shape) if file.exists() else None


def add_sessions(app: FastAPI, authorize: Callable[[HTTPConnection, str], Device | None], hub: Hub) -> None:
	""" Where a client reads a session run by hand, and goes on with it in a conversation. """
	missing = JSONResponse({"error": "The machine does not have this session any more, or did not answer."}, status_code=404)

	@app.get("/api/sessions/{runner}/{session}")
	async def steps(runner: str, session: str, connection: HTTPConnection) -> Response:
		if not authorize(connection, "client"):
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		if not (told := await hub.glance.read(runner, session)):
			return missing
		return Response(msgspec.json.encode(told), media_type="application/json", headers={"Cache-Control": "no-store"})

	@app.post("/api/sessions/{runner}/{session}")
	async def take_up(runner: str, session: str, request: Request) -> Response:
		if not authorize(request, "client"):
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		# Asked twice, as by two taps, it is one conversation
		held = next((each for each in hub.store.conversations() if each.session == session and each.runner == runner), None)
		if not held and (told := await hub.glance.read(runner, session)):
			if not told.account:
				return JSONResponse({"error": "Sign in to its ChatGPT account on that machine first."}, status_code=409)
			held = await hub.glance.take_up(runner, told)
		return JSONResponse({"conversation": held.id}) if held else missing

