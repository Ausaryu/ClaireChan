""" What her bot saw on Discord, kept on the PC: the channels, their messages, whom she may write to and when she last wrote.

A message Discord deletes leaves the history. A private conversation is kept only while its user is an allowed recipient.
"""
# Imports
import sqlite3
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from threading import Condition

import msgspec

from clairechan.paths import APP_DATA
from clairechan.phrases import folded

# Constants
FOLDER: Path = APP_DATA / "discord"
FILE: Path = FOLDER / "history.db"
DM: str = "dm"
""" The `kind` of a private conversation, whose `parent` is the id of the user it is with. """
SENDS: int = 10
SENDS_WINDOW_S: float = 600.0
""" She sends at most `SENDS` messages in this many seconds, whatever becomes of them. """
VERSION: int = 2
""" `PRAGMA user_version` of `SCHEMA`. """
SCHEMA: str = f"""
CREATE TABLE channels (
	id INTEGER PRIMARY KEY, guild TEXT NOT NULL, guild_id INTEGER NOT NULL, name TEXT NOT NULL, kind TEXT NOT NULL,
	parent INTEGER NOT NULL, newest INTEGER NOT NULL DEFAULT 0, oldest INTEGER NOT NULL DEFAULT 0, complete INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE messages (
	id INTEGER PRIMARY KEY, channel INTEGER NOT NULL REFERENCES channels ON DELETE CASCADE, author INTEGER NOT NULL,
	name TEXT NOT NULL, bot INTEGER NOT NULL, text TEXT NOT NULL, edited REAL NOT NULL, reply_to INTEGER NOT NULL,
	attachments TEXT NOT NULL, folded TEXT NOT NULL
);
CREATE INDEX messages_of_channel ON messages (channel, id);
CREATE INDEX messages_of_author ON messages (author, id);
CREATE TABLE recipients (id INTEGER PRIMARY KEY, name TEXT NOT NULL, trusted INTEGER NOT NULL DEFAULT 0);
CREATE TABLE sends (at REAL NOT NULL);
PRAGMA user_version = {VERSION};
"""
TRUSTED: str = """
BEGIN;
ALTER TABLE recipients ADD COLUMN trusted INTEGER NOT NULL DEFAULT 0;
PRAGMA user_version = 2;
COMMIT;
"""
""" What brings a database of the first version to the second. """
MESSAGE: str = "id, channel, author, name, bot, text, edited, reply_to, attachments"
CHANNEL: str = "id, guild, guild_id, name, kind, parent, newest, oldest, complete"


# Classes
class Attached(msgspec.Struct, frozen=True):
	""" A file of a message, whose link expires within a day, so that only its description is kept. """
	id: int
	name: str
	size: int
	type: str


@dataclass(frozen=True)
class Message:
	id: int
	channel: int
	author: int
	name: str
	bot: bool
	text: str
	edited: float = 0.0
	""" Seconds since the epoch, 0 for a message never edited. """
	reply_to: int = 0
	attachments: tuple[Attached, ...] = ()


@dataclass(frozen=True)
class Channel:
	id: int
	guild: str
	guild_id: int
	""" 0 for a private conversation. """
	name: str
	kind: str
	""" Discord's name for its type, such as `text`, `voice` or `public_thread`, or `DM`. """
	parent: int
	""" The channel a thread belongs to, the user of a private conversation, 0 for any other. """
	newest: int = 0
	""" Every message is kept from `oldest` to this one, 0 before the first is read. """
	oldest: int = 0
	complete: bool = False
	""" Whether `oldest` is the first message of the channel. """


@dataclass(frozen=True)
class Recipient:
	id: int
	name: str
	trusted: bool = False
	""" Whether what the user asks to send them goes without another question. """


