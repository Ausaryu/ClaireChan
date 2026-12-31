""" Who reads a conversation of Discord, with their status, in the groups Discord shows them in, and what they look like. """
# Imports
from typing import Literal

import discord

from clairechan.discord_bot.history import Channel, Recipient
from clairechan.discord_bot.refusals import RefusedError
from clairechan.hub_protocol.discord import Content, Group, Member, Members
from clairechan.i18n import tr

# Constants
SHOWN: int = 500
""" How many people a list names: its groups still count them all. """
AVATAR_PX: int = 64


# Functions
async def of_channel(client: discord.Client, room: Channel) -> Members:
	""" Who can view a channel of a server, by the role they are shown under, then those online, then the others. """
	groups: dict[tuple[int, Literal["role", "online", "offline", "members"], str], list[Member]] = {}
	for member in await readers(client, room.id):
		told = Member(str(member.id), member.display_name, bot=member.bot, status=status(client, member))
		hoisted = max((role for role in member.roles if role.hoist), default=None)
		if told.status == "offline":
			group = (2, "offline", "")
		elif hoisted:
			# The highest role first, before those without one
			group = (-hoisted.position, "role", hoisted.name)
		else:
			group = (1, "online" if client.intents.presences else "members", "")
		groups.setdefault(group, []).append(told)

	left, shown = SHOWN, list[Group]()
	for (_, kind, name), people in sorted(groups.items()):
		people.sort(key=lambda person: person.name.casefold())
		shown.append(Group(kind, name, len(people), people[:left]))
		left -= len(shown[-1].members)
	return Members(shown)


async def readers(client: discord.Client, room: int) -> list[discord.Member]:
	""" The members who can view a channel, or the channel of a thread, those a private thread took in or who manage it alone.

	Raises:
		RefusedError: The channel is not one of a server any more.
	"""
	found = client.get_channel(room) or await client.fetch_channel(room)
	channel = found.parent if isinstance(found, discord.Thread) else found
	if not isinstance(channel, discord.abc.GuildChannel):
		raise RefusedError(tr("This channel is gone.", "Ce salon n'existe plus."))

	members = [member for member in channel.guild.members if channel.permissions_for(member).view_channel]
	if isinstance(found, discord.Thread) and found.is_private():
		joined = {member.id for member in await found.fetch_members()}
		members = [member for member in members if member.id in joined or channel.permissions_for(member).manage_threads]
	return members


def of_private(client: discord.Client, recipient: Recipient) -> Members:
	""" The bot and the one it writes with, whose status a server they share tells. """
	person = shared(client, recipient.id)
	people = [Member(
		str(recipient.id), person.display_name if person else recipient.name, bot=False,
		status=status(client, person) if person else "offline",
	)]
	if client.user:
		people.append(Member(str(client.user.id), client.user.display_name, bot=True, status="online"))
	return Members([Group("members", "", len(people), people)])


def status(client: discord.Client, member: discord.Member) -> str:
	""" How someone is connected, empty for a bot Discord does not tell it. """
	# Discord does not tell a bot its own
	if client.user and member.id == client.user.id:
		return "online"
	return member.status.name if client.intents.presences else ""


def shared(client: discord.Client, user: int) -> discord.Member | None:
	""" Someone, as a member of the first server they share with the bot. """
	return next(filter(None, (guild.get_member(user) for guild in client.guilds)), None)


async def avatar(client: discord.Client, user: int) -> Content:
	""" The picture of a member of a server, small and still.

	Raises:
		RefusedError: They have none of their own, or share no server with the bot.
	"""
	person = shared(client, user)
	if not person or not person.avatar:
		raise RefusedError(tr("No avatar.", "Pas d'avatar."))
	return Content("image/png", await person.avatar.replace(size=AVATAR_PX, format="png").read())

