""" What the conversation of a Discord post may do without the user, which each of its tool calls is judged by before it runs.

A turn is the owner's while it holds their words alone. All the others ask the user before all but what `FREE` lists:
its reply is public, so that even reading a file of this PC is the user's to allow.
Whatever is not known to come from the owner counts as not theirs: a prompt told again, one a session scheduled,
the message of another session, the end of a task. Nothing here depends on what the model was told.
One more right: the turn told the end of a sister session the owner had it start reads what that sister made,
and sends it to its own post.
"""
# Imports
import os
import re
import sys
import tempfile
import time
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from enum import Enum, auto
from pathlib import Path
from threading import Lock

import msgspec

from clairechan.app.sessions.user_turns import EXPECTED, NO_WORDS
from clairechan.claude_code import REPORT_PATH, hooks, secret_files
from clairechan.claude_code.joined import only_the_user_joined
from clairechan.conversations.permission import QUESTION_TOOL
from clairechan.hub_protocol.events import plain

# Constants
PREFIX: str = "mcp__clairechan__discord_"
READ: str = f"{PREFIX}read_channel"
ATTACHMENT: str = f"{PREFIX}attachment"
CHANNELS: str = f"{PREFIX}channels"
CREATE_POST: str = f"{PREFIX}create_post"
SEND_CHANNEL: str = f"{PREFIX}send_channel"
SISTER: str = "mcp__clairechan__child_session"
REPORTS_FOLDER: Path = Path(tempfile.gettempdir()) / "claire-reports"
""" Where a sister session writes its report: its mother of a post reads no other file without the user. """
FREE: frozenset[str] = frozenset({
	"WebSearch", "ToolSearch", "TodoWrite", "TaskCreate", "TaskUpdate", "TaskGet", "TaskList",
})
""" What strangers may have her do: search the web, which opens no page from this PC, and keep her own list. """
CHANNEL: re.Pattern[str] = re.compile(r"(?:.+ \((?:[0-9]+/)?)?([0-9]+)\)?")
""" A channel as the tools take it: its id, alone or after its name. """
ROOT: str = r"[A-Za-z]:[\\/]" if sys.platform == "win32" else "/"
ALONE: str = "" if sys.platform == "win32" else r"(?<![\w`:/.])"
NAMED: re.Pattern[str] = re.compile(rf"`({ROOT}[^`\n]+)`|{ALONE}({ROOT}[^\s`\"'<>|*?]+)")
""" A path a report names, between backquotes when it holds spaces. """


# Classes
class Ruling(Enum):
	OWN = auto()
	""" The owner asks for it: auto mode decides, as in any conversation of theirs. """
	FREE = auto()
	QUESTION = auto()
	""" It asks the user by itself. """
	ASK = auto()
	SECRET = auto()
	""" Refused, whoever asks. """


# `ForumTurns` changes the fields under its lock, as the hooks and the news of Discord come
@dataclass
class Turn:
	post: int
	expected: list[tuple[str, bool]] = field(default_factory=list[tuple[str, bool]])
	""" The prompts given to the session, which it has not told it took yet, each with whether the owner alone wrote it. """
	running: bool = False
	owned: bool = False
	attached: frozenset[int] = frozenset()
	""" The messages of the post whose files it may open. """
	agents: set[str] = field(default_factory=set[str])
	""" The agents that ran in a turn that was not the owner's, which may outlast it. """
	sisters: dict[Path, float] = field(default_factory=dict[Path, float])
	""" The reports of the sister sessions the owner had it start, with when it did. """
	ends: dict[str, list[Path]] = field(default_factory=dict[str, list[Path]])
	""" The prompts given to the session that tell the end of some of them, with their reports. """
	returning: list[Path] = field(default_factory=list[Path])
	""" The reports whose end the running turn was told. """


