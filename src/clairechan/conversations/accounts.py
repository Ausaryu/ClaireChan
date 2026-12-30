""" The accounts her conversations run on, and the one a turn goes to: another one once an account nears its plan's limits. """
# Imports
import logging
import time
from dataclasses import dataclass, field
from itertools import chain
from pathlib import Path

import msgspec

from clairechan.claude_code import EFFORTS, MODELS, environment, is_claude, transcripts
from clairechan.claude_code.swap import Slot
from clairechan.conversations.account import Account, AccountsFile, Login, path_of
from clairechan.conversations.logins import accounts_of, login_of
from clairechan.conversations.rotation import Reading, Rotation, Seat, moved
from clairechan.paths import APP_DATA

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
FILE: Path = APP_DATA / "accounts.toml"
""" One `[[account]]` table per account, with its `name`, its `engine` (`claude` by default or `codex`), the `config` folder
it is logged in from and its `token_file`. Absent, the default account alone. """
SLOTS: str = "slots.json"
""" Beside `FILE`, what claude-swap last told of its accounts, for the processes that do not ask it. """
DEFAULT: str = "default"
""" The account Claude Code uses without `CLAUDE_CONFIG_DIR`. """
NEARLY_FULL: float = 0.9
""" From which share of a window its reset may be the one a refused account waits for. """
PLAN_WINDOWS: tuple[str, ...] = ("five_hour", "seven_day")
""" The windows the rotation goes by, the limits of a single model left out. """
REST_S: float = 3600.0
""" How long an account that hit its limits is left aside, since the limit's reset time is not always known. """
ENGINES: tuple[str, ...] = ("claude", "codex")
""" What can run a conversation. Remote control requires Claude Code. """


