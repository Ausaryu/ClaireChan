""" The turns the user asked for, in which a trusted recipient of their Discord bot is written to without another question. """
# Imports
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request, urlopen

import pytest
from claude_hooks import body, event
from PySide6.QtWidgets import QApplication
from stouputils.typing import JsonDict
from waiting import eventually

from clairechan.app.sessions.hook_server import HookServer
from clairechan.app.sessions.sister_notes import SisterNotes
from clairechan.app.sessions.stream import StreamSession
from clairechan.app.sessions.user_turns import SEND, TRANSCRIPTION, UserTurns
from clairechan.claude_code import NOTES_OPEN

# Constants
ASKED: str = "Write to Ada."
SERVERS: list[HookServer] = []
""" The hook servers of the tests, which outlive them: Qt would free one under the thread that serves it. """


# Classes
class Conversation:
	""" A conversation whose transcript holds the request of the user. """

	def __init__(self, transcript: Path) -> None:
		self.turns = UserTurns()
		self.transcript = transcript
		self.write({"type": "user", "message": {"content": ASKED}})

	def write(self, row: JsonDict) -> None:
		with self.transcript.open("a", encoding="utf-8") as file:
			file.write(json.dumps(row) + "\n")

	def expect(self, text: str = ASKED, origin: str = "") -> None:
		self.turns.expect("c1", text, origin)

	def hook(self, name: str, **fields: object) -> bool:
		return self.turns.follow("c1", event(name, **{"transcript_path": str(self.transcript), **fields}))

	def prompt(self, text: str = ASKED) -> None:
		assert not self.hook("UserPromptSubmit", prompt=text)

	def call(self, tool: str, **fields: object) -> bool:
		return self.hook("PreToolUse", tool_name=tool, tool_input={}, **fields)

	def sends(self, **fields: object) -> bool:
		""" Whether a private message sent now is known to be asked for by the user. """
		return self.call(SEND, **fields)


# Functions
@pytest.fixture
def conversation(tmp_path: Path) -> Conversation:
	return Conversation(tmp_path / "s1.jsonl")


def test_the_request_of_the_user_covers_its_turn_and_no_other(conversation: Conversation) -> None:
	conversation.expect()
	conversation.prompt("Write to  Ada.")
	assert conversation.sends()
	assert not conversation.call("Bash")
	assert not conversation.call("mcp__clairechan__discord_send_channel")
	assert conversation.sends()
	conversation.hook("Stop")
	assert not conversation.sends()
	# The same words again, which nobody gave the session
	conversation.prompt()
	assert not conversation.sends()


@pytest.mark.parametrize("tool", sorted(TRANSCRIPTION))
def test_a_transcription_the_user_asks_for_needs_no_question_once_the_channels_are_named(
	conversation: Conversation, tool: str,
) -> None:
	conversation.expect()
	conversation.prompt()
	# The first call names the channels, whose names others wrote: enough for the second, not for a private message
	assert conversation.call(tool) and conversation.call(tool)
	assert not conversation.sends()
	assert not conversation.call(tool, agent_id="a1")
	conversation.call("mcp__clairechan__discord_read_channel")
	assert not conversation.call(tool)
	conversation.hook("Stop")

	conversation.expect(origin="child")
	conversation.prompt()
	assert not conversation.call(tool)
	conversation.hook("Stop")
	conversation.expect()
	conversation.prompt()
	assert conversation.sends()


def test_a_request_written_on_the_hub_covers_a_transcription_alone(conversation: Conversation) -> None:
	conversation.turns.expect("c1", ASKED, "", from_hub=True)
	conversation.prompt()
	assert all(conversation.call(tool) for tool in TRANSCRIPTION)
	assert not conversation.sends()


@pytest.mark.parametrize(("text", "origin"), [
	(ASKED, "child"), ("/ask Write to Ada.", ""), (f"{NOTES_OPEN}\nIt ended.\n{ASKED}", ""),
])
def test_what_the_app_writes_is_not_a_request_of_the_user(conversation: Conversation, text: str, origin: str) -> None:
	conversation.expect(text, origin)
	conversation.prompt(text)
	assert not conversation.sends()


