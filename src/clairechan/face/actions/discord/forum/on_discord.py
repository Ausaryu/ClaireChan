""" What she does in a post on Discord: her replies, the pin of a summary and the tags. It registers no command. """
# Imports
import contextlib
import logging
from collections.abc import Generator, Sequence
from enum import Enum
from io import BytesIO

import aiohttp
import discord

from clairechan.face.actions.discord.forum import settings
from clairechan.face.actions.discord.forum.wording import pieces
from clairechan.face.actions.discord.service import RefusedError
from clairechan.i18n import tr

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
APPLIED: int = 5
""" The most tags Discord takes on a post. """


# Classes
class Stage(Enum):
	""" The names of a tag, in English and in French: a forum may already have either. """
	IN_PROGRESS = ("in progress", "en cours")
	DECIDED = ("decided", "décidé")
	DROPPED = ("abandoned", "abandonné")


# Functions
async def forum_at(client: discord.Client, link: str) -> tuple[settings.Guild, settings.Forum]:
	""" The forum a link leads to.

	Raises:
		RefusedError: The bot cannot answer there.
	"""
	if not (ids := settings.linked(link)):
		raise RefusedError(tr(
			"This is not the link of a channel. Right-click the forum in Discord, then Copy Link.",
			"Ce n'est pas le lien d'un salon. Clic droit sur le forum dans Discord, puis Copier le lien.",
		))

	guild = client.get_guild(ids[0])
	channel = guild.get_channel(ids[1]) if guild else None
	if not guild or not channel or not channel.permissions_for(guild.me).view_channel:
		raise RefusedError(tr("The bot does not see this channel.", "Le bot ne voit pas ce salon."))
	if not isinstance(channel, discord.ForumChannel):
		raise RefusedError(tr(f"{channel.name} is not a forum.", f"{channel.name} n'est pas un forum."))

	may = channel.permissions_for(guild.me)
	if not may.read_message_history or not may.send_messages_in_threads:
		raise RefusedError(tr(
			"The bot needs Read Message History and Send Messages in Threads there.",
			"Il manque au bot Voir les anciens messages ou Envoyer des messages dans les fils.",
		))
	return settings.Guild(guild.id, guild.name), settings.Forum(channel.id, channel.name, settings.id_now())


async def reply(room: discord.Thread, text: str, to: int, files: Sequence[tuple[str, bytes]] = ()) -> list[discord.Message]:
	""" Answers a message, or writes in the post if it is gone, with the names and the contents of files. """
	reference = discord.MessageReference(message_id=to, channel_id=room.id, fail_if_not_exists=False)
	first, *others = pieces(text)
	attached = [discord.File(BytesIO(data), filename=name) for name, data in files]
	return [await room.send(first, reference=reference, files=attached), *[await room.send(piece) for piece in others]]


async def pin(message: discord.Message) -> None:
	with attempting("pin the summary"):
		await message.pin()


async def tag(room: discord.Thread, stage: Stage) -> None:
	""" Shows how far a post is, by a tag of the forum, created when it has none. A closed post stays so when she answers there. """
	ours = {name for known in Stage for name in known.value}
	if stage is Stage.IN_PROGRESS and any(applied.name.lower() in ours for applied in room.applied_tags):
		return
	if isinstance(room.parent, discord.ForumChannel):
		with attempting("tag the post"):
			known = next((found for found in room.parent.available_tags if found.name.lower() in stage.value), None)
			shown = known or await room.parent.create_tag(name=tr(*stage.value).capitalize())
			others = [applied for applied in room.applied_tags if applied.name.lower() not in ours]
			await room.edit(applied_tags=[*others[:APPLIED - 1], shown])


@contextlib.contextmanager
def attempting(what: str) -> Generator[None]:
	""" Goes on when the bot lacks the permission, as the answer is there anyway. """
	try:
		yield
	except (discord.HTTPException, aiohttp.ClientError, OSError) as error:
		LOG.warning("Discord did not let her %s: %s", what, error)

