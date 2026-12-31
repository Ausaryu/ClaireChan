""" The posts the bot creates in a forum for the user, with the tags the forum offers. """
# Imports
from collections.abc import Sequence
from io import BytesIO

import discord

from clairechan.face.actions.discord.history import Channel
from clairechan.face.actions.discord.service import RefusedError
from clairechan.i18n import tr


# Functions
def forum_of(client: discord.Client, place: Channel) -> discord.ForumChannel:
	found = client.get_channel(place.id)
	if isinstance(found, discord.ForumChannel):
		return found
	raise RefusedError(tr(f"The bot sees no forum in {place.name}.", f"Le bot ne voit pas de forum dans {place.name}."))


def told(forum: discord.ForumChannel) -> str:
	""" The tags of a forum, for the session to pick one. """
	names = ", ".join(tag.name for tag in forum.available_tags)
	if not names:
		return tr("This forum has no tag.", "Ce forum n'a pas d'étiquette.")
	if forum.flags.require_tag:
		return tr(f"This forum wants a `tag` among: {names}.", f"Ce forum veut un `tag` parmi : {names}.")
	return tr(f"The tags of this forum: {names}.", f"Les étiquettes de ce forum : {names}.")


def chosen(forum: discord.ForumChannel, name: str) -> list[discord.ForumTag]:
	""" The tag of this name, whatever its case, none for an empty one.

	Raises:
		RefusedError: The forum has no such tag, or wants one.
	"""
	found = [tag for tag in forum.available_tags if tag.name.casefold() == name.strip().casefold()][:1]
	if not found and (name or forum.flags.require_tag):
		raise RefusedError(tr(f"Nothing was created. {told(forum)}", f"Rien n'a été créé. {told(forum)}"))
	return found


async def create(
	forum: discord.ForumChannel, title: str, text: str, tag: str, files: Sequence[tuple[str, bytes]],
) -> discord.channel.ThreadWithMessage:
	attached = [discord.File(BytesIO(data), filename=name) for name, data in files]
	return await forum.create_thread(name=title, content=text, files=attached, applied_tags=chosen(forum, tag))