@pytest.mark.parametrize("tool", [
	"mcp__clairechan__discord_read_dms", "mcp__clairechan__discord_wait_dm", "mcp__clairechan__discord_read_channel",
	"mcp__clairechan__discord_search", "mcp__clairechan__discord_attachment", "mcp__clairechan__discord_online",
	"mcp__clairechan__discord_channels", "mcp__a_discord_bot__read",
])
def test_reading_discord_ends_what_the_user_asked_for_until_their_next_request(conversation: Conversation, tool: str) -> None:
	conversation.expect()
	conversation.prompt()
	conversation.call(tool, agent_id="a1")
	assert not conversation.sends()
	# One more request within the turn does not take back what was read
	conversation.expect()
	conversation.prompt()
	assert not conversation.sends()
	conversation.hook("Stop")
	conversation.expect()
	conversation.prompt()
	assert conversation.sends()


def test_a_turn_someone_else_opened_or_joined_is_not_the_users(conversation: Conversation) -> None:
	conversation.prompt("<task-notification>It ended.</task-notification>")
	conversation.expect()
	conversation.prompt()
	assert not conversation.sends()
	conversation.hook("Stop")

	conversation.expect()
	conversation.prompt()
	conversation.prompt("A message of another session")
	assert not conversation.sends()
	conversation.hook("Stop")

	# The transcript alone tells of what joined the turn without a hook
	conversation.expect()
	conversation.prompt()
	assert conversation.sends()
	conversation.write({"type": "attachment", "attachment": {"type": "queued_command", "prompt": "Hi", "origin": {"kind": "peer"}}})
	assert not conversation.sends()


def test_a_subagent_or_an_unreadable_transcript_leaves_a_doubt(conversation: Conversation, tmp_path: Path) -> None:
	conversation.expect()
	conversation.prompt()
	assert not conversation.sends(agent_id="a1")
	assert not conversation.sends(transcript_path=str(tmp_path / "none.jsonl"))
	assert conversation.sends()


def test_the_end_of_a_sister_joins_the_next_prompt_of_its_parent_once_which_is_no_longer_the_users_alone(
	app: QApplication, tmp_path: Path,
) -> None:
	conversation = Conversation(tmp_path / "s1.jsonl")
	judged: list[bool] = []

	def ask_first(tool: str, tool_input: JsonDict, task: str, *, by_user: bool) -> str | None:
		judged.append(by_user)
		return None

	# Another process of the app kept it, before a restart
	SisterNotes().add("c1", "Tests ended.")
	server = HookServer(ask_first, StreamSession)
	SERVERS.append(server)

	def post(to: str, name: str, **fields: object) -> bytes:
		with urlopen(Request(f"{server.url}/{to}", body(name, transcript_path=str(conversation.transcript), **fields))) as reply:
			return reply.read()

	def turns() -> list[bytes]:
		learned = [post("c2", "UserPromptSubmit", prompt=ASKED), post("c1", "UserPromptSubmit", prompt="/compact")]
		for _ in range(2):
			server.turns.expect("c1", ASKED, "")
			learned.append(post("c1", "UserPromptSubmit", prompt=ASKED))
			post("c1", "PreToolUse", tool_name=SEND, tool_input={})
			post("c1", "Stop")
		return learned

	with ThreadPoolExecutor() as pool:
		posted = pool.submit(turns)
		eventually(posted.done, "the hooks to be answered")
		learned = posted.result()
	assert [b"Tests ended." in reply for reply in learned] == [False, False, True, False]
	assert judged == [False, True]


def test_the_hook_server_tells_who_judges_a_call_that_the_user_asked_for_it(app: QApplication, tmp_path: Path) -> None:
	conversation = Conversation(tmp_path / "s1.jsonl")
	judged: list[bool] = []

	def ask_first(tool: str, tool_input: JsonDict, task: str, *, by_user: bool) -> str | None:
		judged.append(by_user)
		return None

	server = HookServer(ask_first, StreamSession)
	SERVERS.append(server)
	server.turns.expect("c1", ASKED, "")

	def post(name: str, **fields: object) -> None:
		with urlopen(Request(f"{server.url}/c1", body(name, transcript_path=str(conversation.transcript), **fields))):
			pass

	def turn() -> None:
		post("PreToolUse", tool_name=SEND, tool_input={})
		post("UserPromptSubmit", prompt=ASKED)
		post("PreToolUse", tool_name=SEND, tool_input={})

	with ThreadPoolExecutor() as pool:
		posted = pool.submit(turn)
		eventually(posted.done, "the hooks to be answered")
		posted.result()
	assert judged == [False, True]

