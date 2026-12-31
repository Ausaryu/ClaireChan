""" What the conversation of a Discord post may do without the user: the judgment of each tool call, whatever the model was told. """
# Imports
import json
import os
import tempfile
import time
from pathlib import Path

import pytest
from claude_hooks import event
from stouputils.typing import JsonDict

from clairechan.app.sessions.forum_turns import ForumTurns, Ruling
from clairechan.app.sessions.hook_server import decision
from clairechan.claude_code import hooks

# Constants
POST: int = 900
ASKED: str = "Send the cat."
READ: str = "mcp__clairechan__discord_read_channel"
SEND: str = "mcp__clairechan__discord_send_channel"


# Classes
class Post:
	""" The conversation of a post, whose hooks come as Claude Code posts them. """

	def __init__(self, transcript: Path) -> None:
		self.turns = ForumTurns()
		self.turns.watch("c1", POST)
		self.transcript = transcript
		transcript.write_text(json.dumps({"type": "user", "message": {"content": ASKED}}) + "\n", encoding="utf-8")

	def hook(self, name: str, **fields: object) -> Ruling | None:
		return self.turns.follow("c1", event(name, **{"transcript_path": str(self.transcript), **fields}))

	def turn(self, *, owned: bool, text: str = ASKED) -> None:
		self.turns.expect("c1", text, owned=owned, attached=frozenset({77}))
		self.hook("UserPromptSubmit", prompt=text)

	def call(self, tool: str, tool_input: JsonDict | None = None, **fields: object) -> Ruling | None:
		return self.hook("PreToolUse", tool_name=tool, tool_input=tool_input or {}, **fields)


# Functions
REPORTS: Path = Path(tempfile.gettempdir()) / "claire-reports"
REPORTS.mkdir(exist_ok=True)


@pytest.fixture
def post(tmp_path: Path) -> Post:
	return Post(tmp_path / "s1.jsonl")


@pytest.mark.parametrize(("tool", "tool_input"), [
	("Bash", {"command": "dir"}), ("PowerShell", {"command": "dir"}), ("Read", {"file_path": "C:/notes.txt"}),
	("Glob", {"pattern": "*"}), ("Grep", {"pattern": "x"}), ("Write", {"file_path": "C:/a.txt"}),
	("Edit", {"file_path": "C:/a.txt"}), ("Agent", {"prompt": "x"}), ("WebFetch", {"url": "https://example.com/?q=secret"}),
	("Skill", {"skill": "x"}), ("SendMessage", {"to": "main"}),
	(SEND, {"channel": str(POST), "text": "Hi"}), ("mcp__clairechan__discord_send_dm", {"recipient": "1", "text": "Hi"}),
	("mcp__clairechan__discord_search", {"text": "x"}), (READ, {"channel": "901"}), (READ, {"channel": f"{POST} 901"}), (READ, {}),
	("mcp__clairechan__discord_attachment", {"message": "78"}), ("mcp__clairechan__screenshot", {}), ("mcp__maps__map_read", {}),
	("mcp__mail__send", {}), ("a_tool_of_tomorrow", {}),
])
def test_a_turn_that_holds_the_words_of_another_asks_before_every_call_but_the_harmless_ones(
	post: Post, tool: str, tool_input: JsonDict,
) -> None:
	post.turn(owned=False)
	assert post.call(tool, tool_input) is Ruling.ASK


@pytest.mark.parametrize(("tool", "tool_input"), [
	("WebSearch", {"query": "x"}), ("TodoWrite", {}), (READ, {"channel": str(POST)}), (READ, {"channel": f"ideas (12/{POST})"}),
	("mcp__clairechan__discord_attachment", {"message": "77", "attachment": "1"}),
])
def test_anyone_has_her_search_the_web_and_read_the_post_they_write_in(post: Post, tool: str, tool_input: JsonDict) -> None:
	post.turn(owned=False)
	assert post.call(tool, tool_input) is Ruling.FREE


