""" The transcription of a Discord voice channel, against a fake Discord, a fake voice connection and a fake Whisper. """
# Imports
import sys
import time
from pathlib import Path

import discord
import numpy as np
import pytest
import test_discord
from fake_discord import ADA, BOB, BOT, GUILD, FakeDiscord, Sent
from test_discord import ask, ask_for_user, tool, turn_off, turn_on
from waiting import eventually

from clairechan.face import actions
from clairechan.face.actions.discord import delivering, receiving, recording, service
from clairechan.face.actions.discord.receiving import Heard
from clairechan.face.actions.discord.service import SERVICE
from clairechan.link import PEER, to_core
from clairechan.voice import transcriber, voice_channel
from clairechan.voice.voice_channel import Recorder, Session

# Constants
LOUNGE: int = 50
IN_LOUNGE: str = f"#lounge | Lab ({GUILD}/{LOUNGE})"
VOICE_KIND: int = 2
SPEAK: int = 1 << 15 | 1 << 20
""" The permissions to attach files and to connect. """
FAKE_TRANSCRIBER: Path = Path(__file__).with_name("fake_transcriber.py")
START: str = "discord_transcription_start"
STOP: str = "discord_transcription_stop"
server = test_discord.server
""" The fixture of the fake Discord. """


# Classes
class Voice:
	""" The voice connection of the bot, as `receiving.join` gives it. """
	def __init__(self) -> None:
		self.connected = False
		self.announced = 0
		""" The messages the channel had when the bot joined. """
		self.refused = False
		self.heard: Heard | None = None

	def is_connected(self) -> bool:
		return self.connected

	def is_listening(self) -> bool:
		return self.connected

	async def disconnect(self, *, force: bool) -> None:
		assert force
		self.connected = False

	def say(self, user: int, seconds: float) -> None:
		""" Someone has just spoken for that long. """
		assert SERVICE.loop and self.heard
		SERVICE.loop.call_soon_threadsafe(self.heard, user, sound(seconds), time.monotonic())


