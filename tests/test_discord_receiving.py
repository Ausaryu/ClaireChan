""" What the bot hears of a voice channel, `discord.py` connected to a fake voice server that encrypts as Discord does. """
# Imports
import asyncio
import logging
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Literal

import discord
import pytest
import test_discord
from discord.backoff import ExponentialBackoff
from discord.http import HTTPClient
from discord.opus import Decoder
from fake_discord import ADA, BOB, FakeDiscord
from fake_voice import FakeVoice, frames
from test_discord import tool, turn_on
from test_discord_voice import IN_LOUNGE, LOUNGE, START, move, open_lounge
from waiting import WAIT_S, eventually

from clairechan.face.actions.discord import receiving, sending
from clairechan.face.actions.discord.receiving import SILENCE, UNREADABLE, Listener
from clairechan.face.actions.discord.service import SERVICE

# Constants
ADAS, BOBS = 11, 22
""" Their streams. """
server = test_discord.server
""" The fixture of the fake Discord. """


# Classes
class Ears:
	""" The bot in the channel, and what it heard. """
	def __init__(self, voice: FakeVoice) -> None:
		self.voice = voice
		self.pieces: list[tuple[int, bytes]] = []
		self.fails_on = 0
		""" The piece that whoever listens fails on, counted from now, 0 for none. """
		self.client: Listener = SERVICE.ask(self.join)
		if voice.dave:
			self.wait_for_keys()

	async def join(self, bot: discord.Client) -> Listener:
		channel = bot.get_channel(LOUNGE)
		assert isinstance(channel, discord.VoiceChannel)
		return await receiving.join(channel, self.hear)

	def hear(self, user: int, pcm: bytes, _at: float) -> None:
		if self.fails_on:
			self.fails_on -= 1
			if not self.fails_on:
				raise OSError("the disk is full")
		self.pieces.append((user, pcm))

	def wait_for_keys(self) -> None:
		eventually(lambda: self.client.voice_privacy_code, "the bot to enter the encrypted group")

	def leave(self) -> None:
		assert SERVICE.loop
		asyncio.run_coroutine_threadsafe(self.client.disconnect(force=True), SERVICE.loop).result(WAIT_S)

	def follows(self, ssrc: int, user: int) -> None:
		""" Has someone speak in a stream, once the bot knows it is theirs. """
		self.voice.speaks(user, ssrc)
		eventually(lambda: ssrc in self.client.speakers and self.client.speakers[ssrc].user == user, "the bot to know the stream")

	def hears(self, user: int, sound: list[bytes], decoded: list[bytes] | None = None) -> None:
		""" Waits until it heard these frames of someone, in order and nothing else of them, then forgets them.

		Args:
			decoded: Those it decoded, when it did not hear them all.
		"""
		decoder = Decoder()
		opened = {frame: decoder.decode(frame, fec=False) for frame in dict.fromkeys(decoded or [])}
		expected = [opened[frame] if decoded else decoder.decode(frame, fec=False) for frame in sound]
		eventually(lambda: len(self.of(user)) >= len(expected), f"{len(expected)} pieces of sound")
		assert self.of(user) == expected
		self.pieces = [piece for piece in self.pieces if piece[0] != user]

	def of(self, user: int) -> list[bytes]:
		return [pcm for speaker, pcm in self.pieces if speaker == user]


