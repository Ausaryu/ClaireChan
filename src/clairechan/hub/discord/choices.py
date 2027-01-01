""" What the user does on the Discord page beyond reading: the settings behind its gear, and what they write, with the bot of the hub.

Claire has no tool for who is on the allowlist, who is blocked, where the bot runs nor whether
the user is asked first: a message she read could ask for it.
"""
# Imports
import base64
import binascii
from typing import TYPE_CHECKING, Annotated, Literal

import msgspec

from clairechan.discord_bot import pages
from clairechan.discord_bot.refusals import RefusedError
from clairechan.hub.discord.service import token
from clairechan.hub.discord.settings import NICKNAME_CHARS, NOTE_CHARS, Person, cleaned
from clairechan.hub_protocol.discord import Said

if TYPE_CHECKING:
	from clairechan.hub.discord.service import DiscordService

# Constants
Id = Annotated[str, msgspec.Meta(pattern="^[0-9]{1,18}$|^[1-8][0-9]{18}$")]
""" An id of Discord, which the page has as text. """
NAME_CHARS: int = 2
""" The shortest part of a name looked for. """
FILES: int = 10
FILES_BYTES: int = 8 * 1024 * 1024
""" The most the files of a message weigh together, under the limit of a server without boosts. """


# Classes
class Known(msgspec.Struct, frozen=True):
	""" A person as the page shows them. """
	id: str
	name: str
	username: str
	nickname: str
	note: str
	allowed: bool
	blocked: bool
	kept: bool
	bot: bool
	room: str = ""
	""" Their private conversation, empty without one. """


class Request(msgspec.Struct, frozen=True):
	person: Known
	messages: list[Said]


class Found(msgspec.Struct, frozen=True):
	id: str
	name: str
	username: str
	bot: bool


class State(msgspec.Struct, frozen=True):
	""" All the page needs beside the messages. """
	where: Literal["pc", "server"]
	me: str
	""" The id of the bot, empty until it is connected. """
	online: bool
	trouble: str
	allowlist: bool
	guarded: bool
	people: list[Known]
	requests: list[Request]
	plugs: dict[str, bool]
	""" The channels plugged to Claire, and whether everyone there may talk to her. """
	links: dict[str, str]
	unread: dict[str, int]
	readonly: list[str]
	""" The channels the bot may not write in. """


class Attachment(msgspec.Struct, frozen=True):
	name: str
	data: str
	""" Its content in base64. """


class Where(msgspec.Struct, frozen=True, tag="where"):
	server: bool


class Allowlist(msgspec.Struct, frozen=True, tag="allowlist"):
	on: bool


class Guarded(msgspec.Struct, frozen=True, tag="guarded"):
	""" Has the user asked before what the people of the allowlist make Claire do, or no more. """
	on: bool


class Allow(msgspec.Struct, frozen=True, tag="allow"):
	user: Id
	on: bool = True


class Block(msgspec.Struct, frozen=True, tag="block"):
	user: Id
	on: bool = True


class Keep(msgspec.Struct, frozen=True, tag="keep"):
	""" Puts someone in the address book, or takes them off it with their nickname and their note. """
	user: Id
	on: bool = True


class Ignore(msgspec.Struct, frozen=True, tag="ignore"):
	""" Drops the request of someone, who may make another. """
	user: Id


class Describe(msgspec.Struct, frozen=True, tag="describe"):
	""" The nickname and the note of someone, each left as it is when absent. """
	user: Id
	nickname: str | None = None
	note: str | None = None


class Send(msgspec.Struct, frozen=True, tag="send"):
	room: Id
	text: str = ""
	files: list[Attachment] = []
	reply_to: Id = "0"


class Open(msgspec.Struct, frozen=True, tag="open"):
	""" Opens the private conversation with someone. """
	user: Id


class Entrust(msgspec.Struct, frozen=True, tag="entrust"):
	""" Gives a channel or a private conversation to a new conversation of Claire. """
	room: Id


class Attach(msgspec.Struct, frozen=True, tag="attach"):
	""" Gives a channel, a forum or a private conversation to a conversation the user already has. """
	room: Id
	conversation: str


class PlugIn(msgspec.Struct, frozen=True, tag="plug"):
	""" Has Claire hear a channel, or no more. """
	room: Id
	on: bool = True
	everyone: bool | None = None


class Read(msgspec.Struct, frozen=True, tag="read"):
	room: Id


type Choice = (
	Where | Allowlist | Guarded | Allow | Block | Keep | Ignore | Describe | Send | Open | Entrust | Attach | PlugIn | Read
)


class Chosen(msgspec.Struct, frozen=True):
	""" The body of a request of the page. """
	choice: Choice


class Done(msgspec.Struct, frozen=True):
	room: str = ""
	""" The channel to show next, if any. """
	conversation: str = ""


