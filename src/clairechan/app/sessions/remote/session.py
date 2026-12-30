""" The engine of the remote control mode: one interactive `claude --remote-control` per live conversation, each in a hidden
pseudo-terminal, which Claude's own apps follow and drive. Its permission dialogs are answered by voice through the
`PermissionRequest` hook. """
# Imports
import logging
import secrets
import time
from functools import partial
from pathlib import Path
from typing import ClassVar, override

import pyte
import stouputils as stp
from PySide6.QtCore import Qt, QTimer, Signal, SignalInstance
from stouputils.typing import JsonDict

from clairechan.app.sessions import session
from clairechan.app.sessions.prompt import REMOTE_PROMPT
from clairechan.app.sessions.remote import turns
from clairechan.app.sessions.remote.answers import ENDLESS_S, MARGIN_S, settle, wait_for_answer, wait_ms
from clairechan.app.sessions.remote.measure import measure_copy
from clairechan.app.sessions.remote.typed_into import TypedSession
from clairechan.app.sessions.remote.workers import work
from clairechan.claude_code import effort, environment, hooks, stream, terminal
from clairechan.claude_code.displayed import Texts
from clairechan.claude_code.pty import Terminal, release, spawn
from clairechan.conversations import logins
from clairechan.conversations.accounts import Account
from clairechan.conversations.permission import answered
from clairechan.conversations.registry import folder_of
from clairechan.hub_protocol import to_hub
from clairechan.hub_protocol.events import asked_of
from clairechan.hub_protocol.pictures import in_reply

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
COLUMNS, ROWS = 200, 50
""" The size of the hidden terminal, wide enough that the dialogs Claude Code draws keep their lines whole. """
START_WAIT_MS: int = 60_000
""" How long Claude Code may take to print the session's link before what its hidden screen shows counts as what holds it. """


