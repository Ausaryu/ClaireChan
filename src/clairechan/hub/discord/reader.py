""" Reads into the history of the hub what its bot hears or missed, but for what a stranger piles up. """
# Imports
from collections.abc import Callable, Sequence
from typing import override

import discord

from clairechan.discord_bot.catching_up import Reader, Room
from clairechan.discord_bot.history import History
from clairechan.hub.discord.settings import Kept

# Constants
STRANGER_MESSAGES: int = 50
""" How many messages of someone who waits for the user's yes are kept. """


# Classes
class ServerReader(Reader):
	""" Keeps only the first messages of someone who waits for the user's yes, whether they come now or were missed. """
	def __init__(self, client: discord.Client, history: History, kept: Kept, caught_up: Callable[[Room], None]) -> None:
		super().__init__(client, history, caught_up)
		self.settings = kept

	@override
	def keep(self, messages: Sequence[discord.Message]) -> None:
		room = self.history.channel(messages[0].channel.id) if messages else None
		if not room or room.guild_id or self.settings.now.may_talk(room.parent):
			super().keep(messages)
			return
		person = self.settings.now.people.get(str(room.parent))
		since = person.answered if person else 0
		for message in sorted(messages, key=lambda each: each.id):
			waits = message.author.id == room.parent and message.id > since and not self.history.message(message.id)
			if not waits or len(self.history.written_by(room.parent, room.id, since, STRANGER_MESSAGES)) < STRANGER_MESSAGES:
				super().keep([message])

