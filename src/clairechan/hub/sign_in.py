""" The logins to an account a client starts on a runner's machine, whose codes never enter a history or a broadcast. """
# Imports
import uuid
from typing import TYPE_CHECKING

from fastapi import WebSocket

from clairechan.hub import clients, from_client, to_client
from clairechan.hub_protocol import to_hub, to_runner

if TYPE_CHECKING:
	from clairechan.hub.server import Hub


# Functions
async def ask(hub: Hub, client: WebSocket, message: from_client.SignIn) -> None:
	""" Starts a login, or gives the one the client started the code it waits for. """
	if message.code:
		target, request = hub.sign_ins.get(client, ("", ""))
		if target != message.runner or not request:
			return
	else:
		request = uuid.uuid4().hex
		hub.sign_ins[client] = message.runner, request
	asked = to_runner.SignIn(request=request, engine=message.engine, name=message.name, code=message.code, email=message.email)
	if not await hub.send_runner(message.runner, asked):
		hub.sign_ins.pop(client, None)
		await client.send_text(to_client.encode(to_hub.SignInStatus(request=request, status="failed")))


async def on_status(hub: Hub, runner: str, message: to_hub.SignInStatus) -> None:
	""" Tells the client that started a login how far it is. """
	for client, login in list(hub.sign_ins.items()):
		if login == (runner, message.request):
			if message.status != "waiting":
				hub.sign_ins.pop(client, None)
			try:
				await client.send_text(to_client.encode(message))
			except clients.SOCKET_ERRORS:
				hub.sign_ins.pop(client, None)