class History:
	""" The database, which hides its lock: the bot's thread writes it while the tools' threads read it. """

	def __init__(self, path: Path | str) -> None:
		self.changed = Condition()
		""" Its lock, notified whenever messages are kept. """
		self.db = sqlite3.connect(path, check_same_thread=False)
		self.db.execute("PRAGMA journal_mode = WAL")
		self.db.execute("PRAGMA foreign_keys = ON")
		match self.db.execute("PRAGMA user_version").fetchone()[0]:
			case 0:
				self.db.executescript(SCHEMA)
			case 1:
				self.db.executescript(TRUSTED)
			case _:
				pass

	def close(self) -> None:
		with self.changed:
			self.db.close()

	def know(self, channel: Channel) -> None:
		""" Records a channel or its new name, how far it was read staying as it was. A private conversation is only recorded with
		an allowed recipient. """
		with self.changed, self.db:
			self.db.execute(
				"INSERT INTO channels (id, guild, guild_id, name, kind, parent) SELECT ?1, ?2, ?3, ?4, ?5, ?6 "
				f"WHERE ?5 != '{DM}' OR EXISTS (SELECT 1 FROM recipients WHERE id = ?6) ON CONFLICT (id) "
				"DO UPDATE SET guild = excluded.guild, name = excluded.name, kind = excluded.kind, parent = excluded.parent",
				(channel.id, channel.guild, channel.guild_id, channel.name, channel.kind, channel.parent),
			)

	def rename_guild(self, guild: int, name: str) -> None:
		with self.changed, self.db:
			self.db.execute("UPDATE channels SET guild = ? WHERE guild_id = ?", (name, guild))

	def keep(self, messages: Iterable[Message]) -> None:
		""" Records messages, never putting an older version of one over a newer. Those of an unknown channel are dropped,
		as is then a private conversation with anyone but an allowed recipient. """
		rows = [
			(
				message.id, message.channel, message.author, message.name, message.bot, message.text, message.edited, message.reply_to,
				msgspec.json.encode(message.attachments).decode(),
				folded(" ".join([message.text, *(attached.name for attached in message.attachments)])),
			) for message in messages
		]
		with self.changed:
			with self.db:
				self.db.executemany(
					f"INSERT INTO messages ({MESSAGE}, folded) SELECT ?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10 "
					"WHERE EXISTS (SELECT 1 FROM channels WHERE id = ?2) ON CONFLICT (id) DO UPDATE SET "
					"name = excluded.name, text = excluded.text, edited = excluded.edited, attachments = excluded.attachments, "
					"folded = excluded.folded WHERE excluded.edited >= messages.edited",
					rows,
				)
			self.changed.notify_all()

	def read_to(self, channel: int, *, newest: int = 0, oldest: int = 0, complete: bool = False) -> None:
		""" Widens what is known to be whole in a channel, up to `newest` or down to `oldest`. """
		with self.changed, self.db:
			self.db.execute(
				"UPDATE channels SET newest = max(newest, ?), complete = complete OR ?, "
				"oldest = CASE WHEN ? = 0 THEN oldest WHEN oldest = 0 THEN ? ELSE min(oldest, ?) END WHERE id = ?",
				(newest, complete, oldest, oldest, oldest, channel),
			)

	def forget(self, messages: Iterable[int]) -> None:
		with self.changed, self.db:
			self.db.executemany("DELETE FROM messages WHERE id = ?", [(message,) for message in messages])

	def forget_missing(self, channel: int, first: int, last: int, present: Iterable[int]) -> None:
		""" Drops the messages kept from `first` to `last` that Discord does not list any more. """
		with self.changed:
			rows = self.db.execute(
				"SELECT id FROM messages WHERE channel = ? AND id BETWEEN ? AND ?", (channel, first, last),
			).fetchall()
		self.forget({row[0] for row in rows} - set(present))

	def forget_channel(self, channel: int) -> None:
		""" Drops a channel with its threads and all their messages. """
		with self.changed, self.db:
			self.db.execute("DELETE FROM channels WHERE id = ? OR (parent = ? AND kind != ?)", (channel, channel, DM))

	def channel(self, channel: int) -> Channel | None:
		return next(iter(self.channels_where("id = ?", channel)), None)

	def channels(self, parent: int = 0) -> list[Channel]:
		""" The channels of the servers, or the threads of the channel `parent`. """
		return self.channels_where("guild_id != 0 AND parent = ?", parent)

	def threads(self, guild: int) -> list[Channel]:
		return self.channels_where("guild_id = ? AND parent != 0", guild)

	def dm(self, user: int) -> Channel | None:
		return next(iter(self.channels_where(f"kind = '{DM}' AND parent = ?", user)), None)

	def channels_where(self, condition: str, *values: int) -> list[Channel]:
		with self.changed:
			rows = self.db.execute(f"SELECT {CHANNEL} FROM channels WHERE {condition} ORDER BY guild, name, id", values).fetchall()
		return [Channel(*row[:-1], complete=bool(row[-1])) for row in rows]

	def message(self, message: int) -> Message | None:
		return next(iter(self.messages_where("id = ?", [message], 1)), None)

	def latest(self, channel: int, count: int, before: int = 0) -> list[Message]:
		""" The last messages of a channel, or the last ones before the message `before`, oldest first. """
		return self.messages_where("channel = ? AND (? = 0 OR id < ?)", [channel, before, before], count)

	def following(self, channel: int, after: int, count: int) -> list[Message]:
		""" The first messages of a channel after the message `after`, oldest first. """
		return self.messages_where(
			"id IN (SELECT id FROM messages WHERE channel = ? AND id > ? ORDER BY id LIMIT ?)", [channel, after, count], count,
		)

	def written_by(self, author: int, channel: int, after: int, count: int) -> list[Message]:
		""" The last messages someone wrote in a channel after the message `after`, oldest first. """
		return self.messages_where("author = ? AND channel = ? AND id > ?", [author, channel, after], count)

	def search(self, words: str, author: str, channel: int, before: int, count: int) -> list[Message]:
		""" The last messages holding `words`, whatever their case and accents, oldest first.

		Args:
			author:  The id of who wrote them, or a part of their name, anyone when empty.
			channel: Where, 0 for everywhere.
		"""
		return self.messages_where(
			"instr(folded, ?) > 0 AND (? = '' OR author = ? OR instr(lower(name), lower(?)) > 0) "
			"AND (? = 0 OR channel = ?) AND (? = 0 OR id < ?)",
			[folded(words), author, author, author, channel, channel, before, before], count,
		)

	def messages_where(self, condition: str, values: Sequence[int | str], count: int) -> list[Message]:
		query = f"SELECT {MESSAGE} FROM messages WHERE {condition} ORDER BY id DESC LIMIT ?"
		with self.changed:
			rows = self.db.execute(query, [*values, count]).fetchall()
		return [
			Message(
				id=row[0], channel=row[1], author=row[2], name=row[3], bot=bool(row[4]), text=row[5], edited=row[6], reply_to=row[7],
				attachments=msgspec.json.decode(row[8], type=tuple[Attached, ...]),
			) for row in reversed(rows)
		]

	def replies(self, user: int, after: int, wait_s: float) -> list[Message]:
		""" What a recipient wrote in private after the message `after`, waiting for a first one at most `wait_s`. """
		def written() -> list[Message]:
			with self.changed:
				rows = self.db.execute(
					"SELECT messages.id FROM messages JOIN channels ON channels.id = channel "
					"WHERE kind = ? AND parent = ? AND author = ? AND messages.id > ? ORDER BY messages.id", (DM, user, user, after),
				).fetchall()
			return [message for row in rows if (message := self.message(row[0]))]

		with self.changed:
			self.changed.wait_for(written, wait_s)
			return written()

	def recipients(self) -> list[Recipient]:
		with self.changed:
			rows = self.db.execute("SELECT id, name, trusted FROM recipients ORDER BY name").fetchall()
		return [Recipient(row[0], row[1], trusted=bool(row[2])) for row in rows]

	def recipient(self, user: int) -> Recipient | None:
		return next((recipient for recipient in self.recipients() if recipient.id == user), None)

	def allow(self, recipient: Recipient) -> None:
		""" Adds a recipient, never a trusted one, or records the new name of one, as trusted as they were. """
		with self.changed, self.db:
			self.db.execute(
				"INSERT INTO recipients (id, name) VALUES (?, ?) ON CONFLICT (id) DO UPDATE SET name = excluded.name",
				(recipient.id, recipient.name),
			)

	def trust(self, user: int, *, trusted: bool) -> None:
		with self.changed, self.db:
			self.db.execute("UPDATE recipients SET trusted = ? WHERE id = ?", (trusted, user))

	def disallow(self, user: int) -> None:
		""" Takes a user off the recipients, with the private conversation kept with them. """
		with self.changed, self.db:
			self.db.execute("DELETE FROM recipients WHERE id = ?", (user,))
			self.db.execute("DELETE FROM channels WHERE kind = ? AND parent = ?", (DM, user))

	def take_send(self) -> float:
		""" Counts one message about to be sent, and returns 0, or how many seconds are left before another may be. """
		now = time.time()
		with self.changed, self.db:
			self.db.execute("DELETE FROM sends WHERE at <= ? OR at > ?", (now - SENDS_WINDOW_S, now))
			sent = [row[0] for row in self.db.execute("SELECT at FROM sends ORDER BY at").fetchall()]
			if len(sent) >= SENDS:
				return sent[0] + SENDS_WINDOW_S - now
			self.db.execute("INSERT INTO sends VALUES (?)", (now,))
		return 0.0

