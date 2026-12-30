""" The terminals of the conversations, which a client shows and types in, on the machine that holds each, and the tools by which
a session opens its own or has the user run a command as root there. """
# Imports
import re
import time
from typing import TYPE_CHECKING

import msgspec
from fastapi import WebSocket

from clairechan.hub import clients, deliveries, from_client, to_client
from clairechan.hub_protocol import shell_asks, to_hub, to_runner
from clairechan.hub_protocol.events import shortened

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
ORIGIN: str = "terminal"
""" Who writes the prompt that tells a command's end, as the history of a conversation tells it. """
NAMED: re.Pattern[str] = re.compile(r"(?:__|\.)(terminal_\w+)$")
""" A tool as Claude Code, then Codex, name it. """
PAIR_S: float = 20.0
""" How far apart the call of the tool and the step that tells whose it is may come. """
OPENED: str = (
	"The terminal opens beside this conversation, on the hub's page. "
	"If the user sees none, you are not a conversation of the hub."
)
SHOWN: str = (
	"The user is asked for their password in the terminal beside this conversation, on the hub's page. "
	"Tell them in a line what the command does, then end your turn: the hub writes to you once it ended. "
	"If they see no terminal, you are not a conversation of the hub: give them the command to run."
)


# Classes
class TerminalOpen(msgspec.Struct, frozen=True):
	""" Opens the terminal of your conversation beside it on the hub's page, a shell of this machine where the user types.
	Call it when they ask for a terminal. You do not see what they do there. """


class TerminalSudo(msgspec.Struct, frozen=True):
	""" Runs a command as root on this machine, in the terminal beside your conversation on the hub's page.
	The user reads it there and types their sudo password, which you never see.
	Use it for what needs root instead of `sudo` in your shell, which cannot ask for the password.
	It answers at once: the hub writes to you with the exit code and the output once the command ended. """
	command: str
	""" A sh command line, without `sudo`, that asks no question. """


TOOLS: dict[str, type[TerminalOpen | TerminalSudo]] = {"terminal_open": TerminalOpen, "terminal_sudo": TerminalSudo}
""" Each tool by its name, as the struct of its arguments. """


# Functions
async def on_client(hub: Hub, socket: WebSocket, message: from_client.Shell) -> None:
	if (conversation := hub.store.conversation(message.conversation)) is None:
		return
	if isinstance(message.asked, shell_asks.Opened):
		hub.shells[socket] = conversation.id
	asked = to_runner.Shell(conversation=conversation.id, asked=message.asked, cwd=conversation.cwd)
	if not await hub.send_runner(conversation.runner, asked):
		away = to_hub.Shell(conversation.id, "The machine of this conversation is not connected.\r\n", reset=True, ended=True)
		await socket.send_text(to_client.encode(away))


async def call(hub: Hub, name: str, raw: dict[str, object], machine: str) -> str:
	""" What a tool answers a session of `machine`.

	Raises:
		ValueError: There is no command, or it would not show whole to the user.
	"""
	arguments = msgspec.convert(raw, TOOLS[name])
	if isinstance(arguments, TerminalOpen):
		return OPENED
	command = arguments.command.strip()
	if not command or not command.replace("\n", " ").replace("\t", " ").isprintable():
		raise ValueError("the command is empty or holds control characters")
	await pair(hub, machine, command, called=command)
	return SHOWN


async def follow(hub: Hub, machine: str, conversation_id: str, event: to_hub.Events) -> None:
	""" Follows a step a machine told of a conversation, which a call of the tools cannot name. """
	if not isinstance(event, to_hub.Tool) or not (named := NAMED.search(event.tool)):
		return
	match named[1], event.input:
		case "terminal_open", _:
			await hub.broadcast(to_client.ShellAsked(conversation=conversation_id))
		case "terminal_sudo", {"command": str(command)}:
			await pair(hub, machine, command.strip(), conversation=conversation_id)
		case _:
			pass


async def pair(hub: Hub, machine: str, command: str, *, called: str = "", conversation: str = "") -> None:
	""" Runs the command once both its call, which holds it whole, and its conversation are known, in whichever order. """
	key = machine, str(shortened({"command": command})["command"])
	known, at = hub.sudo.pop(key, (("", ""), 0.0))
	if time.time() - at < PAIR_S:
		called, conversation = called or known[0], conversation or known[1]
	if not called or not conversation:
		hub.sudo[key] = (called, conversation), time.time()
		return

	if found := hub.store.conversation(conversation):
		await hub.tell_runner(found, to_runner.Shell(conversation=found.id, asked=shell_asks.Sudo(called), cwd=found.cwd))
		await hub.broadcast(to_client.ShellAsked(conversation=found.id))
		if hub.notifications:
			hub.notifications.notify(found.id, "", "sudo")


async def printed(hub: Hub, message: to_hub.Shell) -> None:
	""" Tells the clients that show the terminal, and only those, what it printed, all of them that it ended,
	and the session how its command did. """
	if ran := message.ran:
		if conversation := hub.store.conversation(message.conversation):
			await deliveries.keep(hub, conversation, ended(ran), origin=ORIGIN)
			await deliveries.advance(hub, conversation.id)
		return

	if message.ended:
		await hub.broadcast(message)
		return
	text = to_client.encode(message)
	for socket, conversation in list(hub.shells.items()):
		if conversation == message.conversation:
			try:
				await socket.send_text(text)
			except clients.SOCKET_ERRORS:
				hub.shells.pop(socket, None)


def ended(ran: shell_asks.Ran) -> str:
	""" What the session that had a command run as root is told of it. """
	if ran.code is None:
		return f"This command did not run to its end as root: `{ran.command}`\n\n{ran.output}"
	output = ran.output or "(no output)"
	return f"This command ran as root and ended with the exit code {ran.code}: `{ran.command}`\n\n```\n{output}\n```"