class ForumTurns:
	""" The turn of each conversation of a post, behind a lock: the Qt thread gives the prompts, the threads of the hooks follow. """

	def __init__(self) -> None:
		self.lock = Lock()
		self.turns: dict[str, Turn] = {}

	def watch(self, conversation: str, post: int) -> None:
		""" Judges from now on the calls of the conversation of a post. """
		with self.lock:
			self.turns.setdefault(conversation, Turn(post))

	def watches(self, conversation: str) -> bool:
		with self.lock:
			return conversation in self.turns

	def expect(self, conversation: str, text: str, *, owned: bool, attached: frozenset[int] = frozenset()) -> None:
		""" Notes a prompt about to be given to the session, `owned` when the owner alone wrote it. """
		with self.lock:
			if turn := self.turns.get(conversation):
				turn.expected = [*turn.expected, (plain(text), owned)][-EXPECTED:]
				turn.attached |= attached
				# It may join the running turn at any step
				turn.owned = turn.owned and owned

	def expect_end(self, conversation: str, text: str) -> None:
		""" Notes a prompt about to be given to the session that tells it a sister ended, by the report it names. """
		with self.lock:
			if not (turn := self.turns.get(conversation)):
				return
			if named := [path for path in (Path(found).resolve() for found in REPORT_PATH.findall(text)) if path in turn.sisters]:
				turn.ends[plain(text)] = named

	def is_owned(self, conversation: str) -> bool:
		""" Whether the running turn is the owner's, or the next one when none runs. """
		with self.lock:
			if not (turn := self.turns.get(conversation)):
				return False
			return turn.owned if turn.running else bool(turn.expected) and all(owned for _text, owned in turn.expected)

	def taint(self, conversation: str) -> None:
		""" The words of someone else came in: neither the turn that runs nor those about to are the owner's any more. """
		with self.lock:
			if turn := self.turns.get(conversation):
				turn.owned = False
				turn.returning = []
				turn.expected = [(text, False) for text, _owned in turn.expected]

	def over(self, conversation: str, *, died: bool) -> None:
		""" The turn ended without its hook, as one that was stopped. A session that `died` takes nothing of what it was given. """
		with self.lock:
			if turn := self.turns.get(conversation):
				turn.running = turn.owned = False
				turn.returning = []
				turn.expected = [] if died else turn.expected

	def follow(self, conversation: str, event: hooks.Event) -> Ruling | None:
		""" Follows a hook, and judges the call it tells of. None for any other hook, and for a conversation of no post. """
		with self.lock:
			if not (turn := self.turns.get(conversation)):
				return None
			match event:
				case hooks.UserPromptSubmit(prompt=prompt):
					take(turn, plain(prompt))
					return None
				case hooks.TurnEnd():
					turn.running = turn.owned = False
					turn.returning = []
					return None
				case hooks.SubagentStart(agent_id=agent) if not turn.owned:
					turn.agents.add(agent)
					return None
				case hooks.PreToolUse():
					pass
				case _:
					return None

			owned = turn.owned and event.agent_id not in turn.agents
			if event.agent_id and not owned:
				turn.agents.add(event.agent_id)
			if owned and event.tool_name == SISTER:
				turn.sisters |= dict.fromkeys(reports_of(event.tool_input), time.time())
			inside = reads_post(turn, event.tool_name, event.tool_input) or reads_report(turn, event.tool_name, event.tool_input)
			returned = {} if event.agent_id else {report: turn.sisters[report] for report in turn.returning}
			post = turn.post

		owned = owned and only_the_user_joined(Path(event.transcript_path))
		# What others wrote enters the turn with it, in its own post too, the call itself being the owner's still
		if gives_words(event.tool_name, event.tool_input):
			self.taint(conversation)
		if returned and not owned:
			inside = inside or reads_made(returned, event.tool_name, event.tool_input)
			owned = sends_made(returned, post, event.tool_name, event.tool_input)
		return ruling(event, owned=owned, inside=inside)


