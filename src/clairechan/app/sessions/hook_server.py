""" The local endpoint the sessions' hooks post to. """
# Imports
import logging
import re
import threading
import urllib.parse
from email.message import Message
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Protocol, assert_never, override

import msgspec
import stouputils as stp
from PySide6.QtCore import QObject, Signal, SignalInstance
from stouputils.typing import JsonDict

from clairechan.app.sessions.forum_turns import PREFIX, ForumTurns, Ruling
from clairechan.app.sessions.notes import Notes, Turn
from clairechan.app.sessions.session import Session
from clairechan.app.sessions.sister_notes import SisterNotes
from clairechan.app.sessions.user_turns import UserTurns
from clairechan.claude_code import hooks
from clairechan.conversations.public_text import public
from clairechan.discord_bot.guard import GUARD, asking
from clairechan.i18n import tr

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
OURS: str = "mcp__clairechan__"
""" The tools of the app, the only ones that take the `reason` a question adds to their arguments. """
WRITTEN: tuple[str, ...] = ("text", "title")
""" The arguments of the Discord tools that others read. """


# Classes
class AskFirst(Protocol):
	""" Why the session must ask the user before a tool call, None when it need not. """
	def __call__(self, tool: str, tool_input: JsonDict, task: str, *, by_user: bool) -> str | None:
		""" Takes the name of the tool, its input, the prompt of its turn and whether the user asked for it, as `UserTurns` tells. """
		...


@stp.inheritable
class HookServer(QObject):
	""" Local endpoint for the sessions' `type: "http"` hooks, relaying each payload to the Qt thread with the conversation's id,
	the last part of the address its session posts to. """
	received = Signal(str, object)
	""" Each hook as it comes, after the `Turn` its prompt starts. """
	posted = Signal(str, object)
	""" The hooks and, among them, the notes to the user that Claude Code posts none for. """
	thought = Signal(str, object)
	""" Each `Thought` of a turn, in order with its hooks. """
	assistant: str = ""
	""" The voice can move to another conversation while a tool is running. """

	def __init__(self, ask_first: AskFirst, engine: type[Session]) -> None:
		""" Starts the endpoint.

		Args:
			ask_first: Why the session must ask the user before a tool call.
			engine: The sessions' engine, which answers the hooks that wait for the user.
		"""
		super().__init__()
		self.notes = Notes(self.received)
		self.notes.posted.connect(self.posted)
		self.notes.thought.connect(self.thought)
		self.turns = UserTurns()
		self.forums = ForumTurns()
		self.sister_notes = SisterNotes()
		hooks_server = self

		class Handler(BaseHTTPRequestHandler):
			def do_POST(self) -> None:
				if not is_local_request(self.headers):
					self.send_error(403)
					return
				payload = self.rfile.read(int(self.headers["Content-Length"]))
				conversation = urllib.parse.urlsplit(self.path).path.strip("/")
				body = reply(
					hooks_server.received, conversation, payload, hooks_server.turns, ask_first, engine, hooks_server.forums,
					hooks_server.sister_notes,
				)
				self.send_response(200)
				self.send_header("Content-Length", str(len(body)))
				self.end_headers()
				self.wfile.write(body)

			@override
			def log_message(self, format: str, *args: object) -> None:
				pass

		server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
		self.url = f"http://127.0.0.1:{server.server_port}"
		threading.Thread(target=server.serve_forever, daemon=True).start()



