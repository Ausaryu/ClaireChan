""" The recording of a Discord voice channel: the bot joins it once its chat is told, and `delivering.py` has the text written.

One channel is recorded at a time, on the loop of `service.py`.
"""
# Imports
import asyncio
import contextlib
import logging
import shutil
import time
from collections.abc import Coroutine
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import discord
import msgspec

from clairechan.discord_bot.history import Channel
from clairechan.discord_bot.refusals import RefusedError
from clairechan.face.actions.discord.delivering import Delivery, say
from clairechan.face.actions.discord.sending import address
from clairechan.face.actions.discord.service import SERVICE
from clairechan.i18n import tr
from clairechan.voice import voice_channel
from clairechan.voice.voice_channel import Recorder, Session

if TYPE_CHECKING:
	from clairechan.face.actions.discord.receiving import Listener

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
TICK_S: float = 1.0
""" How often a recording looks at who is in its channel. """
LOST_S: float = 30.0
""" How long the voice connection may be lost, `discord.py` connecting it again meanwhile. """
LIMIT_S: float = 3 * 3600.0
""" The longest recording. """


# Classes
# `record`, `stop` and `hear` change it as the recording goes
@dataclass
class Recording:
	channel: discord.VoiceChannel
	folder: Path
	session: Session
	started: float
	""" On the clock of `time.monotonic`, as `connected`. """
	recorder: Recorder
	warned: set[int]
	""" Who was told that the channel is recorded. """
	connected: float
	""" When the voice connection was last seen working. """
	stop: asyncio.Event = field(default_factory=asyncio.Event)
	reason: str = ""
	""" Why it was asked to stop. """
	ended: asyncio.Event = field(default_factory=asyncio.Event)
	""" Set once the bot left, told the channel and wrote the last sentence. """

	def hear(self, user: int, pcm: bytes, at: float) -> None:
		member = self.channel.guild.get_member(user)
		if not member or member.bot:
			return
		if user not in self.session.speakers:
			self.session = msgspec.structs.replace(self.session, speakers=self.session.speakers | {user: member.display_name})
			self.session.save(self.folder)
		self.recorder.hear(user, pcm, at)

	def over(self, client: Listener, now: float) -> str:
		""" Why it must end now, empty when it goes on. """
		if client.is_connected():
			self.connected = now
		here = self.channel.guild.me.voice
		if self.stop.is_set():
			return self.reason
		if now - self.started >= LIMIT_S:
			return tr("the longest duration is reached", "durée maximale atteinte")
		if not people(self.channel):
			return tr("nobody is left", "plus personne dans le salon")
		if (here and here.channel != self.channel) or not client.is_listening() or now - self.connected >= LOST_S:
			return tr("the bot lost the channel", "le bot a perdu le salon")
		return ""

	async def warn(self) -> None:
		""" Tells those who joined since that they are recorded. """
		for member in people(self.channel):
			if member.id not in self.warned:
				self.warned.add(member.id)
				await say(self.channel, tr(
					f"🔴 {member.mention}: this voice channel is being transcribed. Leave it if you do not want to be recorded.",
					f"🔴 {member.mention} : ce salon vocal est transcrit en ce moment. Quitte-le si tu ne veux pas être enregistré.",
				), mentioned=[member])


