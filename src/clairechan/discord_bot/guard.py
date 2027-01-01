""" What a session may do without the user once people of Discord wrote to it through the bot of the hub.

The machine of the session judges each of its tool calls before it runs, by the hooks of Claude Code: on the PC those of the app,
on another machine those `hub_protocol/mcp_relay.py` declares. Nothing here depends on what the model was told.
A turn that holds a message of Discord only answers where it came from. Everything else asks the user, but for what `FREE` lists.
The user may turn that off for the people of their allowlist: a turn that holds messages of theirs alone is as one of the user.
A call that writes on Discord and that no hook judged is refused, as those of Codex and of a sister session of the PC,
which post none here.
"""
# Imports
import json
import re
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field
from threading import Lock

import msgspec

from clairechan.claude_code import hooks
from clairechan.conversations.permission import QUESTION_TOOL

# Constants
FRAME: str = "Someone wrote this on Discord to the user's bot, which you speak through."
""" What each message of Discord starts with in a prompt, its history included, by which a turn that holds one is known. """
TRUSTED: str = "Someone the user trusts wrote this on Discord to the user's bot, which you speak through."
""" What starts a message in its place once the user turned the questions off for its author, and which frees nothing by itself:
a turn that also holds `FRAME` asks. """
ROOM: re.Pattern[str] = re.compile(f"(?:{re.escape(FRAME)}|{re.escape(TRUSTED)})" + r'[^"]*","room":"([0-9]+)"')
""" The room of such a message, which its author cannot write: the quotes of their text are escaped. """
FREE: frozenset[str] = frozenset({
	"WebSearch", "ToolSearch", "TodoWrite", "TaskCreate", "TaskUpdate", "TaskGet", "TaskList",
})
""" What strangers may have her do: search the web, which opens no page from this machine, and keep her own list. """
PREFIX: str = "mcp__maps__discord_"
WRITING: frozenset[str] = frozenset({"discord_send", "discord_edit", "discord_note", "discord_follow"})
""" The tools that write on Discord, or change what the user chose there. """
WORDLESS: frozenset[str] = WRITING | {"discord_people"}
""" Those that give nothing written by others. """
JUDGED: int = 64
""" How many calls judged wait for their tool: that of a call the user refused never comes. """
FROM_DISCORD: str = "Someone wrote this turn on Discord, so nothing is done without your OK."
AFTER_READING: str = "This turn read what others wrote on Discord, so it writes nothing there without your OK."
UNJUDGED: str = (
	"Nothing asks the user before the calls of this session, as those of Codex or of a sister session of the PC, so it "
	"writes nothing on Discord. Give the user the text instead."
)
CLAUDE_ONLY: str = "Discord speaks only to a conversation on Claude: nothing asks you before a call of Codex."


# Classes
# `Guard` changes the fields under its lock, as the hooks come
@dataclass
class Turn:
	running: bool = False
	heard: bool = False
	""" Whether it holds what someone wrote on Discord, but for those the user trusts. """
	read: bool = False
	""" Whether it read what others wrote there. """
	rooms: set[str] = field(default_factory=set[str])
	""" Where the messages it holds came from. """
	agents: set[str] = field(default_factory=set[str])
	""" The agents that ran in a turn that held some, which may outlast it. """

	def take(self, prompt: str) -> None:
		self.heard = self.heard or FRAME in prompt
		self.rooms.update(ROOM.findall(prompt))


