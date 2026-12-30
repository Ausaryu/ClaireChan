""" The terminals of the conversations, which a client shows and types in, on the machine that holds each, and the tools by which
a session opens its own or has the user run a command as root there. """
# Imports
import re
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import msgspec
from fastapi import WebSocket

from clairechan.hub import clients, deliveries, from_client, to_client
from clairechan.hub.store import Conversation
from clairechan.hub_protocol import shell_asks, to_hub

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
ORIGIN: str = "terminal"
""" Who writes the prompt that tells a command's end, as the history of a conversation tells it. """
NAMED: re.Pattern[str] = re.compile(r"(?:__|\.)(terminal_\w+)$")
""" A tool as Claude Code, then Codex, name it. """
PAIR_S: float = 20.0
""" How far apart the call of the tool and the step that tells whose it is may come. """
INSTRUCTIONS: str = (
	"Each conversation of the hub has a terminal beside it, on its machine. When a command needs root, have it run there with "
	"terminal_sudo, where the user types their password, instead of giving them the command to run or trying sudo in your shell. "
	"When they want a terminal, or must type in a program themselves, such as to sign in, open it with terminal_open."
)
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
# Changed by the hub, on its loop, as clients come and go and tools are called
@dataclass
class Terminals:
	""" What the hub knows of the terminals. """
	shown: dict[WebSocket, str] = field(default_factory=dict[WebSocket, str])
	""" The conversation whose terminal each client shows. """
	halves: dict[tuple[str, str], list[tuple[str, float]]] = field(default_factory=dict[tuple[str, str], list[tuple[str, float]]])
	""" What came alone of each call of `terminal_sudo`, by its machine and command: the call itself, which names no conversation,
	or the step that names it, and when. """
	asked: dict[str, str] = field(default_factory=dict[str, str])
	""" The machine each conversation last had run a command as root. """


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
		hub.shells.shown[socket] = conversation.id
	asked = shell_asks.Ask(conversation=conversation.id, asked=message.asked, cwd=conversation.cwd)
	if not await hub.send_runner(conversation.runner, asked):
		away = shell_asks.Printed(conversation.id, "The machine of this conversation is not connected.\r\n", reset=True, ended=True)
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
	await pair(hub, machine, command)
	return SHOWN


async def follow(hub: Hub, machine: str, conversation_id: str, event: to_hub.Events) -> None:
	""" Follows a step a machine told of a conversation, which a call of the tools cannot name. """
	if not isinstance(event, to_hub.Tool) or not (named := NAMED.search(event.tool)):
		return
	match named[1], event.input:
		case "terminal_open", _:
			await hub.broadcast(shell_asks.Shown(conversation=conversation_id, new=True))
		case "terminal_sudo", {"command": str(command)}:
			await pair(hub, machine, command.strip(), conversation_id)
		case _:
			pass


async def pair(hub: Hub, machine: str, command: str, conversation: str = "") -> None:
	""" Runs the command once both its call and its step, which alone names its `conversation`, came, in whichever order. """
	key, now = (machine, command), time.time()
	waiting = [each for each in hub.shells.halves.pop(key, []) if now - each[1] < PAIR_S]
	if not waiting or bool(waiting[0][0]) == bool(conversation):
		hub.shells.halves[key] = [*waiting, (conversation, now)]
		return
	(other, _), *rest = waiting
	if rest:
		hub.shells.halves[key] = rest

	if found := hub.store.conversation(conversation or other):
		if found.runner != machine:
			await tell(hub, found, shell_asks.Ran(command, None, why="The conversation went to another machine."))
			return
		hub.shells.asked[found.id] = machine
		await hub.tell_runner(found, shell_asks.Ask(conversation=found.id, asked=shell_asks.Sudo(command), cwd=found.cwd))
		await hub.broadcast(shell_asks.Shown(conversation=found.id))
		if hub.notifications:
			hub.notifications.notify(found.id, "", "sudo")


async def tell(hub: Hub, conversation: Conversation, ran: shell_asks.Ran) -> None:
	""" Tells the session how its command did, which starts its next turn. """
	await deliveries.keep(hub, conversation, ended(ran), origin=ORIGIN)
	await deliveries.advance(hub, conversation.id)


async def printed(hub: Hub, machine: str, message: shell_asks.Printed) -> None:
	""" Tells the clients that show the terminal, and only those, what it printed, all of them that it ended,
	and the session how its command did, which the machine it left may still tell. """
	conversation = hub.store.conversation(message.conversation)
	if conversation is None:
		return
	if ran := message.ran:
		if machine in (hub.shells.asked.get(conversation.id), conversation.runner):
			hub.shells.asked.pop(conversation.id, None)
			await tell(hub, conversation, ran)
		return
	if machine != conversation.runner:
		return

	if message.ended:
		await hub.broadcast(message)
		return
	text = to_client.encode(message)
	for socket, showing in list(hub.shells.shown.items()):
		if showing == conversation.id:
			try:
				await socket.send_text(text)
			except clients.SOCKET_ERRORS:
				hub.shells.shown.pop(socket, None)


def ended(ran: shell_asks.Ran) -> str:
	""" What the session that had a command run as root is told of it.

	>>> print(ended(shell_asks.Ran("cat a.md", 0, "```")))
	This command ran as root and ended with the exit code 0: `cat a.md`
	<BLANKLINE>
	````
	```
	````
	"""
	how = f"ran as root and ended with the exit code {ran.code}" if ran.code is not None else "did not run to its end as root"
	# Longer than the marks of the output, which would end the block
	fence = "`" * max(3, 1 + max(map(len, re.findall("`+", ran.output)), default=0))
	told = f"{fence}\n{ran.output}\n{fence}" if ran.output else "" if ran.why else "It printed nothing."
	return "\n\n".join(part for part in (f"This command {how}: `{ran.command}`", ran.why, told) if part)