# Functions
def reply(
	relay: SignalInstance, conversation_id: str, payload: bytes, turns: UserTurns, ask_first: AskFirst, engine: type[Session],
	forums: ForumTurns, sister_notes: SisterNotes,
) -> bytes:
	""" Relays a hook's event to the Qt thread, and returns what the hook gets back: nothing for a payload the app does not follow,
	which is logged, as Claude Code must never see a hook fail because the app reads it more strictly.
	Where people of Discord write, a call that cannot be read is refused instead, as nothing says what it does. """
	hooks.record(payload)
	try:
		event = hooks.decode(payload)
	except msgspec.DecodeError as error:
		kind = hooks.name_of(payload)
		LOG.warning("Dropped a %s hook: %s", kind or "?", error)
		unread = kind in (None, "PreToolUse") and (forums.watches(conversation_id) or GUARD.hears(conversation_id))
		return hooks.tool_decision("deny", "ClaireChan cannot read this call.") if unread else b""

	by_user = turns.follow(conversation_id, event)
	ruled = forums.follow(conversation_id, event)
	guarded = GUARD.follow(conversation_id, event)
	if (waited := engine.wait(relay, conversation_id, event)) is not None:
		return waited
	if isinstance(event, hooks.UserPromptSubmit):
		relay.emit(conversation_id, Turn(event))
	relay.emit(conversation_id, event)

	match event:
		case hooks.UserPromptSubmit(prompt=prompt) if not prompt.startswith("/") and (learned := sister_notes.take(conversation_id)):
			# It joins the turn as a prompt of nobody: the turn holds more than the user's words.
			# Not so for a post: its sisters were the owner's to start, and their ends leave the owner's turn theirs
			joined = msgspec.structs.replace(event, prompt=learned)
			turns.follow(conversation_id, joined)
			return hooks.prompt_context(f"Since your last turn:\n{learned}")
		case hooks.PreToolUse() if ruled:
			return decision(ruled, event, ask_first)
		case hooks.PreToolUse() if guarded:
			# Her face, which lets nothing it did not judge act on Discord or in a window, is asked in every case
			ask_first(event.tool_name, event.tool_input, event.prompt_id, by_user=False)
			return asking(event, guarded)
		case hooks.PreToolUse(tool_input=asked) if reason := ask_first(event.tool_name, asked, event.prompt_id, by_user=by_user):
			return hooks.tool_decision("ask", reason, asked)
		case _:
			# Only a tool call can be asked about first, and only a prompt carries what the conversation has not learned
			return b""


def decision(ruled: Ruling, event: hooks.PreToolUse, ask_first: AskFirst) -> bytes:
	""" What the call of the conversation of a Discord post gets back. What it writes on Discord loses what names this PC. """
	match ruled:
		case Ruling.SECRET:
			return hooks.tool_decision("deny", "This file may hold passwords or keys: a conversation of Discord never opens it.")
		case Ruling.FREE:
			return hooks.tool_decision("allow", "")
		case Ruling.QUESTION:
			return b""
		case Ruling.OWN | Ruling.ASK:
			pass
		case _:
			assert_never(ruled)

	tool, given = event.tool_name, dict(event.tool_input)
	if tool.startswith(PREFIX):
		given |= {name: public(str(given[name])) for name in WRITTEN if name in given}
	# Asked in every case: the tool does nothing that her face did not judge
	reason = ask_first(tool, given, event.prompt_id, by_user=False)
	if ruled is Ruling.OWN and tool.startswith(PREFIX):
		return hooks.tool_decision("allow", "", given)
	if ruled is Ruling.OWN and not reason:
		return b""
	asked = reason or tr(
		"Someone else than you wrote in this Discord post, so nothing is done without your OK.",
		"Quelqu'un d'autre que toi a écrit dans ce post Discord : rien ne se fait sans ton accord.",
	)
	return hooks.tool_decision("ask", asked, given if tool.startswith(OURS) else None)


def is_local_request(headers: Message) -> bool:
	""" Whether a request comes from a program of this computer, not a web page (`Origin`, rebound `Host`).

	>>> request = Message()
	>>> request["Host"] = "127.0.0.1:50000"
	>>> is_local_request(request)
	True
	>>> request["Origin"] = "https://example.com"
	>>> is_local_request(request)
	False
	>>> del request["Origin"]
	>>> request.replace_header("Host", "example.com:50000")
	>>> is_local_request(request)
	False
	"""
	return "Origin" not in headers and re.fullmatch(r"127\.0\.0\.1:\d+", headers.get("Host", "")) is not None