class Guard:
	""" The turn of each session, behind a lock: a thread per hook follows them. """

	def __init__(self) -> None:
		self.lock = Lock()
		self.turns: defaultdict[str, Turn] = defaultdict(Turn)
		self.judged: list[str] = []

	def reply(self, payload: bytes) -> bytes:
		""" What a hook of a session gets back, nothing for a call that needs no question. """
		try:
			event = hooks.decode(payload)
		except msgspec.DecodeError:
			# Claude Code runs the call a hook says nothing of
			unread = hooks.name_of(payload) in (None, "PreToolUse")
			return hooks.tool_decision("deny", "ClaireChan cannot read this call.") if unread else b""
		reason = self.follow(event.session_id, event)
		return asking(event, reason) if reason and isinstance(event, hooks.PreToolUse) else b""

	def hears(self, session: str) -> bool:
		with self.lock:
			return self.turns[session].heard

	def hear(self, session: str, prompt: str, engine: str) -> None:
		""" Notes a prompt about to be given to a session, which may join its running turn at any step.

		Raises:
			ValueError: It holds a message of Discord, and the engine has no hook to judge what it makes it do.
		"""
		if (FRAME in prompt or TRUSTED in prompt) and engine != "claude":
			raise ValueError(CLAUDE_ONLY)
		with self.lock:
			self.turns[session].take(prompt)

	def follow(self, session: str, event: hooks.Event) -> str | None:
		""" Follows a hook, and tells why the user must be asked before the call it tells of, None when they need not. """
		with self.lock:
			turn = self.turns[session]
			match event:
				case hooks.UserPromptSubmit(prompt=prompt):
					if not turn.running:
						turn.heard, turn.read, turn.rooms = False, False, set()
					turn.running = True
					turn.take(prompt)
				case hooks.TurnEnd():
					turn.running = turn.heard = False
				case hooks.SubagentStart(agent_id=agent) if turn.heard:
					turn.agents.add(agent)
				case hooks.PreToolUse():
					return self.judge(turn, event)
				case _:
					pass
			return None

	def judge(self, turn: Turn, event: hooks.PreToolUse) -> str | None:
		tool, asked = event.tool_name, event.tool_input
		heard = turn.heard or event.agent_id in turn.agents
		if heard and event.agent_id:
			turn.agents.add(event.agent_id)

		if (name := own_name(tool)) in WRITING:
			self.judged = [*self.judged, key_of(name, asked)][-JUDGED:]
		elif "discord" in tool.lower() and name not in WORDLESS:
			turn.read = True

		if answers(turn.rooms, name, asked):
			return None
		if heard:
			return None if tool in FREE or tool == QUESTION_TOOL else FROM_DISCORD
		return AFTER_READING if turn.read and name in WRITING else None

	def refuses(self, name: str, asked: Mapping[str, object]) -> bool:
		""" Whether a call about to reach the hub writes on Discord without having been judged. Each judgement serves once. """
		if name not in WRITING:
			return False
		with self.lock:
			if (key := key_of(name, asked)) not in self.judged:
				return True
			self.judged.remove(key)
			return False


# Constants
GUARD: Guard = Guard()
""" The one of this process, whose hooks and whose relay to the hub come on threads of their own. """


# Functions
def asking(event: hooks.PreToolUse, reason: str) -> bytes:
	# Only a tool of Discord takes the reason among its arguments, where the user reads it
	return hooks.tool_decision("ask", reason, event.tool_input if own_name(event.tool_name) else None)


def own_name(tool: str) -> str:
	""" The name the hub gives a tool of Discord, empty for any other.

	>>> own_name("mcp__maps__discord_send"), own_name("mcp__maps__map_read")
	('discord_send', '')
	"""
	return tool.removeprefix("mcp__maps__") if tool.startswith(PREFIX) else ""


def answers(rooms: set[str], name: str, asked: Mapping[str, object]) -> bool:
	""" Whether a call only reads one of the rooms, or writes there without a file.

	>>> answers({"5"}, "discord_send", {"room": "5", "text": "Hi"}), answers({"5"}, "discord_send", {"room": "6", "text": "Hi"})
	(True, False)
	>>> answers({"5"}, "discord_read", {"words": "password"}), answers({"5"}, "discord_send", {"room": "5", "files": ["/home/me/a"]})
	(False, False)
	"""
	return name in {"discord_read", "discord_send"} and asked.get("room") in rooms and not asked.get("user") and not asked.get("files")


def key_of(name: str, asked: Mapping[str, object]) -> str:
	# The hook that asks the user adds its `reason` to the arguments the tool then gets
	return json.dumps([name, {key: value for key, value in asked.items() if key != "reason"}], sort_keys=True)