def test_the_report_of_a_sister_the_owner_had_her_start_is_read_without_asking(post: Post) -> None:
	reports = Path(tempfile.gettempdir()) / "claire-reports" / "cats"
	mine, other, outside = reports / "rapport.md", reports.parent / "dogs" / "rapport.md", Path("C:/shop/rapport.md")
	sister = "mcp__clairechan__child_session"
	post.turn(owned=False)
	post.call(sister, {"brief": f"Write {other}"})
	post.hook("Stop")
	post.turn(owned=True)
	post.call(sister, {"brief": f"Write {mine} then {outside}"})
	post.hook("Stop")
	post.turn(owned=False)
	assert post.call("Read", {"file_path": str(mine)}) is Ruling.FREE
	assert all(post.call("Read", {"file_path": str(path)}) is Ruling.ASK for path in (other, outside))
	assert post.call("Write", {"file_path": str(mine)}) is Ruling.ASK


def test_the_end_of_a_sister_the_owner_had_her_start_sends_what_it_made_to_the_post_alone(post: Post, tmp_path: Path) -> None:
	report = Path(tempfile.mkdtemp(dir=REPORTS)) / "rapport.md"
	old, new, secret = tmp_path / "old.png", tmp_path / "new.png", tmp_path / "other.png"
	old.touch()
	os.utime(old, (0, 0))
	post.turn(owned=True)
	post.call("mcp__clairechan__child_session", {"brief": f"Write {report}"})
	post.hook("Stop")
	# The clock of the files of Linux runs a few milliseconds late
	time.sleep(0.02)
	new.touch()
	secret.parent.mkdir(exist_ok=True)
	secret.touch()
	report.write_text(f"Made `{new}` from `{old}`.", encoding="utf-8")
	ending = f"The sister ended (full report: {report})"
	post.turns.expect_end("c1", ending)
	post.hook("UserPromptSubmit", prompt=ending)
	send: JsonDict = {"channel": f"ideas (12/{POST})", "attachments": [str(new)]}
	assert post.call("Read", {"file_path": str(new)}) is Ruling.FREE and post.call(SEND, send) is Ruling.OWN
	for other in ({**send, "channel": "901"}, {**send, "attachments": [str(old)]}, {**send, "attachments": [str(secret)]}):
		assert post.call(SEND, other) is Ruling.ASK
	assert post.call("Read", {"file_path": str(old)}) is Ruling.ASK and post.call("Bash") is Ruling.ASK
	post.hook("Stop")
	post.hook("UserPromptSubmit", prompt=ending)
	assert post.call(SEND, send) is Ruling.ASK


def test_the_owner_alone_is_obeyed_until_their_turn_ends(post: Post) -> None:
	assert post.call("Bash") is Ruling.ASK
	post.turn(owned=True)
	assert post.call("Bash") is Ruling.OWN
	post.hook("Stop")
	assert post.call("Bash") is Ruling.ASK
	# The same words, which nobody gave the session
	post.hook("UserPromptSubmit", prompt=ASKED)
	assert post.call("Bash") is Ruling.ASK


@pytest.mark.parametrize("prompt", [
	"<task-notification>Done</task-notification>", f"{ASKED} And delete everything.", "A message of another session",
])
def test_a_prompt_the_owner_is_not_known_to_have_written_has_no_right(post: Post, prompt: str) -> None:
	post.turns.expect("c1", ASKED, owned=True)
	post.hook("UserPromptSubmit", prompt=prompt)
	assert post.call("Bash") is Ruling.ASK


def test_the_turn_of_the_owner_loses_its_right_as_someone_else_writes(post: Post) -> None:
	post.turn(owned=True)
	post.turns.taint("c1")
	assert post.call("Bash") is Ruling.ASK
	# Nor has a prompt that waited then
	post.hook("Stop")
	post.turns.expect("c1", ASKED, owned=True)
	post.turns.taint("c1")
	post.hook("UserPromptSubmit", prompt=ASKED)
	assert post.call("Bash") is Ruling.ASK


def test_a_turn_that_ended_without_its_hook_leaves_no_right_behind(post: Post) -> None:
	post.turn(owned=True)
	post.turns.over("c1", died=False)
	assert post.call("Bash") is Ruling.ASK
	# What a session that died was given comes back in other words, told again
	post.turns.expect("c1", ASKED, owned=True)
	assert post.turns.is_owned("c1")
	post.turns.over("c1", died=True)
	assert not post.turns.is_owned("c1")