# Functions
@pytest.fixture
def voice(server: FakeDiscord, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Voice:
	""" The connection the bot gets to the voice channel of the fake server. """
	open_lounge(server, monkeypatch, tmp_path)
	fake = Voice()

	async def join(_channel: discord.VoiceChannel, heard: Heard) -> Voice:
		fake.announced = len(server.sent)
		if fake.refused:
			raise TimeoutError
		fake.heard, fake.connected = heard, True
		return fake

	monkeypatch.setattr(receiving, "join", join)
	return fake


def open_lounge(server: FakeDiscord, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
	""" Gives the fake server a voice channel, whose recordings go to the fake Whisper. """
	server.rooms[LOUNGE] = server.room(LOUNGE, "lounge", VOICE_KIND) | {
		"bitrate": 64000, "user_limit": 0, "permission_overwrites": [{"id": str(GUILD), "type": 0, "allow": str(SPEAK), "deny": "0"}],
	}
	server.said[LOUNGE] = []
	monkeypatch.setattr(recording, "TICK_S", 0.02)
	monkeypatch.setattr(transcriber, "POLL_S", 0.02)
	monkeypatch.setattr(delivering, "TRANSCRIBER", (sys.executable, str(FAKE_TRANSCRIBER)))
	# The debug allocator of the development mode stops CTranslate2's Python at its exit, as in `test_changes.py`
	monkeypatch.setenv("PYTHONDEVMODE", "")
	monkeypatch.setattr(delivering, "TRANSCRIPTIONS", tmp_path / "Transcriptions")
	monkeypatch.setattr(voice_channel, "FOLDER", tmp_path / "voice")
	monkeypatch.setattr(service, "MEETING_STATE", tmp_path / "meeting.json")


def sound(seconds: float, level: int = 8192) -> bytes:
	""" A piece as Discord gives it, 48 kHz stereo. """
	return np.full(round(48000 * seconds) * 2, level, dtype=np.int16).tobytes()


def move(server: FakeDiscord, user: int, channel: int | None) -> None:
	""" Has someone join a voice channel, or leave. """
	server.do(lambda: server.tell("VOICE_STATE_UPDATE", {
		"guild_id": str(GUILD), "channel_id": channel and str(channel), "user_id": str(user), "session_id": f"voice {user}",
		"deaf": False, "mute": False, "self_deaf": False, "self_mute": False, "self_video": False, "suppress": False,
		"request_to_speak_timestamp": None,
	}))
	eventually(lambda: SERVICE.ask(lambda bot: found(bot, user)) == channel, "the bot to see them move")


async def found(bot: discord.Client, user: int) -> int | None:
	member = bot.guilds[0].get_member(user)
	return member.voice.channel.id if member and member.voice and member.voice.channel else None


def start(server: FakeDiscord, voice: Voice, *people: int) -> None:
	""" Has the bot record the lounge with these people in it. """
	turn_on(transcription=True)
	for user in people:
		move(server, user, LOUNGE)
	assert ask(START, channel=IN_LOUNGE)
	assert tool(START, channel=IN_LOUNGE) == "The bot now records #lounge of Lab."
	eventually(lambda: SERVICE.recording, "her face to know")
	assert voice.connected


def stop() -> None:
	assert ask(STOP)
	assert tool(STOP).startswith("The bot left #lounge of Lab")


def posted(server: FakeDiscord) -> Sent:
	""" The message that brings the text of the recording. """
	return eventually(lambda: [sent for sent in server.sent if "📝" in sent.body["content"]], "the text to be posted")[0]


def sessions() -> list[Path]:
	return list(voice_channel.FOLDER.glob("*"))


def test_each_person_is_transcribed_under_their_name_once_the_channel_is_told_and_no_sound_is_kept(
	server: FakeDiscord, voice: Voice,
) -> None:
	turn_on(transcription=True)
	move(server, ADA, LOUNGE)
	assert f"call again with the channel `{IN_LOUNGE}`" in tool(START)
	assert "The user was not asked" in tool(START, channel=IN_LOUNGE)
	assert server.sent == []

	start(server, voice)
	assert voice.announced == 1
	assert "This voice channel is being transcribed" in server.sent[0].body["content"]
	move(server, BOB, LOUNGE)
	eventually(lambda: len(server.sent) == 2, "who joins to be told")
	assert (server.sent[1].channel, server.sent[1].body["allowed_mentions"]["users"]) == (LOUNGE, [BOB])
	assert f"<@{BOB}>" in server.sent[1].body["content"]

	voice.say(ADA, 0.5)
	voice.say(BOB, 0.8)
	voice.say(BOT, 0.8)
	stop()
	assert not voice.connected
	eventually(lambda: not SERVICE.recording, "her face to know")
	text = posted(server)
	assert text.channel == LOUNGE and "Ada, Bob" in text.body["content"]
	(name, content), = text.files.items()
	assert name.startswith("transcription_") and name.endswith(".md")
	said = {line.partition("] ")[2] for line in content.decode().splitlines() if line.startswith("[")}
	assert said == {"**Bob** : 0.8 s at 0.25", "**Ada** : 0.5 s at 0.25"}
	eventually(lambda: not sessions(), "the sound to be deleted")
	assert sum("End of the transcription" in sent.body["content"] for sent in server.sent) == 1


def test_the_user_who_asks_for_it_is_not_asked_again_and_the_channel_is_still_told(server: FakeDiscord, voice: Voice) -> None:
	turn_on(transcription=True)
	move(server, ADA, LOUNGE)
	assert actions.route("Lance la transcription Discord.") is None
	assert ask_for_user(START) is None
	assert IN_LOUNGE in tool(START)
	assert ask_for_user(START, channel=IN_LOUNGE) is None
	assert tool(START, channel=IN_LOUNGE) == "The bot now records #lounge of Lab."
	assert "This voice channel is being transcribed" in server.sent[0].body["content"]
	eventually(lambda: SERVICE.recording, "her face to know")

	assert actions.route("Arrête la transcription.") is None
	assert ask_for_user(STOP) is None
	assert tool(STOP).startswith("The bot left #lounge of Lab")
	# That yes covered one call: the next turn asks again
	assert ask(START, channel=IN_LOUNGE)
	posted(server)


def test_a_user_in_no_voice_channel_is_asked_which_one(server: FakeDiscord, voice: Voice) -> None:
	turn_on(transcription=True)
	assert "nobody is in a voice channel" in tool(START)
	move(server, BOB, LOUNGE)
	assert tool(START).endswith(f"\n1: `{IN_LOUNGE}`")
	assert "is not a voice channel" in tool(START, channel=test_discord.IN_GENERAL)
	assert not voice.connected


@pytest.mark.parametrize(("people", "denied", "reason"), [
	((BOB,), 1 << 20, "The bot needs the permissions"),
	((), 0, "Nobody is in #lounge of Lab"),
	((BOB, BOT), 0, "already in a voice channel of this server"),
])
def test_a_channel_the_bot_cannot_record_is_refused_without_a_word_there(
	server: FakeDiscord, voice: Voice, people: tuple[int, ...], denied: int, reason: str,
) -> None:
	server.rooms[LOUNGE]["permission_overwrites"][0] |= {"allow": str(SPEAK & ~denied), "deny": str(denied)}
	turn_on(transcription=True)
	for user in people:
		move(server, user, LOUNGE)
	assert ask(START, channel=IN_LOUNGE)
	assert reason in tool(START, channel=IN_LOUNGE)
	assert server.sent == [] and not voice.connected


def test_a_channel_the_bot_fails_to_join_is_told_so_and_can_be_tried_again(server: FakeDiscord, voice: Voice) -> None:
	turn_on(transcription=True)
	move(server, ADA, LOUNGE)
	voice.refused = True
	assert ask(START, channel=IN_LOUNGE)
	assert tool(START, channel=IN_LOUNGE) == "The bot could not join the channel."
	assert "cancelled" in server.sent[-1].body["content"] and sessions() == []
	voice.refused = False
	start(server, voice)
	stop()
	assert "nothing intelligible" in posted(server).body["content"]


def test_the_recording_ends_once_everyone_left(server: FakeDiscord, voice: Voice) -> None:
	start(server, voice, ADA)
	voice.say(ADA, 0.5)
	move(server, ADA, None)
	assert "0.5 s" in next(iter(posted(server).files.values())).decode()
	assert not voice.connected
	assert any("nobody is left" in sent.body["content"] for sent in server.sent)


def test_a_failed_transcription_keeps_the_sound_which_the_next_bot_transcribes(
	server: FakeDiscord, voice: Voice, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(delivering, "TRANSCRIBER", (sys.executable, str(FAKE_TRANSCRIBER), "fail"))
	start(server, voice, ADA)
	voice.say(ADA, 0.5)
	stop()
	eventually(lambda: "transcription failed" in server.sent[-1].body["content"], "the failure to be told")
	assert len(list(sessions()[0].glob("*.wav"))) == 1

	turn_off()
	monkeypatch.setattr(delivering, "TRANSCRIBER", (sys.executable, str(FAKE_TRANSCRIBER)))
	turn_on(transcription=True)
	assert "0.5 s" in next(iter(posted(server).files.values())).decode()
	eventually(lambda: not sessions(), "the sound to be deleted")


def test_the_user_has_a_copy_of_the_text_even_when_discord_refuses_it(
	server: FakeDiscord, voice: Voice, monkeypatch: pytest.MonkeyPatch,
) -> None:
	refused: list[str] = []

	async def refuse(_channel: discord.VoiceChannel, message: str, _files: list[discord.File]) -> bool:
		refused.append(message)
		return False

	with monkeypatch.context() as patch:
		patch.setattr(delivering, "say", refuse)
		start(server, voice, ADA)
		voice.say(ADA, 0.5)
		stop()
		eventually(lambda: refused, "Discord to refuse the text")
		copy, = delivering.TRANSCRIPTIONS.iterdir()
		assert copy.name.startswith("Discord_") and copy.name.endswith("_lounge.md")
		assert "**Ada** : 0.5 s" in copy.read_text(encoding="utf-8")
		turn_off()

	turn_on(transcription=True)
	content, = posted(server).files.values()
	assert list(delivering.TRANSCRIPTIONS.iterdir()) == [copy]
	assert content.decode() == copy.read_text(encoding="utf-8")


def test_turning_the_transcription_off_ends_the_one_that_runs_and_takes_its_tools_away(server: FakeDiscord, voice: Voice) -> None:
	def offered() -> bool:
		return START in {action.name for action in actions.enabled()}

	start(server, voice, ADA)
	assert offered()
	SERVICE.apply(on=True, transcription=False)
	eventually(lambda: not SERVICE.recording, "the bot to leave")
	assert not voice.connected and not offered()
	assert "nothing intelligible" in posted(server).body["content"]


def test_with_two_transcriptions_running_the_user_says_which_to_stop(server: FakeDiscord, voice: Voice, tmp_path: Path) -> None:
	assert actions.route("stop the transcription")
	turn_on(transcription=True)
	assert "No Discord transcription is running" in tool(STOP)
	start(server, voice, ADA)
	assert actions.route("stop the transcription") is None

	(tmp_path / "meeting.json").touch()
	assert ask(STOP) is None
	assert "Two transcriptions are running" in tool(STOP) and voice.connected
	assert ask(STOP, discord_only=True) == "Claire wants to stop the Discord transcription of #lounge of Lab"
	assert tool(STOP, discord_only="true").startswith("The bot left")
	posted(server)


@pytest.mark.parametrize(("pieces", "expected"), [
	# Two people at once
	([(ADA, 0.5, 1.0), (BOB, 0.5, 1.2)], {"000000500-2": 0.5, "000000700-3": 0.5}),
	# A pause cuts, a shorter silence stays, and that of the network does not
	([(ADA, 0.5, 1.0), (ADA, 0.5, 1.9), (ADA, 0.5, 2.5), (ADA, 0.5, 4.0)], {"000000500-2": 1.9, "000003500-2": 0.5}),
	# A noise
	([(ADA, 0.1, 1.0)], {}),
	# Whisper hears 30 s at once
	([(ADA, 0.5, at / 2) for at in range(1, 61)], {"000000000-2": 28.0, "000028000-2": 2.0}),
])
def test_the_sound_of_each_person_is_cut_into_sentences(
	tmp_path: Path, pieces: list[tuple[int, float, float]], expected: dict[str, float],
) -> None:
	recorder = Recorder(tmp_path, 0.0)
	for user, seconds, at in pieces:
		recorder.hear(user, sound(seconds), at)
	recorder.close_all()
	assert {path.stem: round(len(transcriber.sound(path)) / 16000, 1) for path in tmp_path.iterdir()} == expected


def test_a_sentence_whisper_fails_on_is_tried_again_until_the_recording_ends(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	session = Session(guild="Lab", channel="lounge", channel_id=LOUNGE, started_at=1.0)
	session.save(tmp_path)
	recorder = Recorder(tmp_path, 0.0)
	recorder.hear(ADA, sound(0.5), 1.0)
	recorder.close_all()
	tried: list[int] = []

	def failing(cpu_threads: int) -> None:
		tried.append(cpu_threads)
		if len(tried) == 2:
			Session(guild="Lab", channel="lounge", channel_id=LOUNGE, started_at=1.0, ended_at=2.0).save(tmp_path)
		raise RuntimeError("CUDA out of memory")

	monkeypatch.setattr(transcriber, "load_whisper", failing)
	monkeypatch.setattr(transcriber, "POLL_S", 0)
	with pytest.raises(RuntimeError, match="CUDA"):
		transcriber.transcribe(tmp_path)
	assert len(tried) == 3 and len(list(tmp_path.glob("*.wav"))) == 1


def test_a_text_is_dated_named_and_empty_when_nothing_was_understood(tmp_path: Path) -> None:
	session = Session(guild="Lab", channel="lounge", channel_id=LOUNGE, started_at=0.0, ended_at=65.0, speakers={ADA: "Ada"})
	assert not voice_channel.transcript(tmp_path, session)
	(tmp_path / f"003661000-{ADA}.txt").write_text("Bonjour à tous.", encoding="utf-8")
	text = voice_channel.transcript(tmp_path, session)
	assert "# Transcription of #lounge (Lab)" in text and "(1 min 05 s)" in text
	assert "+01:01:01] **Ada** : Bonjour à tous." in text


def test_a_message_with_too_many_names_counts_them() -> None:
	def told(count: int) -> str:
		speakers = {number: f"speaker_{number}" for number in range(count)}
		session = Session(guild="Lab", channel="lounge", channel_id=LOUNGE, started_at=0.0, ended_at=42.0, speakers=speakers)
		return delivering.summary(session, understood=True)

	assert told(1).endswith(r"#lounge · 42 s · speaker\_0")
	assert told(300).endswith("· 300 speakers")


def test_the_hub_is_told_of_a_transcription_until_its_text_is_posted(
	server: FakeDiscord, voice: Voice, monkeypatch: pytest.MonkeyPatch,
) -> None:
	told: list[object] = []
	monkeypatch.setattr(PEER, "send", told.append)
	start(server, voice, ADA)
	voice.say(ADA, 0.5)
	stop()
	posted(server)

	def acts() -> list[to_core.BotActs]:
		return [message for message in told if isinstance(message, to_core.BotActs)]

	eventually(lambda: len(acts()) == 2, "the end to be told")
	assert acts() == [to_core.BotActs({str(LOUNGE): "transcribes"}), to_core.BotActs()]

