""" The sound of a voice channel, person by person, which `discord.py` does not receive.

Only this module loads `discord-ext-voice-recv`, which an install may lack, and which opens the end-to-end encryption
of Discord (DAVE) with `davey`.
"""
# Imports
import asyncio
import logging
import time
from collections.abc import Callable
from typing import override

import discord
from discord.ext import voice_recv

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
JOIN_S: float = 30.0
""" How long the bot tries to join, within the time a tool waits for it. """
type Heard = Callable[[int, bytes, float], None]
""" Takes the id of who speaks, a piece of their sound and when it came, on the clock of `time.monotonic`. """


# Classes
class Sink(voice_recv.AudioSink):
	def __init__(self, heard: Heard) -> None:
		""" Hands the sound to `heard`, on the loop that builds it. """
		super().__init__()
		self.heard = heard
		self.loop = asyncio.get_running_loop()

	@override
	def wants_opus(self) -> bool:
		return False

	@override
	def write(self, user: discord.Member | discord.User | None, data: voice_recv.VoiceData) -> None:
		# Either may be missing while the keys of the encryption are exchanged
		if user and data.pcm:
			self.loop.call_soon_threadsafe(self.heard, user.id, data.pcm, time.monotonic())

	@override
	def cleanup(self) -> None:
		pass


# Functions
async def join(channel: discord.VoiceChannel, heard: Heard) -> voice_recv.VoiceRecvClient:
	""" Has the bot listen in a voice channel, muted. """
	client = await channel.connect(timeout=JOIN_S, cls=voice_recv.VoiceRecvClient, self_deaf=False, self_mute=True)
	try:
		client.listen(Sink(heard), after=on_stopped)
	except discord.ClientException:
		await client.disconnect(force=True)
		raise
	return client


def on_stopped(error: Exception | None) -> None:
	if error:
		LOG.error("The sound of a Discord voice channel stopped: %s", type(error).__name__)

