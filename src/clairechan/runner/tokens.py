""" Tells the hub the tokens every session of the machine used, those of its terminals included. """
# Imports
import asyncio
import logging
from itertools import batched
from pathlib import Path
from typing import TYPE_CHECKING

from clairechan.claude_code import PROJECTS
from clairechan.conversations.token_log import Spent, TokenLog
from clairechan.hub_protocol.spent import Tokens

if TYPE_CHECKING:
	from clairechan.runner.client import Runner

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.runner")
SCAN_S: float = 600.0
BATCH: int = 500
""" The most sessions told in a message. """


# Functions
def folders(runner: Runner) -> tuple[list[Path], list[Path]]:
	""" Where the transcripts of Claude Code and of Codex are, the machine's own logins among them. """
	own = [account.config for account in runner.pool.accounts if account.engine == "codex" and account.config]
	homes = dict.fromkeys([Path.home() / ".codex", *own])
	codex = [home / name for home in homes for name in ("sessions", "archived_sessions")]
	return [PROJECTS, *runner.pool.own_projects], codex


def counted(claude: list[Path], codex: list[Path], *, everything: bool) -> list[Spent]:
	with TokenLog() as log:
		changed = log.scan(claude, codex)
		return log.spent() if everything else log.spent(changed) if changed else []


async def follow(runner: Runner) -> None:
	""" Counts what the transcripts gained every `SCAN_S`. A hub that connects again is told all, having missed some perhaps. """
	told_to = None
	while True:
		if socket := runner.socket:
			try:
				spent = await asyncio.to_thread(counted, *folders(runner), everything=socket is not told_to)
				for batch in batched(spent, BATCH, strict=False):
					await runner.send(Tokens(spent=list(batch)))
				told_to = socket
			except Exception:
				LOG.exception("The tokens of this machine were not told")
				told_to = None
		await asyncio.sleep(SCAN_S if told_to else 5)

