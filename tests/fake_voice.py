""" A Discord voice server on the loopback: its WebSocket and its UDP socket, which the real `discord.py` connects to.

With DAVE it is also the external sender of the MLS group (RFC 9420) of the channel, whose member Ada lets the bot in.
"""
# Imports
import asyncio
import json
import os
import struct
from collections.abc import Awaitable, Callable
from typing import override

import davey
from aiohttp import WSMsgType, web
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from discord.opus import Encoder
from fake_discord import ADA, FakeDiscord
from nacl.secret import Aead
from stouputils.typing import JsonDict

# Constants
MODE: str = "aead_xchacha20_poly1305_rtpsize"
FRAME: int = 960
""" The samples of a frame of 20 ms. """


# Functions
def prefixed(data: bytes) -> bytes:
	""" A vector of MLS, after its length. """
	return (bytes([len(data)]) if len(data) < 64 else struct.pack(">H", 0x4000 | len(data))) + data


def frames(count: int, pitch: int = 7) -> list[bytes]:
	""" The Opus frames of a sound that changes all along, so that each one decodes to its own samples. """
	encoder = Encoder()
	return [
		encoder.encode(struct.pack("<1920h", *((number * pitch * (index + 1)) % 9000 for number in range(2 * FRAME))), FRAME)
		for index in range(count)
	]


# Classes
class FakeVoice(asyncio.DatagramProtocol):
	""" One voice channel, on the loop of the fake Discord. """
	def __init__(self, discord: FakeDiscord, channel: int, *, dave: bool) -> None:
		self.discord = discord
		self.channel = channel
		self.dave = dave
		self.key = b""
		""" That of the transport, new for each connection. """
		self.sender = ec.generate_private_key(ec.SECP256R1())
		self.ada: davey.DaveSession | None = None
		self.sockets: list[web.WebSocketResponse] = []
		self.nonce = 0
		discord.voice_endpoint = discord.do(self.start)

	async def start(self) -> str:
		self.udp, _ = await asyncio.get_running_loop().create_datagram_endpoint(lambda: self, local_addr=("127.0.0.1", 0))
		app = web.Application()
		app.router.add_get("/", self.connected)
		self.runner = web.AppRunner(app)
		await self.runner.setup()
		await web.TCPSite(self.runner, "127.0.0.1", 0).start()
		return f"127.0.0.1:{self.runner.addresses[0][1]}"

	def close(self) -> None:
		async def closed() -> None:
			self.udp.close()
			await self.runner.cleanup()
		self.discord.do(closed)

	@override
	def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
		""" Answers the bot that asks for its own address. """
		self.bot = addr
		self.udp.sendto(struct.pack(">HH4s64sH", 2, 70, data[4:8], addr[0].encode(), addr[1]), addr)

	async def connected(self, request: web.Request) -> web.WebSocketResponse:
		socket = web.WebSocketResponse()
		await socket.prepare(request)
		self.sockets.append(socket)
		await socket.send_json({"op": 8, "d": {"heartbeat_interval": 45_000}})
		async for frame in socket:
			if frame.type is WSMsgType.BINARY:
				if frame.data[0] == 26:
					await self.welcome(socket, frame.data[1:])
				continue
			asked: JsonDict = json.loads(frame.data)
			match asked["op"]:
				case 0:
					port = self.udp.get_extra_info("sockname")[1]
					await socket.send_json({"op": 2, "d": {
						"ssrc": 1, "ip": "127.0.0.1", "port": port, "modes": ["aead_aes256_gcm_rtpsize", MODE],
					}})
				case 1:
					assert asked["d"]["data"]["mode"] == MODE
					self.key = os.urandom(32)
					await socket.send_json({"op": 4, "d": {
						"mode": MODE, "secret_key": list(self.key), "dave_protocol_version": int(self.dave),
					}})
				case 3:
					await socket.send_json({"op": 6, "d": asked["d"]})
				case _:
					pass
		self.sockets.remove(socket)
		return socket

	# The end-to-end encryption
	async def welcome(self, socket: web.WebSocketResponse, key_package: bytes) -> None:
		""" Has Ada, first in the channel, let in the bot that sent this key package. """
		point = self.sender.public_key().public_bytes(
			serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint,
		)
		external_sender = prefixed(point) + struct.pack(">H", 1) + prefixed(b"gateway")
		self.ada = davey.DaveSession(1, ADA, self.channel)
		self.ada.set_external_sender(external_sender)
		self.ada.get_serialized_key_package()
		commit = self.ada.process_proposals(davey.ProposalsOperationType.append, prefixed(self.proposal(key_package)))
		assert commit and commit.welcome
		self.ada.process_commit(commit.commit)
		await socket.send_bytes(struct.pack(">HB", 1, 25) + external_sender)
		await socket.send_bytes(struct.pack(">HBH", 2, 30, 0) + commit.welcome)

	def proposal(self, key_package: bytes) -> bytes:
		""" The signed message of the external sender that proposes to add the owner of a key package. """
		message = b"".join((
			struct.pack(">HH", 1, 1),
			prefixed(struct.pack(">Q", self.channel)), struct.pack(">Q", 0),
			struct.pack(">BI", 2, 0), prefixed(b""),
			struct.pack(">BH", 2, 1), key_package,
		))
		signed = prefixed(b"MLS 1.0 FramedContentTBS") + prefixed(message)
		return message + prefixed(self.sender.sign(signed, ec.ECDSA(hashes.SHA256())))

	# What a test makes happen in the channel
	def do(self, job: Callable[[web.WebSocketResponse], Awaitable[object]]) -> None:
		self.discord.do(lambda: job(self.sockets[-1]))

	def tell(self, op: int, **data: object) -> None:
		self.do(lambda socket: socket.send_json({"op": op, "d": data}))

	def speaks(self, user: int, ssrc: int) -> None:
		self.tell(5, user_id=str(user), ssrc=ssrc, speaking=1)

	def packets(self, ssrc: int, sequence: int, sound: list[bytes]) -> list[bytes]:
		""" The datagrams of these frames, which Ada encrypts when the channel is encrypted end to end. """
		return [
			self.packet(ssrc, (sequence + index) % 0x10000, self.ada.encrypt_opus(frame) if self.ada else frame)
			for index, frame in enumerate(sound)
		]

	def packet(self, ssrc: int, sequence: int, frame: bytes) -> bytes:
		""" A datagram with a header extension and padding, both encrypted but for the preamble of the first. """
		header = struct.pack(">BBHII", 0xB0, 0x78, sequence, sequence * FRAME, ssrc) + struct.pack(">HH", 0xBEDE, 1)
		self.nonce += 1
		nonce = struct.pack(">I", self.nonce)
		content = b"\x10\xff\x00\x00" + frame + b"\0\0\3"
		return header + Aead(self.key).encrypt(content, header, nonce.ljust(24, b"\0")).ciphertext + nonce

	def send(self, datagrams: list[bytes]) -> None:
		async def sent() -> None:
			for datagram in datagrams:
				self.udp.sendto(datagram, self.bot)
		self.discord.do(sent)