# Classes
@stp.inheritable
class RemoteSession(TypedSession):
	""" Claude Code as the user would run it in a terminal, typed into: Remote Control shows it on their other devices. """
	intro = REMOTE_PROMPT
	events = (*hooks.EVENTS, hooks.PERMISSION_REQUEST)
	engine_settings: ClassVar[JsonDict] = {"inputNeededNotifEnabled": True}
	""" Remote Control notifies the user's phone when Claude Code waits for them. """
	terminal = True
	linked = Signal(object, str)
	""" Remote Control's address, shown on the hidden screen of a pseudo-terminal, read on the thread that reads it. """
	ended = Signal(object)
	""" A pseudo-terminal ended, seen by the thread that reads it. """
	turn_read = Signal(object)
	""" What a thread read of a turn that ended (`turns.Read`), applied on the Qt thread. """
	blocked = Signal(object, object)
	""" The screen offers to allow a call auto mode blocked: the pseudo-terminal, then what `terminal.blocked_call` read. """

	@override
	def launch(self, options: list[str], folder: Path, variables: dict[str, str]) -> None:
		self.prepare()
		self.requests: set[str] = set()
		""" The permission requests of this session whose hook waits for the user's answer. """
		self.waits: dict[str, QTimer] = {}
		""" What ends the wait of each of them, on the Qt thread. """
		self.texts = Texts()
		""" The messages still being written. """
		self.blocked_request, self.blocked_call = "", ("", "")
		# The reader thread only posts to these, which run on the Qt thread: connected before it starts, and once
		self.linked.connect(self.on_linked, Qt.ConnectionType.UniqueConnection)
		self.ended.connect(self.on_ended, Qt.ConnectionType.UniqueConnection)
		self.turn_read.connect(self.on_turn_read, Qt.ConnectionType.UniqueConnection)
		self.blocked.connect(self.on_blocked, Qt.ConnectionType.UniqueConnection)
		self.started.clear()
		self.conversation.named = terminal.session_name(self.conversation.title)
		# The folder of an account the terminals are not on has neither its login nor the transcripts until then
		try:
			logins.prepare(self.account)
		except ValueError as error:
			# Started all the same: its screen then tells what it waits for, and the hub gets its prompts back
			LOG.error("%s", error)
		argv = [*session.COMMAND, "--remote-control", self.conversation.named, *options]
		self.pty = spawn(argv, variables, ROWS, COLUMNS, str(folder))
		terminal.lower_priority(self.pty.pid)
		self.screen = terminal.Screen(COLUMNS, ROWS)
		work(self, partial(self.read_output, self.pty, self.screen), "terminal")
		QTimer.singleShot(START_WAIT_MS, partial(self.check_started, self.pty))

	@override
	def hook_timeouts(self) -> dict[str, float]:
		return {hooks.PERMISSION_REQUEST: (self.permission_wait_s or ENDLESS_S) + MARGIN_S}

	def read_output(self, pty: Terminal, screen: pyte.Screen) -> None:
		""" Renders the terminal's output, read continuously so the session never blocks on a full pipe, and posts what it shows
		to the Qt thread, which owns the session. It closes the terminal's two sockets once Claude Code ended. """
		output_stream = pyte.Stream(screen)
		resume_answered, linked, call, chosen = False, False, None, None
		try:
			while pty.isalive():
				try:
					output = pty.read(4096)
				except EOFError:
					break
				with self.screen_lock:
					output_stream.feed(output)
				shown = self.text()
				# Enter picks its first option, "Resume from summary", which Claude Code recommends
				if not resume_answered and terminal.asks_to_resume(shown):
					resume_answered = True
					pty.write("\r")
				# Leads the dialogs about a session of another account to its copy, one key per option as they stay over many reads
				if (choice := terminal.account_choice(shown)) and choice != chosen:
					chosen = choice
					pty.write(terminal.ACCOUNT_KEYS[choice])
				if not linked and (url := terminal.ready_url(shown, chosen)) is not None:
					linked = True
					self.linked.emit(pty, url)

				# Posted when it appears: the notice stays on screen over many reads
				drawn, call = call, terminal.blocked_call(shown)
				if call and call != drawn:
					self.blocked.emit(pty, call)

			self.ended.emit(pty)
		finally:
			release(pty)

	def on_linked(self, pty: Terminal, url: str) -> None:
		""" Claude Code started, unless that one was replaced by the one a restart started since. """
		if pty is self.pty:
			self.link = self.conversation.link = url
			self.started.set()
			self.expect_turn()

	def on_ended(self, pty: Terminal) -> None:
		""" A death, unless the app closed that Claude Code or the one a restart started since replaced it. """
		if pty is self.pty and pty is not self.closed:
			self.happened.emit(self, to_hub.Died())

	def on_blocked(self, pty: Terminal, call: tuple[str, str]) -> None:
		""" Asks the user about a blocked call, which no hook tells, so that only the hub can show it to another device. """
		if pty is not self.pty or not self.hub_listens or (call == self.blocked_call and self.blocked_request in self.requests):
			return
		self.blocked_request, self.blocked_call = secrets.token_hex(8), call
		self.requests.add(self.blocked_request)
		tool_input = {"command": call[1], "description": f"Blocked by auto mode: {call[0]}"}
		self.happened.emit(self, stream.Asked(self.blocked_request, "Bash", tool_input))
		self.happened.emit(self, asked_of(self.blocked_request, "Bash", tool_input))

	def check_started(self, pty: Terminal) -> None:
		if pty is self.pty and pty is not self.closed and not self.started.is_set():
			self.stuck.emit(self, terminal.bottom(self.text()))

	@override
	def on_hook(self, event: hooks.Event) -> None:
		super().on_hook(event)
		told = turns.told_by(event, self.texts)
		if isinstance(told, to_hub.Reply) and "![" in told.text and self.hub_listens:
			text, place = told.text, folder_of(self.conversation.cwd)
			work(self, lambda: self.happened.emit(self, to_hub.Reply(text=text, images=in_reply(text, place))), "reply")
		elif told:
			self.happened.emit(self, told)
		match event:
			# What a turn used and where it ended is for the hub only
			case hooks.Stop(cwd=folder, transcript_path=transcript) if self.hub_listens:
				work(self, partial(self.read_turn, Path(folder), Path(transcript), limits_of=turns.limits_due(self.account)), "turn")
			case hooks.PermissionRequest(request=request, tool_name=tool, tool_input=tool_input):
				self.requests.add(request)
				self.waits[request] = timer = QTimer(self, singleShot=True, interval=wait_ms(self.permission_wait_s))
				timer.setObjectName(request)
				timer.timeout.connect(self.on_wait_ended)
				timer.start()
				self.happened.emit(self, stream.Asked(request, tool, tool_input))
				self.happened.emit(self, asked_of(request, tool, tool_input))
			case _:
				# The terminal follows the dialogs it answers
				pass

	def read_turn(self, folder: Path, transcript: Path, *, limits_of: Account | None) -> None:
		""" Reads what a turn left, on a thread of its own, and posts it: it writes nothing of the session. """
		self.turn_read.emit(turns.read(folder, transcript, limits_of=limits_of))

	def on_turn_read(self, read: turns.Read) -> None:
		""" Tells what a turn used, where it ended and the plan's limits, which a thread read. """
		self.context, self.model = read.context, read.model or self.model
		level = read.effort or self.choice.effort or effort(self.model, self.account.config)
		for told in turns.told_after(read, self.context, self.model, level, self.account.name):
			self.happened.emit(self, told)

	@override
	def measure(self) -> None:
		""" Asks a copy of the conversation with the same options, as the terminal has no pipe to ask on. """
		if self.transcript:
			env, tell = environment(self.account.config, self.account.token), partial(self.happened.emit, self)
			copy = partial(measure_copy, Path(self.transcript).stem, folder_of(self.conversation.cwd), env, tell, self.options)
			work(self, copy, "context")

	@override
	def answer(self, request: str, tool_input: JsonDict, *, allowed: bool | None, answers: dict[str, str] | None = None) -> None:
		if timer := self.waits.pop(request, None):
			timer.stop()
			timer.deleteLater()
		self.requests.discard(request)
		settle(request, answered(tool_input, answers) if answers else tool_input, allowed=allowed)
		# A blocked call has no hook to settle: keys answer it while the screen offers it, and its retry may open with no prompt
		if allowed and request == self.blocked_request and terminal.blocked_call(self.text()) == self.blocked_call:
			self.pty.write(terminal.ALLOW_ONCE)
			self.busy, self.heard_at = True, time.monotonic()
		if allowed is not None:
			self.happened.emit(self, to_hub.Answered(request=request))

	def on_wait_ended(self) -> None:
		""" Gives up on the request the timer is named after, which Claude Code's own dialog then asks. A `partial` of the session
		kept by its own timer would make a cycle, which the garbage collector may free on any thread, where Qt crashes. """
		request = self.sender().objectName()
		self.answer(request, {}, allowed=None)
		self.happened.emit(self, to_hub.Expired(request=request))

	@override
	def close(self) -> None:
		for request in list(self.requests):
			self.answer(request, {}, allowed=None)
		for timer in (self.typing, self.watch):
			timer.stop()
			timer.deleteLater()
		self.closed = self.pty
		super().close()

	@override
	@staticmethod
	def wait(relay: SignalInstance, conversation_id: str, event: hooks.Event) -> bytes | None:
		return wait_for_answer(relay, conversation_id, event) if isinstance(event, hooks.PermissionRequest) else None

	@override
	def pid(self) -> int:
		# Killed outright: on a clean exit, Remote Control archives the session, which drops it from claude.ai's list
		return self.pty.pid