# Functions
def state(service: DiscordService) -> State:
	settings, bot, history = service.kept.now, service.bot, service.history
	private = {room.parent: str(room.id) for room in history.channels_where("kind = 'dm'")} if history else {}
	people = [known(user, person, private) for user, person in settings.people.items()]
	return State(
		where="server" if settings.server else "pc", me=str(bot.user.id) if bot and bot.user else "", online=bool(bot and bot.online),
		trouble=service.trouble if settings.server else "" if token(service.kept) else "token", allowlist=settings.allowlist,
		guarded=settings.guarded, people=sorted(people, key=lambda each: (each.nickname or each.name).casefold()),
		requests=[
			Request(known(user, settings.people[user], private), [pages.said(service.seen(), each) for each in asked])
			for room, asked in service.hearing.requests() if (user := str(room.parent)) in settings.people
		],
		plugs={room: plug.everyone for room, plug in settings.plugs.items()}, links=settings.links, unread=settings.unread,
		readonly=[str(room.id) for room in history.channels_where("1") if not bot.writable(room)] if history and bot else [],
	)


def found(service: DiscordService, words: str) -> list[Found]:
	""" The people and the bots of the servers of the bot whose name holds `words`, for the user to add one. """
	if len(words.strip()) < NAME_CHARS or not service.bot or not service.bot.online:
		return []
	return [Found(str(each.id), each.display_name, each.name, each.bot) for each in service.bot.find(words)]


def known(user: str, person: Person, private: dict[int, str]) -> Known:
	return Known(
		user, person.name, person.username, person.nickname, person.note, person.allowed, person.blocked, person.kept, person.bot,
		private.get(int(user), ""),
	)


async def make(service: DiscordService, choice: Choice) -> Done:  # one case per choice
	""" Does what the user chose.

	Raises:
		RefusedError: Discord or the settings do not let it.
		ValueError: What they typed is not taken.
	"""
	settings, done = service.kept.now, Done()
	match choice:
		case Where(server=server):
			await service.turn(on=server)
		case Allowlist(on=on):
			settings.allowlist = on
		case Guarded(on=on):
			settings.guarded = on
		case Allow(user=user, on=True):
			await service.allow(int(user))
		case Allow(user=user):
			settings.people[user].allowed = False
		case Block(user=user, on=on):
			if user not in settings.people:
				await service.ask(lambda bot: bot.anyone(int(user)))
			service.block(int(user), blocked=on)
		case Keep(user=user, on=True):
			(await service.ask(lambda bot: bot.person(int(user)))).kept = True
		case Keep(user=user):
			person = settings.people[user]
			person.kept, person.nickname, person.note = False, "", ""
		case Ignore(user=user):
			ignore(service, int(user))
		case Describe():
			await describe(service, choice)
		case Send():
			await service.send(service.room(int(choice.room)), choice.text, attached(choice.files), int(choice.reply_to))
		case Open(user=user) if settings.blocks(int(user)):
			raise RefusedError("This person is blocked.")
		case Open(user=user):
			done = Done(room=str((await service.ask(lambda bot: bot.private(int(user)))).id))
		case Entrust(room=room):
			done = Done(conversation=await service.entrust(service.room(int(room))))
		case Attach(room=room, conversation=conversation):
			await service.attach(service.room(int(room)), conversation)
			done = Done(conversation=conversation)
		case PlugIn(room=room, on=False):
			service.unplug(int(room))
		case PlugIn(room=room, everyone=everyone):
			service.plug(service.room(int(room)), everyone=everyone)
		case Read(room=room):
			settings.unread.pop(room, None)
	service.kept.save()
	await service.changed()
	return done


def ignore(service: DiscordService, user: int) -> None:
	person = service.kept.now.people[str(user)]
	if room := service.seen().dm(user):
		person.answered = max((message.id for message in service.hearing.asked_since(room)), default=person.answered)


async def describe(service: DiscordService, choice: Describe) -> None:
	person = service.kept.now.people.get(choice.user) or await service.ask(lambda bot: bot.person(int(choice.user)))
	if choice.nickname is not None:
		person.nickname = " ".join(cleaned(choice.nickname, NICKNAME_CHARS).split())
	if choice.note is not None:
		person.note = cleaned(choice.note, NOTE_CHARS)


def attached(files: list[Attachment]) -> list[tuple[str, bytes]]:
	try:
		read = [(file.name, base64.b64decode(file.data, validate=True)) for file in files]
	except binascii.Error as error:
		raise RefusedError("A file could not be read.") from error
	if len(read) > FILES or sum(len(data) for _, data in read) > FILES_BYTES:
		raise RefusedError(f"A message has at most {FILES} files, of 8 MB in all.")
	return read

