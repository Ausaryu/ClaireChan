""" claude-swap, which holds the only login of each Claude account of the machine: the one of its terminals in `~/.claude`, the others
apart, each with a config folder to run on. Two copies of a login sign each other out, as it renews with a token used once.

It runs in a process of its own, as it prints, locks and waits for the network. Run as a program, this module does what no
command of claude-swap does. """
# claude-swap has no types, and what stores a login that already took place is private: its version is pinned in pyproject.toml
# pyright: reportMissingTypeStubs=false, reportPrivateUsage=false, reportUnknownMemberType=false, reportUnknownArgumentType=false

# Imports
import contextlib
import logging
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

import msgspec

from clairechan.claude_code import NO_WINDOW, environment

if TYPE_CHECKING:
	from claude_swap.switcher import ClaudeAccountSwitcher

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
WAIT_S: float = 90.0
""" How long it may take, which reads limits as it lists the accounts and waits for a login being renewed. """


# Classes
class Window(msgspec.Struct, frozen=True, rename="camel"):
	pct: float = 0.0
	resets_at: datetime | None = None


class Used(msgspec.Struct, frozen=True, rename="camel"):
	five_hour: Window | None = None
	seven_day: Window | None = None


class Plan(msgspec.Struct, frozen=True):
	label: str = ""


class Slot(msgspec.Struct, frozen=True, rename="camel"):
	""" An account claude-swap holds, as `list --json` tells it. """
	number: int
	email: str
	organization_uuid: str = ""
	active: bool = False
	""" Whether the machine's own Claude Code, in `~/.claude`, is signed in to it. """
	plan: Plan | None = None
	usage: Used | None = None
	usage_fetched_at: datetime | None = None


class Listed(msgspec.Struct, frozen=True):
	accounts: list[Slot] = []


# Functions
def call(*command: str) -> bytes | None:
	""" What a Python module answers, None when it fails. """
	try:
		done = subprocess.run(
			[sys.executable, "-m", *command], capture_output=True, check=False, timeout=WAIT_S, stdin=subprocess.DEVNULL,
			creationflags=NO_WINDOW, env=environment(),
		)
	except (OSError, subprocess.TimeoutExpired) as error:
		LOG.warning("claude-swap did not answer (%s): %s", command[1], type(error).__name__)
		return None
	if done.returncode:
		# What it says names the account by its number and its address, never by a token
		LOG.warning("claude-swap failed (%s): %s", command[1], done.stderr.decode(errors="replace").strip()[-400:])
		return None
	return done.stdout


def slots() -> list[Slot] | None:
	""" The accounts it holds, None when it does not tell. """
	if (told := call("claude_swap", "list", "--json")) is None:
		return None
	try:
		return msgspec.json.decode(told, type=Listed).accounts
	except msgspec.DecodeError as error:
		LOG.warning("claude-swap answered something else: %s", error)
		return None


def switch(slot: Slot) -> bool:
	""" Signs the machine's own Claude Code in to the account, its open sessions included. """
	return call("claude_swap", "switch", str(slot.number), "--json") is not None


def add() -> bool:
	""" Holds the account the machine's own Claude Code is signed in to. """
	return call("claude_swap", "add") is not None


def take_in(folder: Path) -> bool:
	""" Holds the login of a config folder, which must not be used any more, unless the one it has of that account lasts longer. """
	return call(__name__, "take_in", str(folder)) is not None


def prepare(slot: int) -> bool:
	""" Makes the folder of an account that is not the active one ready to run on, with its login as it was last renewed. """
	return call(__name__, "prepare", str(slot)) is not None


def folder_of(slot: Slot) -> Path:
	from claude_swap.paths import get_backup_root
	from claude_swap.session import session_dir_for

	return session_dir_for(get_backup_root(), str(slot.number), slot.email)


def is_ready(folder: Path) -> bool:
	""" Whether the folder of an account holds its login as it was last renewed. """
	from claude_swap.session import is_session_stale

	return (folder / ".credentials.json").is_file() and not is_session_stale(folder)


def store(switcher: ClaudeAccountSwitcher, folder: Path) -> None:
	from claude_swap import oauth, signin

	def lasts(credentials: str) -> float:
		return float((oauth.extract_oauth_data(credentials) or {}).get("refreshTokenExpiresAt") or 0)

	found = signin._read_sign_in(folder)
	held = {(slot.email, slot.organization_uuid): str(slot.number) for slot in slots() or []}
	number = held.get((found.email, found.organization_uuid))
	if number and not switcher._slot_token_dead(number, found.email):
		kept = lasts(switcher.read_account_credentials(number, found.email))
		if kept and kept >= lasts(found.credentials):
			return
	# Its sign-in stores a login without switching to it, here one that already took place
	def signed_in(*_: object, **_options: object) -> signin.SignIn:
		return found

	signin.run = signed_in
	switcher.login_account(number, open_browser=True)


def main(action: str, value: str) -> None:
	from claude_swap.exceptions import ClaudeSwitchError
	from claude_swap.session import SessionManager
	from claude_swap.switcher import ClaudeAccountSwitcher

	with contextlib.redirect_stdout(sys.stderr):
		try:
			switcher = ClaudeAccountSwitcher()
			if action == "prepare":
				SessionManager(switcher).setup_session(value, share=True, share_history=True)
			else:
				store(switcher, Path(value))
		except ClaudeSwitchError as error:
			raise SystemExit(str(error)) from None


if __name__ == "__main__":
	main(*sys.argv[1:3])

