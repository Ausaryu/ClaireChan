""" Answers the hub's `branch` on the machine that holds a conversation: finds where its session holds the prompt,
cuts a new one there and puts back the files changed since. """
# Imports
import asyncio
import logging
import subprocess
import time
from collections.abc import Awaitable, Callable, Iterable, Sequence
from pathlib import Path

import msgspec

from clairechan.claude_code import branch, transcripts
from clairechan.codex import branch as codex_branch, protocol
from clairechan.conversations.accounts import Account, Pool
from clairechan.engines import restore
from clairechan.engines.codex_process import CodexProcess
from clairechan.engines.engine import Engine, Told
from clairechan.hub_protocol import to_runner
from clairechan.hub_protocol.branch import Branched, FileChange
from clairechan.hub_protocol.events import PICTURES
from clairechan.paths import APP_DATA

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.branch")
CLOCKS_S: float = 60.0
""" How far the clock of the hub may be ahead of the one of the machine. """
REWOUND: Path = APP_DATA / "rewound"
""" Where the files a rewind puts back are kept as they were, a folder each time. """


# Functions
async def tell(asked: to_runner.Branch, pool: Pool, machine: str, send: Callable[[Branched], Awaitable[None]]) -> None:
	""" Answers the hub through `send`, the way of a runner's messages. """
	await send(await answer(asked, pool, machine))


async def answer(asked: to_runner.Branch, pool: Pool, machine: str) -> Branched:
	try:
		if found := await asyncio.to_thread(pool.transcripts, asked.session):
			return await asyncio.to_thread(of_claude, asked, pool, max(found, key=lambda path: path.stat().st_mtime))
		account = pool.find(asked.account)
		return await of_codex(asked, account, machine) if account.engine == "codex" else Branched(request=asked.request)
	except (OSError, ValueError, TimeoutError, subprocess.TimeoutExpired, msgspec.ValidationError) as error:
		LOG.exception("The session of the conversation %s was not branched", asked.conversation[:8])
		return Branched(request=asked.request, error=str(error) or type(error).__name__)


def of_claude(asked: to_runner.Branch, pool: Pool, transcript: Path) -> Branched:
	found = prompt_of(branch.prompted(transcripts.read_rows(transcript)), asked)
	if found is None:
		return Branched(request=asked.request)

	edits = branch.edits(transcript, found.at)
	session = ""
	if asked.cut and found.before:
		account = next((each for each in pool.accounts if each.engine == "claude" and each.projects == transcript.parent.parent), None)
		config, token = (account.config, account.token) if account else (None, None)
		session = branch.fork(transcript, found.before, asked.title, config, token)
	return answered(asked, found, edits, session)


async def of_codex(asked: to_runner.Branch, account: Account, machine: str) -> Branched:
	async def unheard(_engine: Engine[protocol.Message], _told: Told) -> None:
		pass

	process = CodexProcess(asked.conversation, "", account, machine, unheard)
	try:
		await process.initialize()
		turns: list[codex_branch.Turn] = []
		cursor: str | None = None
		while True:
			listed = await process.call("thread/turns/list", codex_branch.listing(asked.session, cursor))
			if listed.error:
				LOG.warning("Codex does not list the turns of %s: %s", asked.session, listed.error)
				return Branched(request=asked.request)
			page = msgspec.convert(listed.result, codex_branch.Page)
			turns += page.data
			if not (cursor := page.next_cursor):
				break

		found = prompt_of(codex_branch.prompted(turns), asked)
		if found is None:
			return Branched(request=asked.request)

		session = ""
		if asked.cut and found.before:
			forked = await process.call("thread/fork", codex_branch.forking(asked.session, found.before))
			if forked.error:
				raise ValueError(forked.error)
			session = str(forked.result["thread"]["id"])
	finally:
		await process.close()
	return await asyncio.to_thread(answered, asked, found, codex_branch.edits(turns, found.at), session)


def prompt_of(prompts: Iterable[branch.Prompted], asked: to_runner.Branch) -> branch.Prompted | None:
	""" The prompt of a session the hub means: the one closest in time among those that end with its text,
	as a history or a notice may precede it and the paths of its pictures follow it.

	>>> prompts = [branch.Prompted("Go on", 100.0, "a"), branch.Prompted("History...\\nGo  on (pictures: a.png)", 500.0, "b")]
	>>> asked = to_runner.Branch(conversation="c", request="r", session="s", account="", title="", text="Go on", at=490.0)
	>>> prompt_of(prompts, asked).before
	'b'
	"""
	sent = " ".join(asked.text.split())
	matches: list[branch.Prompted] = []
	for prompt in prompts:
		head, pictures, _ = prompt.text.rpartition(PICTURES)
		text = " ".join((head if pictures and prompt.text.endswith(")") else prompt.text).split())
		if prompt.at >= asked.at - CLOCKS_S and (text == sent or (sent and text.endswith(sent))):
			matches.append(prompt)
	return min(matches, key=lambda prompt: abs(prompt.at - asked.at), default=None)


def answered(asked: to_runner.Branch, found: branch.Prompted, edits: Sequence[branch.Edit], session: str) -> Branched:
	""" The files of these changes, put back when asked, with the new session. """
	plan = restore.planned(edits)
	backup = ""
	if asked.restore and any(each.action != "kept" for each in plan):
		folder = REWOUND / f"{time.strftime('%Y%m%d-%H%M%S')}-{asked.conversation[:8]}"
		plan, backup = restore.apply(plan, folder), str(folder)
	return Branched(
		request=asked.request, session=session, exact=found.before is not None,
		files=[FileChange(path=each.path, action=each.action) for each in plan], backup=backup,
	)

