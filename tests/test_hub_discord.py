""" The Discord servers a paired device reads through the hub, which asks the PC for them. """
# Imports
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor

import msgspec
import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from hub_clients import receive_until, runner, send

from clairechan.hub import discord as service
from clairechan.hub.store import Store
from clairechan.hub_protocol.discord import (
	Answer,
	BotActs,
	Browse,
	Browsed,
	Content,
	File,
	Group,
	ListMembers,
	ListRooms,
	Member,
	Members,
	OpenAvatar,
	OpenFile,
	Page,
	Quoted,
	ReadRoom,
	Refused,
	Said,
)

# Constants
SAID: Said = Said(
	id="1234567890123456789", room="12", author="7", name="Ada", bot=False, text="<b>Hello</b>", at=1_790_000_000.5, edited=False,
	reply_to="5", files=[File("9", "a.svg", 12, "image/svg+xml")], quoted=Quoted("Bob", "Hi"),
)


# Functions
@pytest.fixture
def pool() -> Iterator[ThreadPoolExecutor]:
	with ThreadPoolExecutor() as pool:
		yield pool


def test_a_paired_device_alone_reads_what_the_pc_answers(store: Store, client: TestClient, pool: ThreadPoolExecutor) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	headers = {"Authorization": f"Bearer {phone}"}
	for path in ("rooms", "messages", "file?message=1&file=2", "members?room=1", "avatar?user=1"):
		address = f"/api/discord/{path}"
		assert client.get(address).status_code == 401
		assert client.get(address, headers={"Authorization": f"Bearer {pc}"}).status_code == 401
		assert client.get(address, headers=headers).json() == {"error": "The PC is not connected."}
		assert client.post(address, headers=headers).status_code == 405, "the hub writes nothing on Discord"

	with runner(client, pc) as on_pc:
		def read(path: str, answer: Answer) -> tuple[object, Response]:
			""" What the PC is asked as a phone reads `path`, and what the phone gets of its answer. """
			reading = pool.submit(client.get, f"/api/discord/{path}", headers=headers)
			asked = msgspec.convert(receive_until(on_pc, "browse"), Browse)
			send(on_pc, Browsed(asked.request, answer))
			return asked.what, reading.result(timeout=20)

		asked, page = read("messages?room=12&before=34&words=hello", Page([SAID], more=True))
		assert asked == ReadRoom(12, 34, "hello")
		assert page.json() == {"type": "page", "messages": [msgspec.to_builtins(SAID)], "more": True}
		assert page.headers["cache-control"] == "no-store"
		listed = Members([Group("online", "", 1, [Member("7", "Ada", bot=False, status="idle")])])
		asked, members = read("members?room=12", listed)
		assert (asked, members.json()) == (ListMembers(12), msgspec.to_builtins(listed))
		assert members.headers["cache-control"] == "no-store"
		asked, avatar = read("avatar?user=7", Content("image/png", b"face"))
		assert (asked, avatar.content, avatar.headers["cache-control"]) == (OpenAvatar(7), b"face", "no-store")
		asked, refused = read("rooms", Refused("The Discord bot is off on the PC."))
		assert (asked, refused.status_code, refused.json()) == (ListRooms(), 409, {"error": "The Discord bot is off on the PC."})

		# Only a picture that holds no script keeps its type, and none opens as a page of the hub
		for kind, served in {
			"image/png": "image/png", "image/svg+xml": "application/octet-stream", "text/html": "application/octet-stream",
		}.items():
			asked, file = read("file?message=5&file=6", Content(kind, b"<script>"))
			assert (asked, file.content, file.headers["content-type"]) == (OpenFile(5, 6), b"<script>", served)
			assert (file.headers["content-disposition"], file.headers["x-content-type-options"]) == ("attachment", "nosniff")
			assert file.headers["content-security-policy"] == "default-src 'none'; sandbox"
			assert file.headers["cache-control"] == "no-store"


def test_a_pc_that_does_not_answer_is_told(
	store: Store, client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(service, "ANSWER_S", 0.05)
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with runner(client, pc):
		silent = client.get("/api/discord/rooms", headers={"Authorization": f"Bearer {phone}"})
	assert (silent.status_code, silent.json()) == (504, {"error": "The PC did not answer."})


def test_the_clients_see_what_the_bot_does_until_the_pc_leaves(store: Store, client: TestClient) -> None:
	phone, pc, server = store.pair("phone", "client"), store.pair("pc", "runner"), store.pair("server", "runner")
	address = f"/ws/client?token={phone}"
	with client.websocket_connect(address) as page:
		assert receive_until(page, "hello")["bot"]["rooms"] == {}
		with runner(client, pc) as on_pc, runner(client, server) as on_server:
			send(on_server, BotActs({"12": "writes"}))
			send(on_pc, BotActs({"13": "waits"}))
			assert receive_until(page, "bot_acts")["rooms"] == {"13": "waits"}, "the bot is on the PC alone"
			with client.websocket_connect(address) as late:
				assert receive_until(late, "hello")["bot"]["rooms"] == {"13": "waits"}
		assert receive_until(page, "bot_acts")["rooms"] == {}

