""" Which turns the user asked for without reading Discord, in which a session writes or transcribes without asking them again.

Whatever is not known to come from them counts as not asked: a prompt of Claude's apps, the end of a task,
the message of another session, a prompt told again after a restart.
What they write on the hub counts for a transcription alone.
"""
# Imports
from collections import defaultdict, deque
from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock

from clairechan.claude_code import NOTES_OPEN, hooks
from clairechan.claude_code.joined import only_the_user_joined
from clairechan.hub_protocol.events import plain

# Constants
SEND: str = "mcp__clairechan__discord_send_dm"
""" The tool that writes without a question, to a trusted recipient, in a turn the user asked for. """
TRANSCRIPTION: frozenset[str] = frozenset({
	"mcp__clairechan__discord_transcription_start", "mcp__clairechan__discord_transcription_stop",
})
""" Those that start and stop a transcription without a question in such a turn. """
NO_WORDS: frozenset[str] = frozenset({
	SEND, "mcp__clairechan__discord_send_channel", "mcp__clairechan__discord_recipients",
	"mcp__clairechan__discord_allow_recipient", "mcp__clairechan__discord_remove_recipient",
	"mcp__clairechan__discord_trust_recipient", "mcp__clairechan__discord_distrust_recipient",
})
""" The Discord tools that give nothing written by others. Each other one, and those of another MCP server, are taken to give some. """
EXPECTED: int = 8
""" How many requests may wait for their turn: an older one that never came is forgotten. """


# Classes
# `UserTurns` changes the fields under its lock, as the hooks come
@dataclass
class Turn:
	expected: deque[tuple[str, bool]] = field(default_factory=lambda: deque(maxlen=EXPECTED))
	""" The requests of the user given to the session, which it has not told it took yet, each with whether the hub sent it. """
	running: bool = False
	asked: bool = False
	""" Whether the running turn holds the user's requests alone, and nothing of Discord but the names below. """
	named: bool = False
	""" Whether a private message is asked about all the same:
	a transcription tool gave the turn names of channels, which others write, or a request of it came through the hub. """


class UserTurns:
	""" The turn of each conversation, behind a lock: the Qt thread gives the requests and the threads of the hooks follow them. """

	def __init__(self) -> None:
		self.lock = Lock()
		self.turns: defaultdict[str, Turn] = defaultdict(Turn)

	def expect(self, conversation: str, text: str, origin: str, *, from_hub: bool = False) -> None:
		""" Notes a request about to be given to a session, when it is the user's own words and nothing else. """
		if not origin and not text.startswith("/") and NOTES_OPEN not in text:
			with self.lock:
				self.turns[conversation].expected.append((plain(text), from_hub))

	def follow(self, conversation: str, event: hooks.Event) -> bool:
		""" Follows a hook, and tells whether it is a call that may do without a question, as the user asked for it. """
		with self.lock:
			turn = self.turns[conversation]
			match event:
				case hooks.UserPromptSubmit(prompt=prompt):
					known = next((request for request in turn.expected if request[0] == plain(prompt)), None)
					if known:
						turn.expected.remove(known)
						turn.named = turn.named or known[1]
					turn.asked = bool(known) and (turn.asked or not turn.running)
					turn.running = True
				case hooks.TurnEnd():
					turn.running = turn.asked = turn.named = False
				case hooks.PreToolUse(tool_name=tool) if tool in TRANSCRIPTION:
					turn.named = True
				case hooks.PreToolUse(tool_name=tool) if "discord" in tool.lower() and tool not in NO_WORDS:
					turn.asked = False
				case _:
					pass
			free = TRANSCRIPTION if turn.named else TRANSCRIPTION | {SEND}
			asked = turn.asked

		match event:
			case hooks.PreToolUse(tool_name=tool, agent_id="") if asked and tool in free:
				return only_the_user_joined(Path(event.transcript_path))
			case _:
				return False

