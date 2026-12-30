""" The sessions the user runs by hand on this machine, Claude Code's and Codex's, which the hub lists and may go on with. """
# Imports
import asyncio
import logging
import time
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING

from clairechan.claude_code import CONFIG, own_sessions
from clairechan.claude_code.progress import Progress, Prompt, Reply
from clairechan.claude_code.stream import Said
from clairechan.codex import own_sessions as codex_sessions
from clairechan.conversations.account import Account
from clairechan.conversations.registry import title_of
from clairechan.hub_protocol.overview import Doing, OwnSession, OwnSessions, ReadSession, SessionSteps
from clairechan.hub_protocol.sisters import kept, moment_of

if TYPE_CHECKING:
	from clairechan.runner.client import Runner

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.runner")
LOOK_S: float = 3.0
RECENT_S: float = 7 * 86400.0
""" How long a session that ended stays listed. """
MOST: int = 40
""" The most sessions listed, the last used first, after those that run. """
WRITING_S: float = 30.0
""" How recently a Codex session, which tells its state nowhere, was written to for it to count as at work. """
STATES: dict[str, Doing] = {"busy": "busy", "waiting": "waiting"}
STEPS: int = 300
""" The most steps shown of a session. """


# Classes
class Own:
	""" What was last read of them. A single thread at a time calls `scan`. """

	def __init__(self) -> None:
		self.files: dict[str, tuple[Path, Account]] = {}
		""" The transcript of each session listed and the account it goes on with: nothing else is read for a client. """
		self.listed: dict[str, OwnSession] = {}
		self.heads: dict[Path, own_sessions.Past | codex_sessions.Past | None] = {}
		""" The start of each transcript, which does not change once it holds a prompt. """
		self.titles: dict[Path, tuple[float, str]] = {}
		self.told: tuple[object, list[OwnSession]] = (None, [])

	@property
	def open(self) -> set[str]:
		""" The sessions that run in a terminal, which another process must not write to. """
		return {session.id for session in self.listed.values() if session.state != "ended"}

	def scan(self, accounts: Iterable[Account], ours: set[str]) -> list[OwnSession]:
		""" The sessions of these accounts but `ours`, the ones that run first. """
		self.files.clear()
		found: dict[str, OwnSession] = {}
		for account in accounts:
			each = self.claude(account) if account.engine == "claude" else self.codex(account)
			for session, file in each:
				# Accounts that share a folder list the same ones, of which the first that runs it is right
				if session.id not in ours and (session.id not in found or found[session.id].state == "ended" != session.state):
					found[session.id] = session
					self.files[session.id] = (file, account)
		listed = sorted(found.values(), key=lambda session: (session.state == "ended", -session.since))[:MOST]
		self.listed = {session.id: session for session in listed}
		return listed

	def claude(self, account: Account) -> Iterator[tuple[OwnSession, Path]]:
		running = {session.session_id: session for session in own_sessions.opened(account.config or CONFIG)}
		for file, written in recent(account.projects.glob("*/*.jsonl"), running):
			live, head = running.get(file.stem), self.head(file)
			if not isinstance(head, own_sessions.Past) or not (live or head.prompt):
				continue
			title = self.title(file, written) or title_of(head.prompt)
			yield shown(file.stem, live, title, head.cwd, written), file

	def codex(self, account: Account) -> Iterator[tuple[OwnSession, Path]]:
		for file, written in recent(((account.config or Path.home() / ".codex") / "sessions").glob("*/*/*/rollout-*.jsonl")):
			head = self.head(file)
			if isinstance(head, codex_sessions.Past) and head.prompt:
				state: Doing = "busy" if time.time() - written < WRITING_S else "ended"
				yield OwnSession(head.id, title_of(head.prompt), state, written, head.cwd, "codex"), file

	def head(self, file: Path) -> own_sessions.Past | codex_sessions.Past | None:
		if file not in self.heads:
			head = codex_sessions.past(file) if file.name.startswith("rollout-") else own_sessions.past(file)
			if head and not head.prompt:
				return head
			self.heads[file] = head
		return self.heads[file]

	def title(self, file: Path, written: float) -> str:
		if self.titles.get(file, (0.0, ""))[0] != written:
			# Its end may hold none after a long turn: the last one found stays
			self.titles[file] = (written, own_sessions.title(file) or self.titles.get(file, (0.0, ""))[1])
		return self.titles[file][1]

	def read(self, asked: ReadSession) -> SessionSteps:
		""" The last steps of a listed session. """
		if asked.session not in self.files or asked.session not in self.listed:
			return SessionSteps(asked.request, None, "", [], cut=False)
		file, account = self.files[asked.session]
		data = own_sessions.end_of(file, own_sessions.STEPS_BYTES)
		session = self.listed[asked.session]
		events = codex_steps(data) if account.engine == "codex" else claude_steps(own_sessions.rows_of(data), session)
		cut = len(events) > STEPS or len(data) < file.stat().st_size
		return SessionSteps(asked.request, session, account.name, events[-STEPS:], cut=cut)


