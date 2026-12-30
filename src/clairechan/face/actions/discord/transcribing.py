""" The tools that have the bot transcribe a voice channel, each start and each stop asked for or agreed to by the user. """
# Imports
from clairechan.face.actions.discord.sending import Arguments, approve, refusing, voice_channel
from clairechan.face.actions.discord.service import SERVICE
from clairechan.i18n import tr


# Functions
@refusing
def start(arguments: Arguments) -> str:
	""" Has the bot record the channel, or without one says which to call again with, or to ask the user about. """
	if not arguments.get("channel"):
		return SERVICE.ask(lambda bot: bot.transcriptions.propose())
	channel = voice_channel(arguments)
	approve("transcription_start", arguments)
	return SERVICE.ask(lambda bot: bot.transcriptions.start(channel.id))


@refusing
def stop(arguments: Arguments) -> str:
	SERVICE.to_stop(arguments)
	approve("transcription_stop", arguments)
	return SERVICE.ask(lambda bot: bot.transcriptions.stop(tr("asked by the bot's owner", "demandé par le propriétaire du bot")))

