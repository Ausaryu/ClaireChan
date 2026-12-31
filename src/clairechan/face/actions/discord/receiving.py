""" The sound of a voice channel, person by person, which `discord.py` does not receive.

Each datagram is an RTP packet (RFC 3550) that Discord encrypts, around an Opus frame its sender encrypts end to end (DAVE).
Only this module loads `davey` and PyNaCl, which an install may lack.
"""
# Imports
import logging
import struct
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from typing import Self, override

import davey
import discord
import msgspec
from discord.gateway import DiscordVoiceWebSocket
from discord.opus import Decoder, OpusError
from discord.voice_state import VoiceConnectionState
from nacl.exceptions import CryptoError
from nacl.secret import Aead

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
JOIN_S: float = 30.0
""" How long the bot tries to join, within the time a tool waits for it. """
HOLD_S: float = 0.1
""" How long the packets after a missing one wait for it. """
LATE: int = 100
""" How many packets behind the next one is late, further behind being a stream that starts again. """
UNREADABLE: int = 50
""" After how many unreadable packets in a row, a second of speech, the log tells it. """
RTP_HEADER: struct.Struct = struct.Struct(">BBHII")
OPUS: int = 0x78
""" The type of the RTP packets that hold voice. """
SILENCE: bytes = b"\xf8\xff\xfe"
""" The frame that ends what someone says, which Discord also sends by itself, never encrypted end to end. """
type Heard = Callable[[int, bytes, float], None]
""" Takes the id of who speaks, a piece of their sound and when it came, on the clock of `time.monotonic`. """


# Classes
class Speaking(msgspec.Struct, frozen=True):
	user_id: int
	ssrc: int
	""" The number of their stream, on each of its packets. """


class Left(msgspec.Struct, frozen=True):
	user_id: int


@dataclass(frozen=True)
class Packet:
	sequence: int
	frame: bytes
	""" Still encrypted end to end. """
	at: float

	@classmethod
	def opened(cls, datagram: bytes, key: bytes, at: float) -> Self:
		""" Decrypts a datagram in the mode `aead_xchacha20_poly1305_rtpsize`.

		Raises:
			CryptoError:              It is not encrypted with this key.
			ValueError, struct.error: It is cut short.
		"""
		flags, _, sequence, _, _ = RTP_HEADER.unpack_from(datagram)
		clear, extension = RTP_HEADER.size + 4 * (flags & 0x0F), 0
		if flags & 0x10:
			extension = 4 * struct.unpack_from(">2xH", datagram, clear)[0]
			clear += 4

		nonce = datagram[-4:].ljust(Aead.NONCE_SIZE, b"\0")
		content = Aead(key).decrypt(datagram[clear:-4], datagram[:clear], nonce)
		padding = content[-1] if flags & 0x20 and content else 0
		return cls(sequence, content[extension:len(content) - padding], at)


class Speaker:
	""" The stream of one person: its packets are put back in order, then decoded. """
	def __init__(self, user: int) -> None:
		self.user = user
		self.decoder = Decoder()
		self.next: int | None = None
		""" The sequence number to play. """
		self.waiting: dict[int, Packet] = {}
		""" What came after a missing packet, by sequence number. """
		self.held = False
		""" Whether they are to be played soon, the missing one come or not. """
		self.unreadable = 0
		""" How many packets could not be read since the last that was. """

	def add(self, packet: Packet) -> None:
		if self.next is None:
			self.next = packet.sequence
		if not 0 < (self.next - packet.sequence) % 0x10000 <= LATE:
			self.waiting[packet.sequence] = packet

	def ready(self, *, skip: bool) -> Iterator[Packet]:
		""" Takes the packets to play now, with `skip` those after a missing one too. """
		while self.waiting and self.next is not None:
			if self.next not in self.waiting:
				if not skip:
					return
				self.next = min(self.waiting, key=self.behind)
			packet = self.waiting.pop(self.next)
			self.next = (self.next + 1) % 0x10000
			yield packet

	def behind(self, sequence: int) -> int:
		return (sequence - (self.next or 0)) % 0x10000

	def failed(self, error: Exception) -> None:
		self.unreadable += 1
		if self.unreadable == UNREADABLE:
			LOG.warning("The sound of someone in a Discord voice channel cannot be read: %s", type(error).__name__)


class Connection(VoiceConnectionState):
	@override
	async def _poll_voice_ws(self, reconnect: bool) -> None:
		""" Leaves the channel on an error `discord.py` does not expect, after which it would follow neither keys nor people. """
		try:
			await super()._poll_voice_ws(reconnect)
		except Exception as error:  # noqa: BLE001
			LOG.error("The connection to a Discord voice channel failed: %s", type(error).__name__)
			await self.disconnect()


