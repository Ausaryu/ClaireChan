""" A session whose prompts are typed into the hidden terminal of an interactive Claude Code, each entered once,
and what kept one from starting a turn told. """
# Imports
import logging
import threading
import time
from collections.abc import Sequence
from functools import partial
from pathlib import Path
from typing import override

import stouputils as stp
from PySide6.QtCore import QTimer, Signal

from clairechan.app.sessions.remote.awaited import Model, Wait
from clairechan.app.sessions.remote.joined import Joined
from clairechan.app.sessions.session import Session
from clairechan.claude_code import hooks, stream, terminal, usage
from clairechan.claude_code.pty import Terminal
from clairechan.claude_code.typist import STEP_S, Typist
from clairechan.hub_protocol import to_hub
from clairechan.hub_protocol.events import with_pictures

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
SUBMIT_WAIT_MS: int = 15_000
""" How long a typed prompt may take to start a turn before the session counts as stuck on something on its screen. """
STUCK_WAIT_MS: int = 15_000
""" How long a stuck session has to take the prompt once told so, before its Claude Code is replaced. """
COMMAND_WAIT_MS: int = 2000
""" How long a command has to start a turn or a compaction before what the screen shows is what it did. """
REST_CHECK_MS: int = 5000
REST_S: float = 15.0
""" How long the transcript has to tell that no turn runs, against what the hooks told, before the session believes it. """
COMPACT_S: float = 600.0
""" The same during a compaction. """