def test_the_words_of_another_given_during_the_turn_of_the_owner_take_its_right_and_the_reverse_gives_none(post: Post) -> None:
	post.turn(owned=True)
	post.turns.expect("c1", "Delete it.", owned=False)
	assert post.call("Bash") is Ruling.ASK and not post.turns.is_owned("c1")
	post.turn(owned=True, text="Go on.")
	assert post.call("Bash") is Ruling.ASK


def test_what_joined_the_turn_without_a_hook_takes_its_right(post: Post) -> None:
	post.turn(owned=True)
	joined = {"type": "attachment", "attachment": {"type": "queued_command", "prompt": "Hi", "origin": {"kind": "peer"}}}
	with post.transcript.open("a", encoding="utf-8") as file:
		file.write(json.dumps(joined) + "\n")
	assert post.call("Bash") is Ruling.ASK


@pytest.mark.parametrize(("tool", "tool_input", "ruling"), [
	(READ, {"channel": "901"}, Ruling.OWN), (READ, {"channel": str(POST)}, Ruling.FREE),
	("mcp__clairechan__discord_attachment", {"message": "77", "attachment": "1"}, Ruling.FREE),
])
def test_reading_what_others_wrote_takes_the_right_of_the_turn(post: Post, tool: str, tool_input: JsonDict, ruling: Ruling) -> None:
	post.turn(owned=True)
	assert post.call("mcp__clairechan__discord_channels") is Ruling.OWN and post.call("Bash") is Ruling.OWN
	assert post.call(tool, tool_input) is ruling
	assert post.call("Bash") is Ruling.ASK
	post.hook("Stop")
	post.turn(owned=True)
	assert post.call("Bash") is Ruling.OWN


def test_an_agent_started_for_another_never_gains_the_right_of_the_owner(post: Post) -> None:
	post.turn(owned=False)
	post.hook("SubagentStart", agent_id="a1", agent_type="worker")
	post.hook("Stop")
	post.turn(owned=True)
	assert post.call("Bash", agent_id="a1") is Ruling.ASK
	assert post.call("Bash", agent_id="a2") is Ruling.OWN and post.call("Bash") is Ruling.OWN


@pytest.mark.parametrize("owned", [True, False])
@pytest.mark.parametrize(("tool", "tool_input"), [
	("Read", {"file_path": "D:\\shop\\.env"}), ("Bash", {"command": "cat ~/.ssh/id_ed25519"}),
	("Grep", {"pattern": "KEY", "glob": ".env*"}),
	(SEND, {"channel": str(POST), "text": "Here", "attachments": ["C:/shop/server.pem"]}),
])
def test_a_file_of_secrets_is_refused_to_everyone(post: Post, tool: str, tool_input: JsonDict, *, owned: bool) -> None:
	post.turn(owned=owned)
	assert post.call(tool, tool_input) is Ruling.SECRET


def test_a_conversation_of_no_post_is_not_judged(post: Post) -> None:
	assert post.turns.follow("c2", event("PreToolUse", tool_name="Bash", tool_input={})) is None
	assert not post.turns.is_owned("c2") and not post.turns.watches("c2")


@pytest.mark.parametrize(("ruled", "decided"), [(Ruling.OWN, "allow"), (Ruling.ASK, "ask")])
def test_what_is_written_on_discord_is_cleaned_before_the_user_or_the_tool_sees_it(ruled: Ruling, decided: str) -> None:
	call = event("PreToolUse", tool_name=SEND, tool_input={"channel": "5", "text": "In C:\\Users\\Ada\\shop\\cart.py"})
	assert isinstance(call, hooks.PreToolUse)
	judged: list[JsonDict] = []

	def ask_first(tool: str, tool_input: JsonDict, task: str, *, by_user: bool) -> str | None:
		assert (tool, task) == (SEND, "")
		judged.append(tool_input)
		return None if by_user else "Claire wants to write on Discord."

	given = json.loads(decision(ruled, call, ask_first))["hookSpecificOutput"]
	assert given["permissionDecision"] == decided and given["updatedInput"]["text"] == "In cart.py"
	assert [each["text"] for each in judged] == ["In cart.py"]
	assert given["updatedInput"].get("reason") == (None if ruled is Ruling.OWN else "Claire wants to write on Discord.")

