""" What the hub reads of the Discord bot's history on the PC, and what stays hidden from it. """
# Imports
import asyncio
from concurrent.futures import Future

import pytest
from fake_discord import ADA, BOB, GENERAL, GUILD, FakeDiscord
from hub_clients import decoded
from test_discord import allow, server, turn_off, turn_on
from waiting import eventually

from clairechan.app.hub_link import discord as relay
from clairechan.face.actions.discord import browsing
from clairechan.face.actions.discord.service import SERVICE
from clairechan.hub_protocol import to_hub
from clairechan.hub_protocol.discord import Answer, Browse, Browsed, Content, ListRooms, OpenFile, Page, ReadRoom, Refused, Rooms
from clairechan.link import PEER, Reply, to_face

# Constants
FIXTURES: tuple[object, ...] = (server,)
""" The fixture of another module that the tests here ask for by its name. """


# Functions
def texts(asked: ReadRoom, *, private: bool = False) -> list[str]:
	page = browsing.answer(asked, private=private)
	assert isinstance(page, Page)
	return [said.text for said in page.messages]


def test_the_hub_lists_the_channels_and_reads_and_searches_them_page_by_page(
	server: FakeDiscord, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(browsing, "COUNT", 2)
	said = [server.say(ADA, text) for text in ("The first plan", "Lunch?", "Éclair for all", "The last plan")]
	turn_on()
	eventually(lambda: texts(ReadRoom(GENERAL)) == ["Éclair for all", "The last plan"], "the history")
	listed = browsing.answer(ListRooms(), private=False)
	assert isinstance(listed, Rooms) and listed.online
	assert {(room.id, room.server_id, room.newest) for room in listed.rooms} >= {(str(GENERAL), str(GUILD), str(said[-1]))}

	assert texts(ReadRoom(GENERAL, before=said[2])) == ["The first plan", "Lunch?"]
	assert texts(ReadRoom(words="PLAN")) == ["The first plan", "The last plan"]
	assert texts(ReadRoom(GENERAL, words="eclair")) == ["Éclair for all"]
	assert texts(ReadRoom(words="plan", before=said[-1])) == ["The first plan"]
	assert browsing.answer(ReadRoom(room=1), private=True) == Refused("This channel is gone.")

	turn_off()
	assert browsing.answer(ListRooms(), private=True) == Refused("The Discord bot is off on the PC.")


def test_private_messages_show_only_once_turned_on_and_only_with_an_allowed_recipient(server: FakeDiscord) -> None:
	turn_on()
	allow(ADA, "ada")
	room, file = 100 + ADA, server.attach("plan.png", "image/png", b"picture")
	server.dm(BOB)
	server.say(BOB, "secret of Bob", 100 + BOB)
	message = server.say(ADA, "secret of Ada", room, attachments=[file])
	eventually(lambda: texts(ReadRoom(room), private=True) == ["secret of Ada"], "the private message")

	def private_rooms(*, private: bool) -> list[str]:
		listed = browsing.answer(ListRooms(), private=private)
		assert isinstance(listed, Rooms) and listed.private is private
		return [each.id for each in listed.rooms if not each.server]

	opened = OpenFile(message, int(str(file["id"])))
	assert private_rooms(private=True) == [str(room)]
	assert texts(ReadRoom(words="secret"), private=True) == ["secret of Ada"]
	assert browsing.answer(opened, private=True) == Content("image/png", b"picture")

	assert private_rooms(private=False) == []
	assert texts(ReadRoom(words="secret")) == []
	assert browsing.answer(ReadRoom(room), private=False) == Refused("This channel is gone.")
	assert browsing.answer(ReadRoom(room, words="secret"), private=False) == Refused("This channel is gone.")
	assert browsing.answer(opened, private=False) == Refused("This file is gone.")


def test_a_file_too_large_for_the_connection_of_the_hub_is_not_fetched(server: FakeDiscord, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(browsing, "FILE_BYTES", 6)
	file = server.attach("plan.png", "image/png", b"picture")
	message = server.say(ADA, "Look", attachments=[file])
	turn_on()
	eventually(lambda: SERVICE.history().message(message), "the message")
	refused = browsing.answer(OpenFile(message, int(str(file["id"]))), private=False)
	assert refused == Refused("This file is too large to go through the hub.")


@pytest.mark.parametrize(("reply", "answer"), [
	('{"type":"content","media":"image/png","data":"cGljdHVyZQ=="}', Content("image/png", b"picture")),
	('{"type":"refused","reason":"This file is gone."}', Refused("This file is gone.")),
	(ConnectionError(), Refused("The PC did not answer.")),
])
def test_the_core_gives_the_hub_what_her_face_answers(
	monkeypatch: pytest.MonkeyPatch, reply: str | ConnectionError, answer: Answer,
) -> None:
	asked = decoded({"kind": "browse", "request": "r1", "what": {"type": "open_file", "message": 5, "file": 6}})
	assert asked == Browse("r1", OpenFile(5, 6))

	def ask(message: to_face.Browse) -> Future[Reply]:
		assert message.what == OpenFile(5, 6)
		future = Future[Reply]()
		if isinstance(reply, str):
			future.set_result(Reply(to=1, text=reply))
		else:
			future.set_exception(reply)
		return future

	monkeypatch.setattr(PEER, "ask", ask)
	sent: list[to_hub.Frame] = []
	assert isinstance(asked, Browse)
	asyncio.run(relay.browse(asked, sent.append))
	assert sent == [Browsed("r1", answer)]