class Transcriptions:
	""" The recording of a bot and the texts it has not posted yet. """
	def __init__(self, bot: discord.Client) -> None:
		self.bot = bot
		self.current: Recording | None = None
		self.tasks: set[asyncio.Task[None]] = set()
		self.delivery = Delivery(bot)

	async def propose(self) -> str:
		""" Where the user of the bot is, or the channels to ask them about, for the session to call again with one. """
		application = self.bot.application
		owner = application and (application.team.owner_id if application.team else application.owner.id)
		channels = [channel for guild in self.bot.guilds for channel in guild.voice_channels if people(channel)]
		for channel in channels:
			if any(member.id == owner for member in people(channel)):
				return tr(
					f"Nothing started yet. The user is in {named(channel)}: call again with the channel `{addressed(channel)}`.",
					f"Rien n'a commencé. L'utilisateur est dans {named(channel)} : rappelle avec le salon `{addressed(channel)}`.",
				)
		if not channels:
			return tr("Nothing started: nobody is in a voice channel.", "Rien n'a commencé : tous les salons vocaux sont vides.")
		listed = "\n".join(f"{len(people(channel))}: `{addressed(channel)}`" for channel in channels)
		return tr(
			"Nothing started, as the user is in no voice channel. Ask them which of these to transcribe, each after how many people "
			f"are there, then call again with it:\n{listed}",
			"Rien n'a commencé, car l'utilisateur n'est dans aucun salon vocal. Demande-lui lequel transcrire parmi ceux-ci, chacun "
			f"après son nombre de personnes, puis rappelle avec lui :\n{listed}",
		)

	async def start(self, number: int) -> str:
		channel = self.bot.get_channel(number)
		if not isinstance(channel, discord.VoiceChannel):
			raise RefusedError(tr("The bot does not see this voice channel.", "Le bot ne voit pas ce salon vocal."))
		self.check(channel)
		try:
			from clairechan.face.actions.discord import receiving
		except ImportError as error:
			raise RefusedError(tr(
				"The packages of the `discord-voice` group are missing: docs/configuration.md says how to install them.",
				"Les paquets du groupe `discord-voice` manquent : docs/configuration.md dit comment les installer.",
			)) from error

		now, clock = time.time(), time.monotonic()
		folder = voice_channel.FOLDER / f"{int(now)}-{channel.id}"
		recording = self.current = Recording(
			channel, folder, Session(guild=channel.guild.name, channel=channel.name, channel_id=channel.id, started_at=now),
			started=clock, recorder=Recorder(folder, clock), warned={member.id for member in people(channel)}, connected=clock,
		)
		self.delivery.taken.add(folder)
		try:
			# Nobody is recorded before the chat says so
			await channel.send(tr(
				f"🔴 **This voice channel is being transcribed**, {named(channel)}. What is said here is recorded, then written down. "
				"Leave the channel if you do not want to be recorded.",
				f"🔴 **Transcription en cours** de ce salon vocal, {named(channel)}. Ce qui s'y dit est enregistré puis transcrit. "
				"Quitte le salon si tu ne veux pas être enregistré.",
			))
			folder.mkdir(parents=True)
			recording.session.save(folder)
			client = await receiving.join(channel, recording.hear)
		except BaseException as error:
			self.current = None
			recording.ended.set()
			shutil.rmtree(folder, ignore_errors=True)
			if not isinstance(error, (TimeoutError, discord.ClientException, discord.ConnectionClosed)):
				raise
			await say(channel, tr(
				"⏹️ Transcription cancelled: the bot could not join the channel.",
				"⏹️ Transcription annulée : le bot n'a pas pu rejoindre le salon.",
			))
			raise RefusedError(tr("The bot could not join the channel.", "Le bot n'a pas pu rejoindre le salon.")) from error

		SERVICE.recorded.emit(named(channel))
		self.follow(self.record(recording, client))
		self.follow(self.delivery.deliver(folder, recording.ended))
		return tr(f"The bot now records {named(channel)}.", f"Le bot enregistre maintenant {named(channel)}.")

	def check(self, channel: discord.VoiceChannel) -> None:
		""" Refuses a channel the bot cannot record.

		Raises:
			RefusedError: The reason.
		"""
		if self.current:
			where = named(self.current.channel)
			raise RefusedError(tr(f"{where} is already being transcribed.", f"{where} est déjà en cours de transcription."))
		if channel.guild.me.voice:
			raise RefusedError(tr(
				"The bot is already in a voice channel of this server, for another program that shares its application: "
				"a server takes one voice connection of it.",
				"Le bot est déjà dans un salon vocal de ce serveur, pour un autre programme qui partage son application : "
				"un serveur n'en accepte qu'une connexion vocale.",
			))
		rights = channel.permissions_for(channel.guild.me)
		if not (rights.view_channel and rights.connect and rights.send_messages and rights.attach_files):
			raise RefusedError(tr(
				f"The bot needs the permissions to view {named(channel)}, connect to it, write and attach files there.",
				f"Il faut au bot les droits de voir {named(channel)}, de s'y connecter, d'y écrire et d'y joindre des fichiers.",
			))
		if not people(channel):
			raise RefusedError(tr(
				f"Nobody is in {named(channel)}: nothing to transcribe.", f"Personne dans {named(channel)} : rien à transcrire.",
			))

	async def stop(self, reason: str) -> str:
		""" Has the bot leave, and returns once it did. """
		if not (recording := self.current):
			raise RefusedError(tr("No Discord transcription is running.", "Aucune transcription Discord ne tourne."))
		recording.reason = reason
		recording.stop.set()
		await recording.ended.wait()
		return tr(
			f"The bot left {named(recording.channel)}, and will post the text in its chat once it is transcribed, "
			"with a copy in the Transcriptions folder of this PC.",
			f"Le bot a quitté {named(recording.channel)}, et publiera le texte dans son chat une fois transcrit, "
			"avec une copie dans le dossier Transcriptions de ce PC.",
		)

	async def close(self) -> None:
		if self.current:
			await self.stop(tr("the bot stops", "le bot s'arrête"))
		for task in self.tasks:
			task.cancel()
		if self.tasks:
			await asyncio.wait(self.tasks)

	def resume(self) -> None:
		""" Has the texts of the sessions that an earlier bot left written. """
		ended = asyncio.Event()
		ended.set()
		for folder in self.delivery.left():
			self.follow(self.delivery.deliver(folder, ended))

	def follow(self, job: Coroutine[None, None, None]) -> None:
		task = asyncio.create_task(job)
		self.tasks.add(task)
		task.add_done_callback(self.on_done)

	def on_done(self, task: asyncio.Task[None]) -> None:
		self.tasks.discard(task)
		if not task.cancelled() and (error := task.exception()):
			LOG.error("A Discord transcription stopped: %s", type(error).__name__)

	async def record(self, recording: Recording, client: Listener) -> None:
		""" Follows a recording to its end, and has the bot leave whatever happens. """
		reason = ""
		try:
			while not (reason := recording.over(client, now := time.monotonic())):
				recording.recorder.close_idle(now)
				await recording.warn()
				with contextlib.suppress(TimeoutError):
					await asyncio.wait_for(recording.stop.wait(), TICK_S)
		finally:
			try:
				# `discord.py` waits 30 s to leave a channel it has already left
				if client.is_listening():
					await client.disconnect(force=True)
			finally:
				recording.recorder.close_all()
				recording.session = msgspec.structs.replace(recording.session, ended_at=time.time())
				recording.session.save(recording.folder)
				self.current = None
				SERVICE.recorded.emit("")
				reason = reason or tr("an error", "une erreur")
				await say(recording.channel, tr(
					f"⏹️ **End of the transcription** of this voice channel ({reason}).",
					f"⏹️ **Fin de la transcription** de ce salon vocal ({reason}).",
				))
				recording.ended.set()


# Functions
def people(channel: discord.VoiceChannel) -> list[discord.Member]:
	return [member for member in channel.members if not member.bot]


def addressed(channel: discord.VoiceChannel) -> str:
	return address(Channel(channel.id, channel.guild.name, channel.guild.id, channel.name, channel.type.name, parent=0))


def named(channel: discord.VoiceChannel) -> str:
	return tr(f"#{channel.name} of {channel.guild.name}", f"#{channel.name} de {channel.guild.name}")

