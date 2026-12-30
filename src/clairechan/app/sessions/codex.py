""" A Codex session followed as a Claude Code: what it tells becomes the hook events that drive the turn, the avatar and the voice. """
# Imports
import uuid
from typing import TYPE_CHECKING

import msgspec

from clairechan.app.sessions.stream import StreamSession
from clairechan.claude_code import hooks
from clairechan.engines.codex_process import CodexProcess, account_list
from clairechan.engines.engine import Told
from clairechan.hub_protocol import to_hub

if TYPE_CHECKING:
	from clairechan.app.core import Core

# Constants
SPOKEN: str = "<spoken-ja>"
""" What opens the line said aloud at the end of a reply, as `CodexProcess.identify` asks for it. """


# Functions
def on_told(core: Core, engine: CodexProcess, session: StreamSession, told: Told, left: list[str]) -> None:
	""" Has what Codex told followed as what the hooks of a Claude Code tell, and hands it to its session. """
	if isinstance(told, to_hub.Session):
		session.model = engine.model
		session.conversation.session = told.session
		session.started.set()
		core.registry.save()
		if core.hub:
			core.hub.link.send(account_list(core.pool))

	if isinstance(told, to_hub.Said | to_hub.Writing):
		told = msgspec.structs.replace(told, text=shown(told.text))
	if event := hook_of(engine, told, compacting=session.compacting):
		core.on_hook(engine.conversation, event)
		if isinstance(event, hooks.Stop):
			assert isinstance(told, to_hub.Reply)
			told = to_hub.Reply(text=event.text, images=told.images)
	if not isinstance(told, to_hub.Prompt):
		session.on_told(told, left)


def hook_of(engine: CodexProcess, told: Told, *, compacting: bool) -> hooks.Event | None:
	""" The event a Claude Code's hook would post of what Codex told, None for what no hook posts. """
	fields = {"session_id": engine.session, "transcript_path": "", "cwd": str(engine.cwd)}
	match told:
		case to_hub.Prompt(text="/compact"):
			return hooks.PreCompact(trigger="manual", **fields)
		case to_hub.Reply() if compacting:
			return hooks.PostCompact(trigger="manual", **fields)
		case to_hub.Prompt(text=text):
			return hooks.UserPromptSubmit(prompt=text, **fields)
		case to_hub.Tool(tool=tool, input=data):
			return hooks.PreToolUse(tool_name=tool, tool_input=dict(data), **fields)
		case to_hub.Said(text=text):
			return hooks.MessageDisplay(message_id=str(uuid.uuid4()), delta=text, final=True, index=0, **fields)
		case to_hub.Reply(text=text):
			reply, marker, speech = text.rstrip().rpartition(SPOKEN)
			if marker and reply.strip() and speech.endswith("</spoken-ja>"):
				spoken = speech.removesuffix("</spoken-ja>").strip()
				return hooks.Stop(last_assistant_message=reply.rstrip(), spoken=spoken, **fields)
			return hooks.Stop(last_assistant_message=text, **fields)
		case to_hub.Failed(text=text):
			return hooks.StopFailure(error=text, **fields)
		case _:
			return None


def shown(text: str) -> str:
	""" A text Codex is writing without the line said aloud that ends a reply, nor the start of its tag.

	>>> shown("Fait.\\n<spoken-ja>できた"), shown("Fait.\\n<spok"), shown("1 < 2"), shown("Un <b>mot</b>")
	('Fait.', 'Fait.', '1 < 2', 'Un <b>mot</b>')
	"""
	text = text.partition(SPOKEN)[0]
	before, mark, tag = text.rpartition("<")
	return (before if mark and SPOKEN.startswith(mark + tag) else text).rstrip()