# Functions
def take(turn: Turn, prompt: str) -> None:
	""" A turn starts on a prompt, or the prompt joins it. Those that waited together come as one, which is nobody's. """
	owned = next((owned for text, owned in turn.expected if text == prompt), False)
	turn.expected = [(text, kept) for text, kept in turn.expected if text not in prompt]
	turn.owned = owned and (turn.owned or not turn.running)
	# A prompt that joins a running turn ends what the end of a sister allowed it
	turn.returning = [] if turn.running else turn.ends.pop(prompt, [])
	turn.running = True


def ruling(event: hooks.PreToolUse, *, owned: bool, inside: bool) -> Ruling:
	if secret_files.opens(event.tool_name, event.tool_input):
		return Ruling.SECRET
	if event.tool_name == QUESTION_TOOL:
		return Ruling.QUESTION
	if inside or event.tool_name in FREE:
		return Ruling.FREE
	return Ruling.OWN if owned else Ruling.ASK


def reads_post(turn: Turn, tool: str, tool_input: Mapping[str, object]) -> bool:
	""" Whether a call reads the post of the conversation, or a file joined to it. """
	if tool == READ:
		found = CHANNEL.fullmatch(str(tool_input.get("channel")))
		return found is not None and int(found[1]) == turn.post
	return tool == ATTACHMENT and str(tool_input.get("message")) in {str(message) for message in turn.attached}


def reports_of(tool_input: Mapping[str, object]) -> set[Path]:
	""" The reports the brief of a sister session names in the folder of the reports. """
	named = REPORT_PATH.findall(os.path.expandvars(str(tool_input.get("brief"))))
	folder = REPORTS_FOLDER.resolve()
	return {path for path in (Path(found).resolve() for found in named) if path.is_relative_to(folder)}


def reads_report(turn: Turn, tool: str, tool_input: Mapping[str, object]) -> bool:
	return tool == "Read" and Path(str(tool_input.get("file_path"))).resolve() in turn.sisters


def reads_made(returned: Mapping[Path, float], tool: str, tool_input: Mapping[str, object]) -> bool:
	return tool == "Read" and Path(str(tool_input.get("file_path"))).resolve() in made(returned)


def sends_made(returned: Mapping[Path, float], post: int, tool: str, tool_input: Mapping[str, object]) -> bool:
	""" Whether a call sends to the post of the conversation nothing but files its sisters made. """
	channel = CHANNEL.fullmatch(str(tool_input.get("channel")))
	if tool != SEND_CHANNEL or channel is None or int(channel[1]) != post:
		return False
	files: object = tool_input.get("attachments") or []
	try:
		paths = msgspec.json.decode(files, type=list[str]) if isinstance(files, str) else msgspec.convert(files, list[str])
	except msgspec.MsgspecError:
		return False
	return {Path(path).resolve() for path in paths} <= made(returned)


def made(returned: Mapping[Path, float]) -> set[Path]:
	""" The files sisters made: those their reports name, or lie in a folder they name, written since they started. """
	return {path.resolve() for report, since in returned.items() for path in named_in(report) if path.stat().st_mtime >= since}


def named_in(report: Path) -> Iterator[Path]:
	if not report.is_file():
		return
	yield report
	for quoted, bare in NAMED.findall(report.read_text(encoding="utf-8", errors="replace")):
		named = Path(quoted or bare.rstrip(".,;:)"))
		if named.is_file():
			yield named
		# Never the folder of the user, nor one that holds it
		elif named.is_dir() and not Path.home().is_relative_to(named.resolve()):
			yield from (each for each in named.iterdir() if each.is_file())


def gives_words(tool: str, tool_input: Mapping[str, object]) -> bool:
	""" Whether a call gives words that others wrote on Discord. The names of the channels count for none, those of posts do.

	>>> gives_words(CHANNELS, {}), gives_words(CHANNELS, {"parent": "12"}), gives_words(READ, {"channel": "12"})
	(False, True, True)
	>>> gives_words("mcp__clairechan__discord_send_channel", {}), gives_words("mcp__chat__search_discord", {})
	(False, True)
	"""
	if tool == CHANNELS:
		return bool(tool_input.get("parent"))
	return "discord" in tool.lower() and tool not in {*NO_WORDS, CREATE_POST}

