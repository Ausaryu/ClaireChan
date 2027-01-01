""" What the user chose for the Discord bot of the hub, kept in a file beside its database: where the bot runs, who may talk to
Claire, what they noted of each person, and the conversation each channel is plugged to. """
# Imports
from pathlib import Path

import msgspec
import stouputils as stp

# Constants
NICKNAME_CHARS: int = 32
NOTE_CHARS: int = 1000
KEPT_OUT: str = (
	"The user does not let you talk to this person, by their allowlist or their blocklist: only they change it, on the Discord page."
)


# Classes
class Person(msgspec.Struct):
	""" Someone who wrote to the bot in private, or whom the user added or noted something of. """
	name: str
	username: str
	nickname: str = ""
	""" What the user calls them, shown in the place of their name. """
	note: str = ""
	""" What Claire is told of them with each of their messages. """
	allowed: bool = False
	""" Whether they are on the allowlist, which counts only while it is on. """
	blocked: bool = False
	""" Whether they are on the blocklist: nothing they write reaches Claire, nor is kept when it is private. """
	kept: bool = False
	""" Whether the user put them in the address book, where a nickname, a note or the allowlist puts them too. """
	bot: bool = False
	""" Whether they are a bot, which the two lists hold for too, and which no bot writes to in private. """
	answered: int = 0
	""" The last message of theirs the user ignored, as a request of someone who is not on the allowlist. """

	@property
	def shown(self) -> str:
		return self.nickname or self.name


class Plug(msgspec.Struct):
	""" A channel Claire hears, a forum standing for all its posts. """
	since: int
	""" The id from which its messages count, as those before were not for her. """
	everyone: bool = False
	""" Whether all its members may talk to her, the allowlist being on. """


class Settings(msgspec.Struct):
	server: bool = False
	""" Whether the bot runs beside the hub, instead of on the PC. """
	allowlist: bool = False
	""" Whether only the people on the list may talk to Claire, and be written to by her. """
	guarded: bool = True
	""" Whether what the people of the allowlist write has the user asked before nearly all it makes Claire do, as for anyone else. """
	since: int = 0
	""" The id from which private messages count, set as the bot is first turned on here. """
	people: dict[str, Person] = {}
	plugs: dict[str, Plug] = {}
	links: dict[str, str] = {}
	""" The conversation each channel, thread or private conversation is given to, by the id of the channel. """
	given: dict[str, int] = {}
	""" The last message of each channel that was looked at. """
	unread: dict[str, int] = {}
	""" How many private messages wait for the user, by channel, where no conversation takes them. """

	def may_talk(self, user: int) -> bool:
		""" Whether Claire hears someone, and may write to them in private. """
		person = self.people.get(str(user))
		return not self.blocks(user) and (not self.allowlist or bool(person and person.allowed))

	def trusts(self, user: int) -> bool:
		""" Whether the user is asked nothing more for what someone writes than for their own words. """
		person = self.people.get(str(user))
		return not self.guarded and self.allowlist and bool(person and person.allowed and not person.blocked and not person.bot)

	def blocks(self, user: int) -> bool:
		""" Whether someone is on the blocklist, which holds with the allowlist on or off, and where everyone may talk to her. """
		return bool((person := self.people.get(str(user))) and person.blocked)

	def shown(self, user: int, name: str) -> str:
		person = self.people.get(str(user))
		return person.nickname if person and person.nickname else name


class Kept:
	""" The settings and their file, written at each change. """

	def __init__(self, folder: Path) -> None:
		self.folder = folder
		self.file = folder / "settings.json"
		self.now = msgspec.json.decode(self.file.read_bytes(), type=Settings) if self.file.exists() else Settings()

	def save(self) -> None:
		with stp.super_open(self.file, "w") as file:
			file.write(msgspec.json.format(msgspec.json.encode(self.now), indent=1).decode())


# Functions
def cleaned(text: str, most: int) -> str:
	""" What the user typed, at most so long.

	Raises:
		ValueError: It is longer.
	"""
	text = text.strip()
	if len(text) > most:
		raise ValueError(f"At most {most} characters.")
	return text