# Classes
# The hub sets `preferred`, and what the sessions tell of their limits fills `used` and `resting`
@dataclass
class Pool:
	""" The accounts, what each used of its limits as its sessions last told, and those left aside until a time. """
	accounts: list[Account]
	preferred: str = ""
	""" The account the hub picked for new conversations, which still leave it once it nears its limits. Empty for the first. """
	used: dict[str, dict[str, tuple[float, float]]] = field(default_factory=dict[str, dict[str, tuple[float, float]]])
	""" How full each window of each account's limits is, from 0 to 1, and when it resets, in Unix seconds, by the account's name. """
	read_at: dict[str, float] = field(default_factory=dict[str, float])
	failures: dict[str, int] = field(default_factory=dict[str, int])
	""" How many readings of each account's limits failed in a row. """
	rotation: Rotation = field(default_factory=Rotation)
	seat: Seat = field(default_factory=Seat)
	""" The Claude account a runner's turns go to. """
	codex_seat: Seat = field(default_factory=Seat)
	""" The ChatGPT one, moved by the same rules. """
	swaps: bool = False
	""" Whether claude-swap holds the Claude accounts of the machine, as on a runner. """
	unlisted: bool = False
	""" Whether it has yet to list them, as a runner starts: the seat waits, as its account is not known yet. """
	terminals: list[Slot] = field(default_factory=list[Slot])
	""" Those it holds, as it last listed them. """
	resting: dict[str, float] = field(default_factory=dict[str, float])
	""" Until when, in Unix seconds, each account that hit its limits is left aside. """
	refused: dict[str, str] = field(default_factory=dict[str, str])
	""" The last account that refused a turn of each conversation, by its id, until the user picks one again. """

	@classmethod
	def held(cls, file: Path = FILE) -> Pool:
		""" The accounts as the process that follows claude-swap last knew them. """
		pool, kept = cls.load(file), file.with_name(SLOTS)
		if kept.exists():
			pool.hold(msgspec.json.decode(kept.read_bytes(), type=list[Slot]))
		return pool

	@classmethod
	def load(cls, file: Path = FILE) -> Pool:
		""" The accounts of the file, or the default one alone. A file that cannot be read, or an account without a name,
		is logged and left out. """
		if not file.exists():
			return cls([Account(DEFAULT)])
		try:
			entries = msgspec.toml.decode(file.read_bytes(), type=AccountsFile).account
		except (OSError, msgspec.DecodeError) as error:
			LOG.error("Cannot read %s, the default account alone is used: %s", file, error)
			return cls([Account(DEFAULT)])
		for entry in entries:
			if not entry.name:
				LOG.warning("An account of %s has no name, left out: %s", file, entry)

		accounts = [
			Account(
				entry.name, path_of(entry.config), path_of(entry.token_file), entry.engine, entry.reviewer,
				entry.effort if entry.effort in EFFORTS else "",
			)
			for entry in entries if entry.name
		]
		return cls(accounts or [Account(DEFAULT)])

	def share_config(self) -> Pool:
		""" Has each account share the user's config (`Account.share_config`), and returns the pool. """
		for account in self.accounts:
			account.share_config()
		return self

	def hold(self, slots: list[Slot]) -> bool:
		""" Takes the accounts claude-swap holds, in place of the logins of the same people, and tells whether any changed. """
		held = accounts_of(slots)
		people = {account.login for account in held}
		active = any(slot.active for slot in slots)

		def is_held(account: Account) -> bool:
			signed_in = account.engine == "claude" and not account.token
			return bool(account.login) or (signed_in and (login_of(account) in people or (active and not account.config)))

		kept = [account for account in self.accounts if not is_held(account)]
		# The turns stay with the person they were on, whose account may have another name here
		names = {account.login: account.name for account in held}
		if name := next((names.get(login_of(account)) for account in self.accounts if account.name == self.seat.account), None):
			self.seat = msgspec.structs.replace(self.seat, account=name)
		before, self.accounts[:] = list(self.accounts), [*held, *kept] or [Account(DEFAULT)]
		told, self.terminals = self.terminals, slots
		return before != self.accounts or [slot.plan for slot in told] != [slot.plan for slot in slots]

	def find(self, name: str) -> Account:
		""" The account called `name`, or the first one when there is none of that name any more. """
		return next((account for account in self.accounts if account.name == name), self.accounts[0])

	@property
	def catalogs(self) -> dict[str, list[str]]:
		""" An empty catalog still identifies a Codex account before its first download. """
		return {a.name: a.codex_models for a in self.accounts if a.engine == "codex"}

	@property
	def models(self) -> tuple[str, ...]:
		claude = MODELS if any(a.engine == "claude" for a in self.accounts) else ()
		return tuple(dict.fromkeys(chain(claude, *self.catalogs.values())))

	def for_sister(self, caller: str) -> Account:
		""" Where a sister session starts: on the account the hub picked when it is a Claude one, else on the caller's,
		unless that one nears its limits.

		>>> Pool([Account("pro"), Account("max")], preferred="max").for_sister("pro").name
		'max'
		>>> Pool([Account("pro"), Account("max")]).for_sister("max").name
		'max'
		"""
		claude = [account.name for account in self.accounts if account.engine == "claude"]
		return self.choose(self.preferred if self.preferred in claude else caller, engines=("claude",))

	@property
	def configs(self) -> list[Path | None]:
		""" The folder of each Claude account, the default login's always among them as None. """
		return list(dict.fromkeys([None, *(account.config for account in self.accounts if account.engine == "claude")]))

	@property
	def own_projects(self) -> list[Path]:
		""" The transcript folders of the Claude accounts that have their own, the default login's left out. """
		own = [account for account in self.accounts if account.engine == "claude" and account.config and not account.login]
		return list(dict.fromkeys(account.projects for account in own))

	def holder_of(self, session: str) -> Account:
		""" The Claude account whose folder holds the transcript of the session, the default login when none has it. """
		own = (account for account in self.accounts if account.engine == "claude" and account.config and not account.login)
		return next((account for account in own if transcripts.sessions(session, account.projects)), Account(DEFAULT))

	def environment_of(self, session: str) -> dict[str, str]:
		""" The environment of a `claude` that resumes the session, on the account that holds it. """
		held = self.holder_of(session)
		return environment(held.config, held.token)

	def transcripts(self, session: str) -> list[Path]:
		""" The transcripts of a session on whichever Claude account ran it, the default login among them. """
		return [path for folder in (None, *self.own_projects) for path in transcripts.sessions(session, folder)]

	def pick(self, name: str, conversation: str) -> None:
		""" Forgets what was told of the limits of the account the user picks for a conversation, which may have reset since. """
		self.used.pop(name, None)
		self.resting.pop(name, None)
		self.refused.pop(conversation, None)

	def for_model(self, current: str, model: str, picked: str = "") -> Account:
		""" An explicit model selects its engine, keeping the account the user `picked` however full it is,
		else the current one while it has room. """
		held = next((account for account in self.accounts if account.name == picked), None)
		account = held or self.find(current)
		engine = ("claude" if is_claude(model) else "codex") if model else account.engine
		if account.engine == engine and (held or engine == "codex"):
			return account
		if not any(entry.engine == engine for entry in self.accounts):
			raise ValueError(f"No {engine} account is available")
		return self.choose(current, engines=(engine,))

	def update(self, name: str, used: dict[str, float], resets: dict[str, int], *, allowed: bool, at: float = 0.0) -> None:
		""" Records what a session of the account told of its limits, by window. """
		self.used[name] = {window: (share, resets.get(window, float("inf"))) for window, share in used.items()}
		self.read_at[name], self.failures[name] = at or time.time(), 0
		if not allowed:
			self.exhaust(name)

	def exhaust(self, name: str, conversation: str = "", reset: int = 0) -> None:
		""" Leaves the account aside until its limits reset, for `REST_S` at most: it is at them, or refused a turn of the
		`conversation` when one is given. `reset` is what the refusal told of it, 0 to go by the windows nearly full. """
		now = time.time()
		ends = [reset] if reset else [end for share, end in self.used.get(name, {}).values() if share > NEARLY_FULL]
		self.resting[name] = min([now + REST_S, *(end for end in ends if end > now)])
		if conversation:
			self.refused[conversation] = name

	def room(self, name: str) -> float:
		""" What is left of the account's fullest window, 0 while it rests. A window counts until it resets. """
		windows = [(1.0, self.resting.get(name, 0.0)), *self.used.get(name, {}).values()]
		return 1.0 - max((share for share, end in windows if end > time.time()), default=0.0)

	def prefer(self, account: str, *, picked: bool) -> None:
		""" Takes the account the hub keeps for new conversations, as the one in use when the user just `picked` it or did while
		this machine was away. """
		self.preferred = account
		if not picked and account == self.seat.preferred:
			return
		if account in self.catalogs:
			self.codex_seat = Seat(account, by_hand=True, moved_at=self.codex_seat.moved_at)
		held = account if self.find(account).engine == "claude" and account else self.seat.account
		self.seat = Seat(held, account, by_hand=True, moved_at=self.seat.moved_at)

	def rotate(self) -> bool:
		""" Moves the seats to another Claude and another ChatGPT account when the rotation says so, and tells whether it did.
		The first seat given is no move. """
		names, twin = self.rotating()
		codex, self.codex_seat = self.turned(self.codex_seat, list(self.catalogs), {})
		if self.unlisted:
			return codex
		claude, self.seat = self.turned(self.seat, names, twin)
		return claude or codex

	def turned(self, seat: Seat, names: list[str], twin: dict[str, str]) -> tuple[bool, Seat]:
		""" Whether a seat leaves its account for another of `names`, and what it is then. """
		if not names:
			return False, seat
		if seat.account not in names:
			account = next((name for name in (twin.get(seat.account), self.preferred) if name in names), names[0])
			seat = Seat(account, seat.preferred)
		now = time.time()
		after = moved({name: self.reading(name, now) for name in names}, seat, self.rotation, now) if self.rotation.on else seat
		return after.account != seat.account, after

	def rotating(self) -> tuple[list[str], dict[str, str]]:
		""" The Claude accounts the seat goes to, and for the machine's own login, left out when another account is signed in as
		it, that account: a move between both would gain nothing, and claude-swap may change it. """
		claude = [account for account in self.accounts if account.engine == "claude"]
		by_login = {login: account.name for account in claude if account.config and (login := login_of(account)) != Login()}
		twin = {account.name: by_login[login] for account in claude if not account.config and (login := login_of(account)) in by_login}
		return [account.name for account in claude if account.name not in twin], twin

	def reading(self, name: str, now: float) -> Reading:
		windows = {window: (share * 100, end) for window, (share, end) in self.used.get(name, {}).items() if window in PLAN_WINDOWS}
		if (end := self.resting.get(name, 0.0)) > now:
			windows["resting"] = (100.0, end)
		account = self.find(name)
		silent = account.token is not None and account.config is None
		return Reading(windows, self.read_at.get(name, 0.0), self.failures.get(name, 0), silent=silent)

	def seated(self, name: str) -> str:
		""" The account in use of the engine of `name` when the rotation is on, else `name`. """
		seat = self.seat if self.find(name).engine == "claude" else self.codex_seat
		return seat.account if self.rotation.on and seat.account else name

	def choose(self, current: str, engines: tuple[str, ...] = ENGINES) -> Account:
		""" Where the next turn on `current` goes, of `engines`: there with room left, else its engine's roomiest, else the roomiest.

		>>> pool = Pool([Account("perso"), Account("codex", engine="codex"), Account("pro")])
		>>> pool.update("perso", {"five_hour": 0.95, "seven_day": 0.2}, {"five_hour": 1_000_000_000}, allowed=True)
		>>> pool.choose("perso").name
		'perso'
		>>> pool.update("perso", {"five_hour": 0.95}, {}, allowed=True)
		>>> pool.choose("perso").name, pool.choose("perso", engines=("codex",)).name
		('pro', 'codex')
		>>> pool.exhaust("pro")
		>>> pool.choose("perso").name, pool.choose("perso", engines=("claude",)).name
		('codex', 'perso')
		>>> Pool([Account("codex", engine="codex")]).choose("codex", engines=("claude",)).name
		'default'
		"""
		# Without an account of these engines, Claude Code's own login, never another engine's folder
		candidates = [account for account in self.accounts if account.engine in engines] or [Account(DEFAULT)]
		own = next((account for account in candidates if account.name == current), None)
		line = self.rotation.at / 100 if self.rotation.on else 1.0
		# The account in use past the line had no better one to go to
		if own and self.room(own.name) > (0.0 if own.name == self.seat.account else 1.0 - line):
			return own
		engine = own.engine if own else self.find(current).engine
		roomy = [account for account in candidates if self.room(account.name) > 1.0 - line]
		if same := [account for account in roomy if account.engine == engine]:
			return max(same, key=lambda account: self.room(account.name))
		best = max(candidates, key=lambda account: self.room(account.name))
		return best if not own or self.room(best.name) > self.room(own.name) else own

