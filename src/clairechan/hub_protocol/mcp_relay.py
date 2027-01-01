""" The MCP servers the hub gives the sessions of a machine: a server on this machine's loopback relays each request
over the machine's own connection to the hub, so that a session needs no token and no certificate of its own.

The hub answers for its mind maps, and has the PC answer for its actions, which the sessions of any other machine take.
A hook has the PC asked first whether a call that acts in one of its applications needs the user's permission.
Others have `discord_bot/guard.py` judge the calls of a turn that people of Discord wrote in.

A session asks for its tools once, as it starts, and does without them if that fails. The relay therefore keeps what the hub
last said of them, and says it again while the hub is out of reach, as it is for a while after the machine boots.
"""
# Imports
import asyncio
import json
import uuid
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import override

import msgspec
import stouputils as stp
from websockets.exceptions import WebSocketException

from clairechan import loopback
from clairechan.claude_code import hooks
from clairechan.conversations.permission import ACTING_TOOLS
from clairechan.discord_bot.guard import GUARD, UNJUDGED
from clairechan.hub_protocol import to_hub, to_runner
from clairechan.hub_protocol.connection import Handler

# Constants
CALL_TIMEOUT_S: float = 100.0
""" How long a request waits for its answer, longer than the PC gives the slowest of its actions. """
HOOK_TIMEOUT_S: float = CALL_TIMEOUT_S + 20.0
""" How long Claude Code waits for the hook, which always answers sooner: it lets the call through once it stops waiting. """
UNASKED: str = "unasked"
""" The end of the address of the hub's tools for a session no hook asks the user for, which Codex is. """
PATHS: dict[str, to_runner.McpServer] = {"": "maps", UNASKED: "maps", "clairechan": "clairechan", "ask_first": "ask_first"}
""" What a request is for, by the end of the address it is posted to. """
TURNS: str = "turns"
""" The end of the address of the hooks `GUARD` follows, answered here without the hub. """
STARTING: dict[str, str] = {"initialize": "server", "tools/list": "tools"}
""" The requests a session makes as it starts, by the end of the name of the file that keeps their last result. """


# Classes
class Params(msgspec.Struct, frozen=True, rename="camel"):
	protocol_version: str = ""
	name: str = ""
	arguments: dict[str, object] = {}


class Rpc(msgspec.Struct, frozen=True):
	method: str
	id: int | str | None = None
	""" None for a notification, which gets no answer. """
	params: Params = Params()


class Answer(msgspec.Struct, frozen=True):
	result: dict[str, object] = {}