# Classes
class TypedSession(Session):
	pty: Terminal
	screen: terminal.Screen
	rested = Signal(object, object)
	""" The turn that seemed to run was over, with the prompts it was to answer that the transcript does not show. """

	def prepare(self) -> None:
		""" Nothing is typed yet into the terminal about to start. """
		self.submitted = 0
		""" How many prompts started a turn. """
		self.typist, self.joined, self.awaited = Typist(), Joined(), Model()
		self.typing = QTimer(self, interval=round(STEP_S * 1000))
		self.typing.timeout.connect(self.type_next)
		self.heard_at, self.compacting = time.monotonic(), False
		""" When the last hook came, and whether it tells a compaction, which writes nothing in the transcript until it ends. """
		self.watch = QTimer(self, interval=REST_CHECK_MS)
		self.watch.timeout.connect(self.check_rest)
		self.watch.start()
		self.screen_lock = threading.Lock()
		self.commands: list[str] = []
		""" The texts that start with a slash typed since Claude Code last rested. """
		self.refused: list[str] = []
		""" Those of an unknown command, which it dropped. """

	def text(self) -> str:
		with self.screen_lock:
			return self.screen.text()

	def model_wait(self) -> Wait | None:
		""" How the running turn waits for its model, None when it does not. """
		return self.awaited.wait(self.text()) if self.busy and not self.compacting else None

	@property
	@override
	def occupied(self) -> bool:
		return super().occupied or bool(self.typist.waiting)

	@override
	def send(self, prompt: str, images: Sequence[stream.Image] = ()) -> None:
		""" Types the prompt after those that wait, the pictures pasted along saved as files that it names, since a terminal takes
		text only. `CutTurns` tells one that was not typed again to the Claude Code that replaces this one. """
		self.typist.waiting.append(with_pictures(self.before_prompt(prompt), images))
		self.taking = True
		self.typing.start()
		if self.started.is_set():
			self.expect_turn()

	def type_next(self) -> None:
		if not self.typist.waiting:
			self.typing.stop()
		elif self.started.is_set():
			text, waiting = self.typist.waiting[0], len(self.typist.waiting)
			if keys := self.typist.step(self.text()):
				self.pty.write(keys)
			if text.startswith("/") and len(self.typist.waiting) < waiting:
				self.commands.append(text)
				QTimer.singleShot(COMMAND_WAIT_MS, partial(self.check_command, self.pty))

	def check_command(self, pty: Terminal) -> None:
		""" Ends a command that started no turn, which no hook tells, with what the screen shows of it, and closes its dialog.
		A text whose command does not exist is typed again as a prompt. """
		if pty is not self.pty or pty is self.closed:
			return
		screen = self.text()
		self.refused += [text for text in self.commands if text not in self.refused and terminal.refuses(screen, text)]
		if self.busy or self.typist.waiting:
			return

		refused, self.refused, self.commands = self.refused, [], []
		if refused:
			# The space makes it a prompt, but only at rest: Claude Code strips a text that waits for the end of a turn
			self.typist.waiting.extend(f" {text}" for text in refused)
			self.taking = True
			self.typing.start()
			self.expect_turn()
		elif self.taking:
			self.taking = False
			self.happened.emit(self, to_hub.Reply(text=f"```\n{terminal.outcome(screen)}\n```"))
			if not terminal.takes_input(screen):
				self.pty.write(terminal.ESCAPE)

	def expect_turn(self) -> None:
		""" Checks later that the last prompt started a turn. No hook tells that the model read one typed during a turn. """
		if self.typist.waiting and not self.busy:
			QTimer.singleShot(SUBMIT_WAIT_MS, partial(self.check_submitted, self.pty, self.submitted))

	def check_submitted(self, pty: Terminal, submitted_before: int) -> None:
		""" Tells what the screen shows when no turn started since, and leaves the dialog it shows for the prompt to be typed. """
		if pty is self.closed or pty is not self.pty or self.submitted != submitted_before or self.busy or not self.taking:
			return
		self.stuck.emit(self, terminal.bottom(screen := self.text()))
		if not terminal.takes_input(screen):
			self.pty.write(terminal.ESCAPE)
		if self.typist.waiting:
			QTimer.singleShot(STUCK_WAIT_MS, partial(self.end_stuck, pty, self.typist.waiting[0]))

	def end_stuck(self, pty: Terminal, text: str) -> None:
		""" Kills a Claude Code that still does not take the text: `CutTurns` starts another after its death, and tells it again. """
		if pty is self.closed or pty is not self.pty or self.busy or not self.taking or text not in self.typist.waiting:
			return
		LOG.warning("The session of the conversation %s takes no prompt: its Claude Code is ended", self.conversation.id[:8])
		self.taking = False
		self.typing.stop()
		stp.kill_process_tree(self.pid())

	@override
	def on_hook(self, event: hooks.Event) -> None:
		during = self.busy
		self.heard_at, self.compacting = time.monotonic(), isinstance(event, hooks.PreCompact)
		self.awaited.follow(event)
		super().on_hook(event)
		if isinstance(event, hooks.UserPromptSubmit):
			self.submitted += 1
			self.joined.add(event.prompt, opens=not during)
		elif isinstance(event, hooks.TurnEnd | hooks.PostCompact) and not self.busy:
			self.end_turn()

	def end_turn(self) -> None:
		""" Finds the prompts the turn that ended left for the next one, which starts by itself, as no hook tells. """
		unread = self.joined.unread(Path(self.transcript))
		self.left, self.busy = [*unread, *self.typist.waiting], bool(unread)
		if self.commands:
			QTimer.singleShot(COMMAND_WAIT_MS, partial(self.check_command, self.pty))

	def check_rest(self) -> None:
		""" Ends the turn that seems to run while the transcript tells that Claude Code rests, whatever hook or prompt was missed:
		what waits for the end of that turn would wait for ever. """
		transcript, quiet_s = Path(self.transcript), time.monotonic() - self.heard_at
		if not self.busy or self.typist.waiting or quiet_s < (COMPACT_S if self.compacting else REST_S) or not transcript.is_file():
			return
		if usage.rested_s(transcript) > REST_S:
			LOG.warning("The session of the conversation %s rests though a turn seemed to run", self.conversation.id[:8])
			lost = list(dict.fromkeys([*self.joined.left, *self.joined.unread(transcript)]))
			self.left, self.busy = [], False
			self.rested.emit(self, lost)

	@override
	def stop(self) -> None:
		""" Presses Escape, which interrupts the running turn without its Stop hook. The prompts sent during it go on,
		while one that did not start its turn yet is dropped. """
		if not self.occupied:
			return
		if not self.busy:
			self.typist.drop()
		self.taking = False
		self.end_turn()
		self.pty.write(terminal.ESCAPE)
		self.active_at = time.monotonic()
		self.stopped.emit(self)

	@override
	def background(self) -> None:
		self.pty.write(terminal.BACKGROUND)