# Functions
def shown(session: str, live: own_sessions.Open | None, title: str, cwd: str, written: float) -> OwnSession:
	""" A Claude Code session, as the file it keeps tells it while it runs, else as its transcript does. """
	if not live:
		return OwnSession(session, title, "ended", written, cwd)
	return OwnSession(
		session, live.name or title, STATES.get(live.status, "idle"), live.status_updated_at / 1000 or written, live.cwd or cwd,
	)


def recent(files: Iterable[Path], running: Iterable[str] = ()) -> Iterator[tuple[Path, float]]:
	""" The files written lately, and those of the sessions that run, with when each was. """
	since, kept_open = time.time() - RECENT_S, set(running)
	for file in files:
		try:
			written = file.stat().st_mtime
		except OSError:
			continue
		if written > since or file.stem in kept_open:
			yield file, written


def claude_steps(rows: Iterable[dict[str, object]], session: OwnSession) -> list[dict[str, object]]:
	progress, events, at = Progress(), list[dict[str, object]](), 0.0
	for row in rows:
		# The reply a prompt ends was written before that prompt
		before, at = at, moment_of(row, at)
		events += [kept(step, before if isinstance(step, Reply) else at) for step in progress.steps([row])]
	if session.state != "busy":
		events += [kept(step, at) for step in progress.end()]
	return events


def codex_steps(data: bytes) -> list[dict[str, object]]:
	""" The prompts and the texts of a Codex session, the last one before each prompt being its reply. """
	events: list[dict[str, object]] = []
	for role, text, written in codex_sessions.messages(data.splitlines()):
		at = moment_of({"timestamp": written} if written else {}, 0.0)
		if role == "user" and events and events[-1]["kind"] == "said":
			events[-1]["kind"] = "reply"
		events.append(kept(Said(text) if role == "assistant" else Prompt(text), at))
	if events and events[-1]["kind"] == "said":
		events[-1]["kind"] = "reply"
	return events


def held(accounts: Iterable[Account]) -> list[Account]:
	""" The accounts, with Codex's own folder under no name when none of them has it: its sessions are read, and nothing goes on there.

	>>> [account.name for account in held([Account("pro"), Account("plus", Path("/plus"), engine="codex")])]
	['pro', 'plus', '']
	>>> [account.name for account in held([Account("plus", engine="codex")])]
	['plus']
	"""
	found, own = list(accounts), Path.home() / ".codex"
	covered = any(account.engine == "codex" and (account.config or own) == own for account in found)
	return found if covered else [*found, Account("", engine="codex")]


def ours(runner: Runner) -> set[str]:
	""" The sessions the hub already shows, as conversations or as sister sessions. """
	known = {name for entry in runner.known.values() for name in (entry.session, entry.id)}
	return known | {process.session for process in runner.processes.values()} | set(runner.processes)


async def answer(runner: Runner, asked: ReadSession) -> None:
	await runner.send(await asyncio.to_thread(runner.own.read, asked))


async def follow(runner: Runner) -> None:
	""" Tells the hub the sessions of this machine each time one changes, and all of them once it is back. """
	while True:
		try:
			listed = await asyncio.to_thread(runner.own.scan, held(runner.pool.accounts), ours(runner))
			if runner.socket and runner.own.told != (runner.socket, listed):
				await runner.send(OwnSessions(listed))
				runner.own.told = (runner.socket, listed)
		except Exception:
			LOG.exception("The sessions of the terminals were not read")
		await asyncio.sleep(LOOK_S)

