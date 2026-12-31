""" The text of a recorded voice channel: a process transcribes it, `voice/transcriber.py`, and the bot posts it in the channel's chat.

The folder of a session stays until its text is posted, so that the next bot finishes what this one could not.
The user's copy is a `.md`, as the hub takes the `.txt` of its folder for meetings.
"""
# Imports
import asyncio
import logging
import re
import shutil
import sys
from collections.abc import Sequence
from datetime import datetime
from io import BytesIO
from pathlib import Path

import aiohttp
import discord
import msgspec

from clairechan.claude_code import PROBE_FLAGS
from clairechan.config import TRANSCRIPTIONS, Config
from clairechan.face.actions.discord.downloading import safe_name
from clairechan.face.actions.discord.service import SERVICE
from clairechan.i18n import tr
from clairechan.voice import voice_channel
from clairechan.voice.voice_channel import SESSION, Session

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
TRANSCRIBER: tuple[str, ...] = (sys.executable, "-m", "clairechan.voice.transcriber")
MESSAGE_CHARS: int = 2000


# Classes
class Delivery:
	def __init__(self, bot: discord.Client) -> None:
		self.bot = bot
		self.transcribing = asyncio.Lock()
		""" Held while a transcriber runs, so that a single Whisper is loaded. """
		self.taken: set[Path] = set()
		""" The folders of the sessions this bot records, transcribes or could not deliver. """

	def left(self) -> list[Path]:
		""" The folders an earlier bot left, now taken, each session ended where the crash that cut it did. """
		folders = [path.parent for path in voice_channel.FOLDER.glob(f"*/{SESSION}") if path.parent not in self.taken]
		self.taken.update(folders)
		for folder in folders:
			session = voice_channel.load(folder)
			if not session.ended_at:
				last = max(path.stat().st_mtime for path in folder.iterdir())
				msgspec.structs.replace(session, ended_at=last).save(folder)
		return folders

	async def deliver(self, folder: Path, ended: asyncio.Event) -> None:
		""" Has a session transcribed, from now or once it `ended` as the config says, then posts its text. """
		with SERVICE.doing(voice_channel.load(folder).channel_id, "transcribes"):
			code = await self.transcribe(folder, ended)
			await ended.wait()
			await self.post(folder, done=code == 0)

	async def transcribe(self, folder: Path, ended: asyncio.Event) -> int:
		if Config.load().discord_transcribe_after:
			await ended.wait()
		async with self.transcribing:
			with (folder / "transcriber.log").open("ab") as log:
				# It stops when its input closes, as this process ends
				process = await asyncio.create_subprocess_exec(
					*TRANSCRIBER, str(folder), stdin=asyncio.subprocess.PIPE, stdout=log, stderr=log, creationflags=PROBE_FLAGS,
				)
			try:
				return await process.wait()
			finally:
				if process.returncode is None:
					process.kill()
					await process.wait()

	async def post(self, folder: Path, *, done: bool) -> None:
		""" Gives the user, then the channel, the text and drops the session, or says once that it failed and keeps it. """
		session = voice_channel.load(folder)
		text = voice_channel.transcript(folder, session) if done else ""
		if text:
			TRANSCRIPTIONS.mkdir(parents=True, exist_ok=True)
			(TRANSCRIPTIONS / copy_name(session)).write_text(text, encoding="utf-8")

		channel = self.bot.get_channel(session.channel_id)
		if not isinstance(channel, discord.VoiceChannel):
			LOG.warning("The voice channel transcribed in %s cannot be seen any more", folder)
			return
		if not done:
			LOG.error("The transcription in %s failed, its transcriber.log says why", folder)
			if not session.failed:
				msgspec.structs.replace(session, failed=True).save(folder)
				await say(channel, tr(
					"⚠️ The transcription failed. The sound is kept, and tried again when the bot next starts.",
					"⚠️ La transcription a échoué. Le son est gardé, et réessayé au prochain démarrage du bot.",
				))
			return

		name = f"transcription_{datetime.fromtimestamp(session.started_at):%Y-%m-%d_%H-%M}.md"
		files = [discord.File(BytesIO(text.encode()), filename=name)] if text else []
		if await say(channel, summary(session, understood=bool(text)), files):
			shutil.rmtree(folder)


# Functions
def copy_name(session: Session) -> str:
	""" The file of the user's copy, the same when a text is delivered again.

	>>> copy_name(Session(guild="", channel="a/b: c?", channel_id=1, started_at=datetime(2026, 12, 30, 21, 2, 5).timestamp()))
	'Discord_2026-12-30_21-02-05_a_b_ c_.md'
	"""
	channel = re.sub(r"[\\/]", "_", session.channel)
	return safe_name(f"Discord_{datetime.fromtimestamp(session.started_at):%Y-%m-%d_%H-%M-%S}_{channel}.md", session.channel_id)


def summary(session: Session, *, understood: bool) -> str:
	""" The message a text is joined to. """
	lasted = voice_channel.duration(session)
	if not understood:
		return tr(
			f"📝 Transcription of #{session.channel} ({lasted}): nothing intelligible was said.",
			f"📝 Transcription de #{session.channel} ({lasted}) : rien d'intelligible n'a été dit.",
		)
	title = tr(f"📝 Transcription of #{session.channel} · {lasted}", f"📝 Transcription de #{session.channel} · {lasted}")
	names = ", ".join(discord.utils.escape_markdown(name) for name in session.speakers.values())
	if len(message := f"{title} · {names}") <= MESSAGE_CHARS:
		return message
	return tr(f"{title} · {len(session.speakers)} speakers", f"{title} · {len(session.speakers)} locuteurs")


async def say(
	channel: discord.VoiceChannel, message: str, files: Sequence[discord.File] = (), mentioned: Sequence[discord.Member] = (),
) -> bool:
	""" Writes in the chat of a voice channel, and returns whether Discord took it. """
	allowed = discord.AllowedMentions(everyone=False, roles=False, users=mentioned)
	try:
		await channel.send(message, files=files, allowed_mentions=allowed)
	except (discord.HTTPException, aiohttp.ClientError, OSError) as error:
		LOG.warning("Discord did not take a message about a transcription: %s", type(error).__name__)
		return False
	return True

