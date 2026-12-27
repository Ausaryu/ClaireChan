""" Whether a turn waits for its model, and since when nothing came from it: reasoning for minutes looks like a dead connection,
but for the tokens the screen counts. """
# Imports
import time
from dataclasses import dataclass

from clairechan.claude_code import hooks, terminal


# Classes
@dataclass(frozen=True)
class Wait:
	tokens: int
	""" What the model wrote of the turn so far, its reasoning included. """
	quiet_s: float
	""" Since when neither a token nor a hook came. """


class Model:
	""" What comes from the model of a session. The thread its hooks reach owns it. """

	def __init__(self) -> None:
		self.tokens, self.heard_at = 0, time.monotonic()
		self.running: set[str] = set()
		""" The tool calls that did not end, or wait for the user's permission: meanwhile nothing is due from the model. """

	def follow(self, event: hooks.Event) -> None:
		self.heard_at = time.monotonic()
		match event:
			case hooks.PreToolUse(tool_use_id=use):
				self.running.add(use)
			case hooks.PostToolUse(tool_use_id=use) | hooks.PostToolUseFailure(tool_use_id=use):
				self.running.discard(use)
			# No hook ends a call the user refused
			case hooks.UserPromptSubmit() | hooks.MessageDisplay() | hooks.TurnEnd():
				self.running.clear()
			case _:
				pass

	def wait(self, screen: str) -> Wait | None:
		""" How the turn waits for it, given what the terminal shows, None while a tool runs. """
		if (tokens := terminal.counted(screen)) != self.tokens:
			self.tokens, self.heard_at = tokens, time.monotonic()
		return None if self.running else Wait(tokens, time.monotonic() - self.heard_at)

