""" How far she is in each post, kept across a restart: what she read, what its conversation was given and whom its reply answers. """
# Imports
import time
from pathlib import Path

import msgspec
import stouputils as stp

from clairechan.paths import APP_DATA

# Constants
FILE: Path = APP_DATA / "discord" / "posts.json"
HOUR_S: float = 3600.0


# Classes
class Post(msgspec.Struct, frozen=True):
	read: int = 0
	""" The last message she read, answered or not. """
	turns: int = 0
	""" Her turns since a human last wrote. """
	given: int = 0
	""" The last message its conversation was given among those of everyone. """
	asked: int = 0
	""" The message the next reply of its conversation answers, 0 before the first one. """
	closing: bool = False
	""" Whether a human asked for that reply, which may then close the post. """


class Kept(msgspec.Struct, frozen=True):
	posts: dict[int, Post] = {}
	replies: dict[int, list[float]] = {}
	""" When she answered in each server in the last hour. """


class Posts:
	""" What the file holds, which the loop of the bot alone touches. """

	def __init__(self) -> None:
		self.kept = msgspec.json.decode(FILE.read_bytes(), type=Kept) if FILE.exists() else Kept()

	def post(self, post: int) -> Post:
		return self.kept.posts.get(post, Post())

	def keep(self, number: int, post: Post) -> None:
		self.kept.posts[number] = post
		self.write()

	def wait_s(self, guild: int, hourly: int) -> float:
		""" How long before she may answer in a server again, 0 for now. """
		recent = [at for at in self.kept.replies.get(guild, []) if at > time.time() - HOUR_S]
		return recent[-hourly] + HOUR_S - time.time() if len(recent) >= hourly else 0.0

	def count(self, guild: int) -> float:
		""" Counts a reply before it is written, so that two posts do not take the same place, and returns what `uncount` takes. """
		now = time.time()
		self.kept.replies[guild] = [*(at for at in self.kept.replies.get(guild, []) if at > now - HOUR_S), now]
		self.write()
		return now

	def uncount(self, guild: int, reply: float) -> None:
		self.kept.replies[guild] = [at for at in self.kept.replies[guild] if at != reply]
		self.write()

	def write(self) -> None:
		stp.json_dump(msgspec.to_builtins(self.kept, str_keys=True), FILE)

