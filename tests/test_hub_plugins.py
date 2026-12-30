""" The plugins of the hub: the tab the page lists, their routes, their tools and the conversations they run. """
# Imports
import asyncio
import json
import threading
from collections.abc import Iterator
from pathlib import Path

import msgspec
import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient
from hub_clients import decoded, receive_until, runner, send

from clairechan import modules
from clairechan.codex.settings import folder_denied
from clairechan.hub import plugins
from clairechan.hub.server import create_app
from clairechan.hub.store import Store
from clairechan.hub_protocol import to_hub, to_runner
from clairechan.hub_protocol.mcp_relay import refused


# Classes
class Greet(msgspec.Struct, frozen=True):
	""" Greets someone. """
	who: str


class Example(plugins.HubPlugin):
	name = "example"
	title = "Example"
	static = Path(__file__).parent
	tools = {"greet": Greet, "confirm_greet": Greet}  # noqa: RUF012
	calls: tuple[tuple[str, dict[str, object], str], ...] = ()

	def routes(self, router: APIRouter) -> None:
		router.add_api_route("/state", lambda: {"ok": True})

	async def waiting(self) -> list[plugins.Waiting]:
		return [plugins.Waiting("A review", "#1", "/reviews/1")]

	def beside(self) -> list[str]:
		return [conversation for _name, _arguments, conversation in self.calls]

	async def called(self, name: str, arguments: dict[str, object], conversation: str) -> None:
		self.calls = (*self.calls, (name, arguments, conversation))

	async def call(self, name: str, arguments: msgspec.Struct, machine: str) -> str:
		assert isinstance(arguments, Greet)
		return f"{name} {arguments.who} on {machine}"


class Entry:
	name = "example"
	value = "tests:Example"


# Functions
@pytest.fixture
def client(store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
	loaded = modules.loaded
	def with_example(group: str, name: str | None = None) -> Iterator[tuple[object, object]]:
		return iter([(Entry(), Example)]) if group == plugins.GROUP else loaded(group, name)

	monkeypatch.setattr(modules, "loaded", with_example)
	app = create_app(store, ["127.0.0.0/8"], machines=tmp_path / "machines.toml")
	with TestClient(app, client=("127.0.0.1", 50000)) as test_client:
		yield test_client


def test_a_paired_client_alone_sees_a_plugin_and_reaches_its_routes(client: TestClient, store: Store) -> None:
	paired = {"Authorization": f"Bearer {store.pair('phone', 'client')}"}
	assert client.get("/api/plugins").status_code == 401
	assert client.get("/api/plugins/example/state").status_code == 401
	assert client.get("/api/plugins/example/state", headers=paired).json() == {"ok": True}
	listed = client.get("/api/plugins", headers=paired).json()
	assert [(plugin["name"], plugin["waiting"][0]["path"]) for plugin in listed] == [("example", "/reviews/1")]
	assert client.get("/plugins/example/test_hub_plugins.py").status_code == 200
	assert client.get("/p/example/reviews/1").status_code == 200


def test_a_session_calls_the_tools_of_a_plugin_and_is_asked_before_those_that_wait_for_the_user(
	client: TestClient, store: Store,
) -> None:
	with runner(client, store.pair("server", "runner")) as socket:
		def ask(server: str, request: dict[str, object]) -> dict[str, object]:
			send(socket, to_hub.Mcp(call=server, server=server, request=msgspec.Raw(json.dumps(request).encode())))  # pyright: ignore[reportArgumentType]
			answer = decoded(receive_until(socket, "mcp_answer"))
			assert isinstance(answer, to_runner.McpAnswer)
			return json.loads(bytes(answer.answer))

		called = ask("maps", {
			"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "greet", "arguments": {"who": "Claire"}},
		})
		assert "greet Claire on server" in json.dumps(called)
		asked = ask("ask_first", {"tool_name": "mcp__maps__confirm_greet"})
		assert '"permissionDecision": "ask"' in json.dumps(asked)


def test_a_session_no_hook_asks_the_user_for_is_refused_the_tools_that_wait_for_them(tmp_path: Path) -> None:
	call = msgspec.Raw(b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"confirm_publish","arguments":{}}}')
	assert (answer := refused(call)) and b'"isError":true' in bytes(answer)
	assert refused(msgspec.Raw(b'{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"read","arguments":{}}}')) is None

	(tmp_path / ".claude").mkdir()
	(tmp_path / ".claude" / "settings.json").write_text('{"permissions": {"deny": ["mcp__maps"]}}', encoding="utf-8")
	assert folder_denied(tmp_path) == ["mcp__maps"]