class Relay:
	""" Serves the hub's tools at an address of this machine that no other program knows, on threads of its own. """

	def __init__(self, handler: Handler, kept: str = "") -> None:
		""" `kept` names the address a later start serves again, for the sessions that outlive their host. """
		self.handler = handler
		self.kept = kept
		self.waiting: dict[str, asyncio.Future[msgspec.Raw]] = {}
		""" The requests sent to the hub, by the `call` its answer names, kept on the handler's loop. """
		address, relay = loopback.kept(kept), self

		class Request(BaseHTTPRequestHandler):
			def do_POST(self) -> None:
				token, _, path = self.path.strip("/").partition("/")
				if token != address.token or path not in (*PATHS, TURNS):
					self.send_error(403)
					return
				try:
					body = relay.answer(path, self.rfile.read(int(self.headers["Content-Length"])))
				except msgspec.DecodeError:
					self.send_error(400, "Not JSON")
					return
				except (ConnectionError, TimeoutError, WebSocketException) as error:
					self.send_error(503, str(error) or "The hub did not answer")
					return
				self.send_response(200 if body else 202)
				self.send_header("Content-Type", "application/json")
				self.send_header("Content-Length", str(len(body)))
				self.end_headers()
				self.wfile.write(body)

			@override
			def log_message(self, format: str, *args: object) -> None:
				pass

		self.server = loopback.serve(Request, address, kept)
		self.url = f"http://127.0.0.1:{self.server.server_port}/{address.token}"
		self.servers = {"maps": {"type": "http", "url": self.url}}
		""" The MCP servers a session takes in its `--mcp-config`, whose tools its `--allowedTools` allows as `mcp__<name>`. """
		# The PC's own sessions reach its actions without the hub
		if handler.machine != "pc":
			self.servers["clairechan"] = {"type": "http", "url": f"{self.url}/clairechan"}

	def options(self) -> list[str]:
		""" The options of `claude` that give a session of another machine than the PC the hub's tools. """
		allowed = ",".join(f"mcp__{name}" for name in self.servers)
		hook = {"type": "http", "url": f"{self.url}/ask_first", "timeout": HOOK_TIMEOUT_S}
		# `mcp__maps__confirm_.*`: the tools of the hub's plugins that wait for the user's word
		matcher = "|".join([*ACTING_TOOLS, "mcp__maps__confirm_.*"])
		turns = {"hooks": [{"type": "http", "url": f"{self.url}/{TURNS}", "timeout": HOOK_TIMEOUT_S}]}
		followed = {name: [turns] for name in ("UserPromptSubmit", "SubagentStart", "Stop", "StopFailure")}
		settings = {"hooks": {"PreToolUse": [{"matcher": matcher, "hooks": [hook]}, turns], **followed}}
		return [
			"--mcp-config", json.dumps({"mcpServers": self.servers}), "--allowedTools", allowed, "--settings", json.dumps(settings),
		]

	def answer(self, path: str, payload: bytes) -> bytes:
		""" What a request posted to an address gets back, empty when it gets nothing. """
		if path == TURNS:
			return GUARD.reply(payload)
		request = msgspec.json.decode(payload, type=msgspec.Raw)
		answer = bytes((path == UNASKED and refused(request)) or self.relay(PATHS[path], request))
		return b"" if answer == b"null" else answer

	def relay(self, server: to_runner.McpServer, request: msgspec.Raw) -> msgspec.Raw:
		""" The answer to a request, `null` for a JSON-RPC notification or a hook that lets the call through.

		Raises:
			ConnectionError: The hub is out of reach.
			TimeoutError: No answer came in `CALL_TIMEOUT_S`.
		"""
		rpc = None if server == "ask_first" else msgspec.json.decode(request, type=Rpc)
		if rpc and server == "maps" and rpc.method == "tools/call" and GUARD.refuses(rpc.params.name, rpc.params.arguments):
			return failed(rpc, UNJUDGED)
		try:
			if not (loop := self.handler.loop):
				raise ConnectionError("The hub is out of reach")
			answer = asyncio.run_coroutine_threadsafe(self.ask(server, request), loop).result(CALL_TIMEOUT_S)
		except (ConnectionError, TimeoutError, WebSocketException):
			if not rpc:
				# Claude Code runs the tool when its hook fails, so an unanswered one refuses it
				return msgspec.Raw(hooks.tool_decision("deny", "The PC did not say whether this needs the user's permission."))
			if away := self.answer_away(server, rpc):
				return away
			raise

		if rpc and rpc.method in STARTING and (result := msgspec.json.decode(answer, type=Answer).result):
			stp.json_dump(result, self.last_result(server, rpc.method))
		return answer

	async def ask(self, server: to_runner.McpServer, request: msgspec.Raw) -> msgspec.Raw:
		if not (socket := self.handler.socket):
			raise ConnectionError("The hub is out of reach")
		call = uuid.uuid4().hex
		self.waiting[call] = answer = asyncio.get_running_loop().create_future()
		try:
			await socket.send(to_hub.ENCODER.encode(to_hub.Mcp(call=call, request=request, server=server)).decode())
			return await asyncio.wait_for(answer, CALL_TIMEOUT_S)
		finally:
			del self.waiting[call]

	def answer_away(self, server: to_runner.McpServer, rpc: Rpc) -> msgspec.Raw | None:
		""" What a session that starts is told in the hub's place, None for what only the hub can answer. """
		if rpc.id is None:
			return msgspec.Raw(b"null")
		if rpc.method not in STARTING or not (file := self.last_result(server, rpc.method)).exists():
			return None

		result = msgspec.json.decode(file.read_bytes(), type=dict[str, object])
		if rpc.method == "initialize":
			result["protocolVersion"] = rpc.params.protocol_version
		return msgspec.Raw(msgspec.json.encode({"jsonrpc": "2.0", "id": rpc.id, "result": result}))

	def last_result(self, server: to_runner.McpServer, method: str) -> Path:
		return loopback.FOLDER / f"{self.kept}_{server}_{STARTING[method]}.json"

	def answered(self, message: to_runner.McpAnswer) -> None:
		""" Takes the hub's answer, on the handler's loop, unless its request stopped waiting. """
		if answer := self.waiting.get(message.call):
			answer.set_result(message.answer)


# Functions
def refused(request: msgspec.Raw) -> msgspec.Raw | None:
	""" The answer to a call of a tool that waits for the user's word, from a session that cannot ask them, else None. """
	try:
		rpc = msgspec.json.decode(request, type=Rpc)
	except msgspec.DecodeError:
		return None
	if rpc.method != "tools/call" or not rpc.params.name.startswith("confirm_"):
		return None
	text = "Failed: this tool waits for the user's word, which a Codex session cannot ask. Do it from a Claude conversation."
	return failed(rpc, text)


def failed(rpc: Rpc, text: str) -> msgspec.Raw:
	""" The answer that tells a session why its call was not made. """
	result = {"content": [{"type": "text", "text": text}], "isError": True}
	return msgspec.Raw(msgspec.json.encode({"jsonrpc": "2.0", "id": rpc.id, "result": result}))