class Listener(discord.VoiceClient):
	""" Listens in a voice channel. Its state is only touched on the loop of the bot. """
	supported_modes = ("aead_xchacha20_poly1305_rtpsize",)

	def __init__(self, client: discord.Client, channel: discord.abc.Connectable) -> None:
		super().__init__(client, channel)
		self.heard: Heard | None = None
		self.speakers: dict[int, Speaker] = {}
		""" Who speaks in each stream, by its SSRC. """

	@override
	def create_connection_state(self) -> VoiceConnectionState:
		return Connection(self, hook=self.on_message)

	def listen(self, heard: Heard) -> None:
		""" Hands the sound to `heard`, on the loop of the bot, until it leaves the channel. """
		self.heard = heard
		self._connection.add_socket_listener(self.on_datagram)

	def is_listening(self) -> bool:
		""" Whether it hears the channel, or will once `discord.py` has connected again. """
		return self.heard is not None

	@override
	async def disconnect(self, *, force: bool = False) -> None:
		self.heard = None
		await super().disconnect(force=force)

	@override
	def cleanup(self) -> None:
		super().cleanup()
		if self.heard:
			self.heard = None
			LOG.error("The sound of a Discord voice channel stopped")

	async def on_message(self, _socket: DiscordVoiceWebSocket, message: Mapping[str, object]) -> None:
		""" Follows who speaks in which stream. """
		match message["op"]:
			case DiscordVoiceWebSocket.READY:
				# A new session gives everyone new streams
				self.speakers.clear()
			case DiscordVoiceWebSocket.SPEAKING:
				speaking = msgspec.convert(message["d"], Speaking, strict=False)
				known = self.speakers.get(speaking.ssrc)
				if not known or known.user != speaking.user_id:
					self.forget(speaking.user_id)
					self.speakers[speaking.ssrc] = Speaker(speaking.user_id)
			case DiscordVoiceWebSocket.CLIENT_DISCONNECT:
				self.forget(msgspec.convert(message["d"], Left, strict=False).user_id)
			case _:
				pass

	def forget(self, user: int) -> None:
		self.speakers = {ssrc: speaker for ssrc, speaker in self.speakers.items() if speaker.user != user}

	def on_datagram(self, datagram: bytes) -> None:
		""" Takes a datagram on the thread of `discord.py` that reads the socket. """
		self.loop.call_soon_threadsafe(self.receive, datagram, time.monotonic())

	def receive(self, datagram: bytes, at: float) -> None:
		if len(datagram) < RTP_HEADER.size:
			return
		_, kind, _, _, ssrc = RTP_HEADER.unpack_from(datagram)
		if kind & 0x7F != OPUS or not (speaker := self.speakers.get(ssrc)):
			return

		try:
			packet = Packet.opened(datagram, bytes(self.secret_key), at)
		except (CryptoError, ValueError, struct.error) as error:
			speaker.failed(error)
			return

		speaker.add(packet)
		self.hand_over(speaker, skip=False)
		if speaker.waiting and not speaker.held:
			speaker.held = True
			self.loop.call_later(HOLD_S, self.release, speaker)

	def release(self, speaker: Speaker) -> None:
		speaker.held = False
		self.hand_over(speaker, skip=True)

	def hand_over(self, speaker: Speaker, *, skip: bool) -> None:
		for packet in speaker.ready(skip=skip):
			try:
				frame = self.decrypted(speaker.user, packet.frame)
				pcm = speaker.decoder.decode(frame, fec=False)
			except (OpusError, ValueError) as error:
				speaker.failed(error)
				continue
			speaker.unreadable = 0
			# Some send silence without end, which would never let their sentence end
			if self.heard and frame != SILENCE:
				self.heard(speaker.user, pcm, packet.at)

	def decrypted(self, user: int, frame: bytes) -> bytes:
		""" The Opus frame in what `user` sent, encrypted end to end unless someone there cannot be. """
		session = self._connection.dave_session
		if session and self._connection.dave_protocol_version:
			return session.decrypt(user, davey.MediaType.audio, frame)
		return frame


# Functions
async def join(channel: discord.VoiceChannel, heard: Heard) -> Listener:
	""" Has the bot listen in a voice channel, muted. """
	client = await channel.connect(timeout=JOIN_S, cls=Listener, self_deaf=False, self_mute=True)
	client.listen(heard)
	return client

