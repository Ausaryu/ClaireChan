""" What the PC tells the hub of the work of its conversations: their background commands, and how far their turns are. """
# Imports
import asyncio
import math
import time
from pathlib import Path
from typing import TYPE_CHECKING

import msgspec
from PySide6.QtCore import QTimer

from clairechan.app import loop
from clairechan.app.sessions.remote.typed_into import TypedSession
from clairechan.claude_code import transcripts
from clairechan.hub_protocol import shell_tasks, to_runner

if TYPE_CHECKING:
	from clairechan.app.hub_link.bridge import HubBridge

# Constants
BEAT_MS: int = 3000
""" How often the hub is told how far the turns someone looks at are, whose model may reason for minutes without a step. """


# Classes
class Beat(QTimer):
	""" Tells the hub how far the running turns the clients show are, between their steps too. """

	def __init__(self, bridge: HubBridge) -> None:
		super().__init__(bridge, interval=BEAT_MS)
		self.bridge = bridge
		self.timeout.connect(self.tell)

	def tell(self) -> None:
		for conversation in self.bridge.link.writer.followed:
			session = self.bridge.core.sessions.get(conversation)
			if session and session.busy and session.transcript:
				tell_live(self.bridge, conversation, Path(session.transcript))


# Functions
def transcript_of(bridge: HubBridge, conversation_id: str) -> tuple[Path, str] | None:
	""" The transcript of a conversation the PC holds, one of hers, a child session's or a terminal's, and the folder it works in. """
	conversation = bridge.core.registry.get(conversation_id)
	child = bridge.child_sessions.get(conversation_id)
	session = (conversation.session if conversation else "") or (child.session if child else "") or conversation_id
	live = bridge.core.sessions.get(conversation_id)
	found = (transcripts.sessions(session, live.account.projects) if live else []) or bridge.core.pool.transcripts(session)
	cwd = (conversation.cwd if conversation else "") or (child.cwd if child else "")
	cwd = cwd or (entry.cwd if (entry := bridge.known.get(conversation_id)) else "")
	return (found[0], cwd) if found else None


def running_since(bridge: HubBridge, conversation_id: str) -> float:
	""" Since when the Claude Code of a conversation runs, as `Work.read` takes it.
	A terminal's is not known to run, nor is that of a child session whose turn ended. """
	if live := bridge.core.sessions.get(conversation_id):
		return time.time() - (time.monotonic() - live.started_at)
	child = bridge.child_sessions.get(conversation_id)
	return 0.0 if child and child.state == "running" else math.inf


def answer(bridge: HubBridge, asked: to_runner.Tasks) -> None:
	found, since = transcript_of(bridge, asked.conversation), running_since(bridge, asked.conversation)

	async def tell() -> None:
		bridge.link.send(await asyncio.to_thread(shell_tasks.answer, asked, found[0] if found else None, since))

	loop.submit(tell())


def tell_live(bridge: HubBridge, conversation_id: str, transcript: Path) -> None:
	since, session = running_since(bridge, conversation_id), bridge.core.sessions.get(conversation_id)
	# Only a terminal shows what its model writes before the first step
	wait = session.model_wait() if isinstance(session, TypedSession) else None

	async def tell() -> None:
		if await bridge.link.pulse.due(conversation_id):
			live = await asyncio.to_thread(shell_tasks.live, transcript, since)
			if wait:
				live = msgspec.structs.replace(live, tokens=max(live.tokens, wait.tokens), quiet=round(wait.quiet_s))
			bridge.link.tell(conversation_id, live)

	loop.submit(tell())

