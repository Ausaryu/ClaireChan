""" The terminals as the hub relays them, and the commands a session has run as root there. """
# Imports
import json

import msgspec
import pytest
from fastapi.testclient import TestClient
from hub_clients import decoded, receive_until, runner, send

from clairechan.hub.store import Store
from clairechan.hub_protocol import shell_asks, to_hub, to_runner
from clairechan.hub_protocol.events import tool_of

# Constants
LONG: str = "apt install " + " ".join(f"package-{number}" for number in range(100))


# Functions
def called(command: str) -> to_hub.Mcp:
	return call("terminal_sudo", command=command)


def call(tool: str, **arguments: str) -> to_hub.Mcp:
	params = {"name": tool, "arguments": arguments}
	return to_hub.Mcp(call="c", request=msgspec.Raw(json.dumps({"id": 1, "method": "tools/call", "params": params}).encode()))


@pytest.mark.parametrize("order", ["call first", "step first"])
def test_a_command_reaches_the_terminal_of_its_conversation_whole_and_its_end_the_session(
	client: TestClient, store: Store, order: str,
) -> None:
	conversation = store.create("Le site")
	conversation.runner, conversation.cwd = "server", "/srv/site"
	store.save(conversation)
	phone = store.pair("phone", "client")
	with (
		runner(client, store.pair("server", "runner")) as server,
		client.websocket_connect(f"/ws/client?token={phone}") as page,
	):
		step = to_hub.Event(conversation=conversation.id, event=tool_of("mcp__maps__terminal_sudo", {"command": LONG}))
		for message in (called(LONG), step) if order == "call first" else (step, called(LONG)):
			send(server, message)
		asked = decoded(receive_until(server, "shell"))
		assert asked == shell_asks.Ask(conversation.id, shell_asks.Sudo(LONG), "/srv/site")
		assert receive_until(page, "shell_asked")["conversation"] == conversation.id

		send(server, to_hub.Event(conversation=conversation.id, event=to_hub.Reply(text="Tape ton mot de passe.")))
		send(server, shell_asks.Printed(conversation.id, "", ran=shell_asks.Ran(LONG, 100, "E: Unable to locate package")))
		send(server, shell_asks.Printed(conversation.id, "", ended=True))
		assert receive_until(page, "shell")["ended"], "a page that shows no terminal is told too, for it not to open"
		prompt = receive_until(server, "prompt")
		assert prompt["conversation"] == conversation.id
		assert "exit code 100" in prompt["text"] and "Unable to locate package" in prompt["text"]


def test_the_same_command_of_two_conversations_runs_in_each_and_only_their_machine_tells_its_end(
	client: TestClient, store: Store,
) -> None:
	both = [store.create("Le site"), store.create("Le menu")]
	for each in both:
		each.runner = "server"
		store.save(each)
	with (
		runner(client, store.pair("server", "runner")) as server,
		runner(client, store.pair("other", "runner")) as other,
	):
		for _ in both:
			send(server, called("true"))
		for each in both:
			send(server, to_hub.Event(conversation=each.id, event=tool_of("mcp__maps__terminal_sudo", {"command": "true"})))
		assert {receive_until(server, "shell")["conversation"] for _ in both} == {each.id for each in both}

		send(other, shell_asks.Printed(both[0].id, "", ran=shell_asks.Ran("true", 0, "forged")))
		send(other, call("terminal_open"))
		receive_until(other, "mcp_answer")
		send(server, shell_asks.Printed(both[0].id, "", ran=shell_asks.Ran("true", 0, "done")))
		assert "done" in receive_until(server, "prompt")["text"]


def test_a_command_never_follows_its_conversation_to_another_machine(client: TestClient, store: Store) -> None:
	conversation = store.create("Le site")
	conversation.runner = "server"
	store.save(conversation)
	with (
		runner(client, store.pair("server", "runner")) as server,
		runner(client, store.pair("other", "runner")) as other,
	):
		send(server, to_hub.Event(conversation=conversation.id, event=tool_of("mcp__maps__terminal_sudo", {"command": "true"})))
		send(server, call("terminal_open"))
		receive_until(server, "mcp_answer")
		conversation.runner = "other"
		store.save(conversation)
		send(server, called("true"))
		assert "did not run" in receive_until(other, "prompt")["text"]


def test_a_command_that_would_not_show_as_it_is_is_refused(client: TestClient, store: Store) -> None:
	with runner(client, store.pair("server", "runner")) as server:
		send(server, called("true\x1b[2K; rm -r /srv"))
		answer = decoded(receive_until(server, "mcp_answer"))
		assert isinstance(answer, to_runner.McpAnswer) and json.loads(bytes(answer.answer))["result"]["isError"]


def test_a_session_is_told_of_the_terminal_as_it_starts(client: TestClient, store: Store) -> None:
	with runner(client, store.pair("server", "runner")) as server:
		starting = {"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}
		send(server, to_hub.Mcp(call="c", request=msgspec.Raw(json.dumps(starting).encode())))
		answer = decoded(receive_until(server, "mcp_answer"))
		assert isinstance(answer, to_runner.McpAnswer)
		instructions = json.loads(bytes(answer.answer))["result"]["instructions"]
		assert "terminal_sudo" in instructions and "round_table_propose" in instructions


def test_a_session_opens_the_terminal_of_its_own_conversation(client: TestClient, store: Store) -> None:
	mine, _other = store.create("Le site"), store.create("Le menu")
	mine.runner = "server"
	store.save(mine)
	phone = store.pair("phone", "client")
	with (
		runner(client, store.pair("server", "runner")) as server,
		client.websocket_connect(f"/ws/client?token={phone}") as page,
	):
		send(server, call("terminal_open"))
		answer = decoded(receive_until(server, "mcp_answer"))
		assert isinstance(answer, to_runner.McpAnswer) and not json.loads(bytes(answer.answer))["result"].get("isError")
		send(server, to_hub.Event(conversation=mine.id, event=to_hub.Tool("mcp__maps__terminal_open", {})))
		opened = receive_until(page, "shell_asked")
		assert opened["conversation"] == mine.id and opened["new"]

