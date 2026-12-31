""" The session of the conversation of a Discord post: a headless Claude Code, in either mode, whose calls `ForumTurns` judges.

It starts in the `default` permission mode, and takes the auto mode for the turns of the owner alone.
The hook decides, and the mode is what holds if the hook does not answer:
Claude Code then asks the user, as nobody told it that the turn is theirs.
"""
# Imports
from collections.abc import Sequence
from typing import override

from clairechan.app import loop
from clairechan.app.sessions.forum_turns import ForumTurns
from clairechan.app.sessions.prompt import CLAIRE, FORUM_RULES
from clairechan.app.sessions.stream import HeadlessProcess, StreamSession
from clairechan.claude_code import hooks, stream
from clairechan.config import Config
from clairechan.paths import FORUM_PROMPT

# Constants
JUDGED_S: float = 60.0
""" How long Claude Code waits for the judgment of a call, far more than it takes: past it, the call goes on without one. """


# Classes
class ForumSession(StreamSession):
	guarded = True
	forums: ForumTurns
	""" Whose each turn is, set as the core opens the session. """

	@override
	def start(self, config: Config) -> None:
		local = FORUM_PROMPT.read_text(encoding="utf-8").strip() if FORUM_PROMPT.exists() else ""
		self.intro = f"{CLAIRE}{FORUM_RULES}\n{local}".strip() + "\n"
		super().start(config)

	@override
	def hook_timeouts(self) -> dict[str, float]:
		return {"PreToolUse": JUDGED_S}

	@override
	def send(self, prompt: str, images: Sequence[stream.Image] = ()) -> None:
		# Before the prompt: the loop starts what it is given in order, and each writes its line first
		self.follow_owner()
		super().send(prompt, images)

	@override
	def on_hook(self, event: hooks.Event) -> None:
		super().on_hook(event)
		if isinstance(event, hooks.TurnEnd):
			self.follow_owner()

	def follow_owner(self) -> None:
		""" Has Claude Code decide by itself in a turn of the owner, and ask in any other. """
		if isinstance(self.process, HeadlessProcess):
			loop.submit(self.process.set_mode("auto" if self.forums.is_owned(self.conversation.id) else "default"))

