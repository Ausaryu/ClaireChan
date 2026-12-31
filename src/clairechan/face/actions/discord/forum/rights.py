""" Whose word a turn of a post is: that of the owner of this PC alone acts without a question (`app/sessions/forum_turns.py`). """
# Imports
from collections.abc import Sequence

import discord

from clairechan.face.actions.discord.history import Message


# Functions
async def owner(client: discord.Client) -> int:
	""" The Discord id of who owns the application of the bot, as Discord tells it, 0 when it tells none. """
	application = await client.application_info()
	return (application.team.owner_id or 0) if application.team else application.owner.id


def is_from(user: int, me: int, calls: Sequence[Message], messages: Sequence[Message]) -> bool:
	""" Whether a turn is that of `user` alone: they wrote every call, and nobody but her wrote since the first one. """
	return bool(user and calls) and all(
		message.author == user and not message.bot
		for message in [*calls, *messages] if message.id >= calls[0].id and message.author != me
	)