# Functions
@pytest.fixture(params=[False, True], ids=["transport", "dave"])
def voice(
	request: pytest.FixtureRequest, server: FakeDiscord, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> Iterator[FakeVoice]:
	""" The voice server of the lounge, where Ada is, once without end-to-end encryption and once with it. """
	connect = HTTPClient.ws_connect

	def without_tls(http: HTTPClient, url: str, *, compress: int = 0) -> object:
		return connect(http, url.replace("wss://", "ws://"), compress=compress)

	monkeypatch.setattr(HTTPClient, "ws_connect", without_tls)
	monkeypatch.setattr(ExponentialBackoff, "delay", no_delay)
	# The debug allocator of the development mode stops CTranslate2's Python at its exit, as in `test_changes.py`
	monkeypatch.setenv("PYTHONDEVMODE", "")
	open_lounge(server, monkeypatch, tmp_path)
	fake = FakeVoice(server, LOUNGE, dave=request.param)
	turn_on(transcription=True)
	move(server, ADA, LOUNGE)
	yield fake
	test_discord.turn_off()
	fake.close()


def no_delay(_backoff: ExponentialBackoff[Literal[False]]) -> float:
	return 0


@pytest.fixture
def ears(voice: FakeVoice) -> Iterator[Ears]:
	there = Ears(voice)
	yield there
	if there.client.is_listening():
		there.leave()


def test_packets_out_of_order_are_heard_in_order_and_a_lost_one_holds_back_no_other(voice: FakeVoice, ears: Ears) -> None:
	ears.follows(ADAS, ADA)
	sound = frames(8)
	# Their numbers start again from 0 on the way
	first, second, third, fourth, fifth, lost, sixth, seventh = voice.packets(ADAS, 65533, sound)
	assert lost
	voice.send([first, third, fourth, second, second, fifth, seventh, sixth])
	ears.hears(ADA, sound[:5] + sound[6:])


def test_a_stream_that_starts_again_from_a_lower_number_is_heard(voice: FakeVoice, ears: Ears) -> None:
	ears.follows(ADAS, ADA)
	sound = frames(6)
	voice.send(voice.packets(ADAS, 5000, sound[:3]) + voice.packets(ADAS, 10, sound[3:]))
	ears.hears(ADA, sound)


@pytest.mark.parametrize("voice", [False], indirect=True, ids=["transport"])
def test_several_people_are_heard_apart_and_each_stream_follows_its_owner(voice: FakeVoice, ears: Ears) -> None:
	ears.follows(ADAS, ADA)
	ears.follows(BOBS, BOB)
	hers, his = frames(5, pitch=7), frames(5, pitch=11)
	voice.send([packet for pair in zip(voice.packets(ADAS, 1, hers), voice.packets(BOBS, 900, his), strict=True) for packet in pair])
	ears.hears(ADA, hers)
	ears.hears(BOB, his)

	# Ada leaves, then comes back in another stream while Bob takes hers
	voice.tell(13, user_id=str(ADA))
	eventually(lambda: ADAS not in ears.client.speakers, "the bot to see her leave")
	voice.send(voice.packets(ADAS, 6, hers))
	ears.follows(33, ADA)
	ears.follows(ADAS, BOB)
	voice.send(voice.packets(BOBS, 905, his) + voice.packets(ADAS, 1, his) + voice.packets(33, 1, hers))
	ears.hears(BOB, his)
	ears.hears(ADA, hers)


def test_what_cannot_be_read_is_dropped_and_the_rest_is_heard(
	voice: FakeVoice, ears: Ears, caplog: pytest.LogCaptureFixture,
) -> None:
	ears.follows(ADAS, ADA)
	sound = frames(4)
	start, tampered, *rest = voice.packets(ADAS, 1, sound)
	garbage = [voice.packet(ADAS, 5 + number, b"\xff" * 9) for number in range(UNREADABLE)]
	end, = voice.packets(ADAS, 5 + UNREADABLE, sound[:1])
	voice.send([
		start, tampered[:-5] + bytes([tampered[-5] ^ 1]) + tampered[-4:], start[:20], start[:14], b"\x80", b"",
		bytes([0x81, 0xC9]) + start[2:], *rest, *garbage, end,
	])
	ears.hears(ADA, [sound[0], *sound[2:], sound[0]])
	told = [record.message for record in caplog.records if "cannot be read" in record.message]
	assert len(told) == 1


def test_a_piece_the_recording_fails_on_is_the_only_one_lost(voice: FakeVoice, ears: Ears) -> None:
	ears.follows(ADAS, ADA)
	sound = frames(6)
	first, lost, *rest, last = voice.packets(ADAS, 1, sound)
	assert lost
	ears.fails_on = 2
	voice.send([first, *rest])
	eventually(lambda: not ears.fails_on, "the recording to fail")
	voice.send([last])
	ears.hears(ADA, [sound[0], *sound[3:]], decoded=[sound[0], *sound[2:]])


def test_silence_is_not_handed_over(voice: FakeVoice, ears: Ears) -> None:
	ears.follows(ADAS, ADA)
	sound = frames(1)
	# From her client, then from Discord, which does not encrypt it end to end
	voice.send([
		*voice.packets(ADAS, 1, [*sound, SILENCE, SILENCE]), voice.packet(ADAS, 4, SILENCE), *voice.packets(ADAS, 5, sound),
	])
	eventually(lambda: len(ears.pieces) >= 2, "what surrounds the silence")
	assert len(ears.pieces) == 2


def cut(voice: FakeVoice) -> None:
	voice.do(lambda socket: socket.close(code=4006))


def moved(voice: FakeVoice) -> None:
	""" Has Discord give the channel to another voice server. """
	voice.discord.do(lambda: voice.discord.move_bot(str(LOUNGE)))


@pytest.mark.parametrize("lost", [cut, moved])
def test_the_channel_is_heard_again_after_the_voice_connection_is_lost(
	voice: FakeVoice, ears: Ears, lost: Callable[[FakeVoice], None], caplog: pytest.LogCaptureFixture,
) -> None:
	ears.follows(ADAS, ADA)
	sound = frames(3)
	voice.send(voice.packets(ADAS, 1, sound))
	ears.hears(ADA, sound)

	key = voice.key
	lost(voice)
	eventually(lambda: voice.key != key and ears.client.is_connected(), "the bot to connect again")
	if voice.dave:
		ears.wait_for_keys()
	assert ears.client.is_listening()
	ears.follows(44, ADA)
	voice.send(voice.packets(44, 1, sound))
	ears.hears(ADA, sound)
	ears.leave()
	assert not ears.client.is_listening()
	assert not [record for record in caplog.records if record.name == "clairechan" and record.levelno >= logging.ERROR]


def kicked(voice: FakeVoice) -> None:
	voice.discord.do(lambda: voice.discord.move_bot(None))


def confused(voice: FakeVoice) -> None:
	""" Sends what `discord.py` fails on. """
	voice.tell(5, ssrc="?")


@pytest.mark.parametrize("voice", [False], indirect=True, ids=["transport"])
@pytest.mark.parametrize("stopped", [kicked, confused])
def test_a_recording_that_hears_no_more_ends_and_says_so(
	server: FakeDiscord, voice: FakeVoice, stopped: Callable[[FakeVoice], None], caplog: pytest.LogCaptureFixture,
) -> None:
	assert sending.permission(f"mcp__clairechan__{START}", {"channel": IN_LOUNGE}, "a turn")
	assert tool(START, channel=IN_LOUNGE) == "The bot now records #lounge of Lab."
	stopped(voice)
	eventually(lambda: any("the bot lost the channel" in sent.body["content"] for sent in server.sent), "the channel to be told")
	assert "The sound of a Discord voice channel stopped" in caplog.messages
	eventually(lambda: "nothing intelligible" in server.sent[-1].body["content"], "the recording to be closed")