def test_a_conversation_a_plugin_starts_is_marked_as_its_own_and_does_not_wait_for_its_replies(
	client: TestClient, store: Store,
) -> None:
	hub = client.app.state.hub  # pyright: ignore[reportAttributeAccessIssue]
	plugin = hub.plugins["example"]
	made = asyncio.run(plugin.host.converse("Review", "Read it"))
	assert (held := store.conversation(made)) and held.plugin == "example"
	assert hub.glance.why(made, to_hub.Reply(text="Done."), alone=not held.plugin) is None
	listed = asyncio.run(plugin.host.converse("Discord", "Read it", listed=True))
	assert (held := store.conversation(listed)) and not held.plugin


def test_a_plugin_learns_which_conversation_called_its_tool_and_stands_beside_it(client: TestClient, store: Store) -> None:
	conversation = store.create("The server")
	paired = {"Authorization": f"Bearer {store.pair('phone', 'client')}"}
	phone = store.pair("tablet", "client")
	with runner(client, store.pair("server", "runner")) as socket, client.websocket_connect(f"/ws/client?token={phone}") as page:
		conversation.runner = "server"
		store.save(conversation)
		for tool in ("Read", "mcp__maps__greet"):
			send(socket, to_hub.Event(conversation=conversation.id, event=to_hub.Tool(tool=tool, input={"who": "Antoine"})))
		send(socket, to_hub.Event(conversation=conversation.id, event=to_hub.Reply(text="Done.")))
		while receive_until(page, "event")["event"]["kind"] != "reply":
			pass
		assert client.get("/api/plugins", headers=paired).json()[0]["beside"] == [conversation.id]


def test_a_plugin_learns_that_a_sister_session_called_its_tool(client: TestClient, store: Store) -> None:
	paired = {"Authorization": f"Bearer {store.pair('phone', 'client')}"}
	phone = store.pair("tablet", "client")
	with runner(client, store.pair("server", "runner")) as socket, client.websocket_connect(f"/ws/client?token={phone}") as page:
		send(socket, to_hub.Child(conversation="child-ab12", title="Tests", state="running", session="s1", events=[
			{"kind": "prompt", "text": "Write to Antoine"},
			{"kind": "tool", "tool": "mcp__maps__greet", "input": {"who": "Antoine"}},
			{"kind": "reply", "text": "Done."},
		]))
		receive_until(page, "conversation")
		assert client.get("/api/plugins", headers=paired).json()[0]["beside"] == ["child-ab12"]


def test_a_plugin_tells_a_conversation_and_learns_it_is_gone(client: TestClient, store: Store) -> None:
	plugin = client.app.state.hub.plugins["example"]  # pyright: ignore[reportAttributeAccessIssue]
	conversation = store.create("The server")
	assert asyncio.run(plugin.host.tell(conversation.id, "Antoine answered"))
	assert [prompt.text for prompt in store.prompts(conversation.id)] == ["Antoine answered"]
	assert not asyncio.run(plugin.host.tell("gone", "Antoine answered"))


def test_the_token_of_a_call_to_a_plugin_is_read_on_the_loop_as_the_rest_of_the_store(
	client: TestClient, store: Store, monkeypatch: pytest.MonkeyPatch,
) -> None:
	paired = {"Authorization": f"Bearer {store.pair('phone', 'client')}"}
	loop: list[int] = []
	client.app.state.hub.loop.call_soon_threadsafe(lambda: loop.append(threading.get_ident()))  # pyright: ignore[reportAttributeAccessIssue]
	read: list[int] = []
	device = store.device
	monkeypatch.setattr(store, "device", lambda token: read.append(threading.get_ident()) or device(token))  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
	assert client.get("/api/plugins", headers=paired).status_code == 200
	assert client.get("/api/plugins/example/state", headers=paired).status_code == 200
	assert read == loop * 2

