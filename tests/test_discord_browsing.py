""" What the hub reads of the Discord bot's history on the PC, and what stays hidden from it. """
# Imports
import asyncio
from concurrent.futures import Future

import discord
import msgspec
import pytest
from fake_discord import ADA, BOB, BOT, GENERAL, GUILD, STAFF, FakeDiscord
from hub_clients import decoded
from test_discord import allow, server, turn_off, turn_on
from waiting import eventually

from clairechan.app.hub_link import discord as relay
from clairechan.discord_bot import audience, pages
from clairechan.face.actions.discord import browsing
from clairechan.face.actions.discord.forum import settings
from clairechan.face.actions.discord.service import SERVICE
from clairechan.hub_protocol import to_hub
from clairechan.hub_protocol.discord import (
	Answer,
	Ask,
	Browse,
	Browsed,
	Content,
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
	Rooms,
)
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
	monkeypatch.setattr(pages, "COUNT", 2)
	said = [server.say(ADA, text) for text in ("The first plan", "Lunch?", "Éclair for all", "The last plan")]
	turn_on()
	eventually(lambda: texts(ReadRoom(GENERAL)) == ["Éclair for all", "The last plan"], "the history")
	listed = browsing.answer(ListRooms(), private=False)
	assert isinstance(listed, Rooms) and listed.online and listed.forums == []
	settings.save(settings.Guild(GUILD, "Lab", (settings.Forum(77, "ideas", 0),), settings.Mode.OFF))
	chosen = browsing.answer(ListRooms(), private=False)
	assert isinstance(chosen, Rooms) and chosen.forums == ["77"]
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


def test_a_reply_quotes_the_message_it_answers_in_its_own_channel_alone(server: FakeDiscord) -> None:
	turn_on()
	allow(ADA, "ada")
	private = 100 + ADA
	secret, asked = server.say(ADA, "secret of Ada", private), server.say(ADA, "Why?" * 100)
	for message in (secret, asked):
		server.say(BOB, "Look", message_reference={"message_id": str(message), "channel_id": str(GENERAL)})
	eventually(lambda: len(texts(ReadRoom(GENERAL))) == 3, "the replies")
	page = browsing.answer(ReadRoom(GENERAL), private=False)
	assert isinstance(page, Page)
	assert [said.quoted for said in page.messages] == [None, None, Quoted("Ada", "Why?" * 50)]


def test_the_members_are_those_who_can_view_the_channel_by_role_then_by_status(
	server: FakeDiscord, monkeypatch: pytest.MonkeyPatch,
) -> None:
	def groups(room: int) -> list[tuple[str, str, int, list[str]]]:
		told = browsing.answer(ListMembers(room), private=False)
		assert isinstance(told, Members)
		return [(group.kind, group.name, group.count, [person.name for person in group.members]) for group in told.groups]

	post = server.start_thread("An idea", archived=True)
	hidden = server.start_thread("Between us", archived=False, parent=GENERAL, joined=[BOT, BOB])
	turn_on()
	claire, ada, bob = ("role", "Claire", 1, ["Claire"]), ("online", "", 1, ["Ada"]), ("offline", "", 1, ["Bob"])
	eventually(lambda: SERVICE.history().channel(post), "the archived post")
	assert groups(GENERAL) == groups(post) == [claire, ada, bob]

	# The overwrite of the channel keeps out all but the owner, and a private thread those it did not take in
	assert groups(STAFF) == [ada]
	assert groups(hidden) == [claire, ada, bob], "the owner manages every thread"
	server.joined[hidden] = [BOT]
	assert groups(hidden) == [claire, ada]

	monkeypatch.setattr(audience, "SHOWN", 1)
	assert groups(GENERAL) == [claire, ("online", "", 1, []), ("offline", "", 1, [])]
	assert browsing.answer(ListMembers(12345), private=True) == Refused("This channel is gone.")


def test_the_two_of_a_private_conversation_show_only_when_the_pc_shows_it(server: FakeDiscord) -> None:
	turn_on()
	allow(ADA, "ada")
	asked = ListMembers(100 + ADA)
	ada, claire = Member(str(ADA), "Ada", bot=False, status="idle"), Member(str(BOT), "Claire", bot=True, status="online")
	told = browsing.answer(asked, private=True)
	assert isinstance(told, Members)
	assert told.groups == [Group("members", "", 2, [ada, claire])]
	assert browsing.answer(asked, private=False) == Refused("This channel is gone.")


def test_an_avatar_is_the_one_they_chose_or_the_one_discord_gives(server: FakeDiscord, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(discord.Asset, "BASE", server.url)
	server.avatars[ADA] = b"face"
	turn_on()
	eventually(lambda: isinstance(browsing.answer(OpenAvatar(ADA), private=False), Content), "the members")
	assert browsing.answer(OpenAvatar(ADA), private=False) == Content("image/png", b"face")
	assert browsing.answer(OpenAvatar(BOB), private=False) == Content("image/png", b"given by Discord")
	assert isinstance(browsing.answer(OpenAvatar(12345), private=False), Refused)


@pytest.mark.parametrize("what", [ListRooms(), ReadRoom(3), OpenFile(5, 6), ListMembers(3), OpenAvatar(7)])
def test_all_the_hub_asks_reaches_her_face(what: Ask) -> None:
	asked = decoded({"kind": "browse", "request": "r1", "what": msgspec.to_builtins(what)})
	assert isinstance(asked, Browse)
	message = to_face.Browse(what=asked.what)
	assert to_face.DECODER.decode(msgspec.json.encode(message)) == message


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

