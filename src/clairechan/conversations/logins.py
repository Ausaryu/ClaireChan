""" Who is signed in to each account, and to the Claude Code of the machine's terminals, which claude-swap changes. """
# Imports
import base64
import json
import logging
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

import msgspec

from clairechan.claude_code import CONFIG, NO_WINDOW
from clairechan.conversations.account import Account

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
SWAP_S: float = 60.0
""" How long claude-swap may take, which reads limits as it lists its accounts and waits for a login being renewed. """


# Classes
class Login(msgspec.Struct, frozen=True, omit_defaults=True):
	""" The address an account is signed in with, and its organization, as one address may belong to several. """
	email: str = ""
	organization: str = ""


class Slot(msgspec.Struct, frozen=True, rename="camel"):
	""" An account claude-swap holds, as `cswap list --json` tells it. """
	number: int
	email: str
	organization_uuid: str = ""
	active: bool = False

	@property
	def login(self) -> Login:
		return Login(self.email, self.organization_uuid)


class Listed(msgspec.Struct, frozen=True):
	accounts: list[Slot] = []


# Functions
def login_of(account: Account) -> Login:
	""" Who is signed in to the account, empty when nothing tells it, as for one signed in by a token file alone. """
	if account.token and not account.config:
		return Login()
	if account.engine == "codex":
		path = (account.config or Path.home() / ".codex") / "auth.json"
	elif account.config and account.config != CONFIG:
		path = account.config / ".claude.json"
	else:
		path = CONFIG.with_name(".claude.json")
	try:
		return read(path, account.engine, path.stat().st_mtime_ns)
	except (OSError, ValueError, LookupError, AttributeError, TypeError):
		return Login()


@lru_cache(maxsize=64)
def read(path: Path, engine: str, _modified: int) -> Login:
	""" The login a file tells, read again once it is modified: Claude Code's holds hundreds of kilobytes. """
	told = json.loads(path.read_bytes())
	if engine == "codex":
		payload = told["tokens"]["id_token"].split(".")[1]
		return Login(str(json.loads(base64.urlsafe_b64decode(payload + "==="))["email"]))
	account = told["oauthAccount"]
	return Login(str(account["emailAddress"]), str(account.get("organizationUuid") or ""))


def swap(*arguments: str) -> bytes | None:
	""" What claude-swap answers in JSON, None without it or when it fails. """
	if not (program := shutil.which("cswap")):
		return None
	try:
		done = subprocess.run(
			[program, *arguments, "--json"], capture_output=True, check=False, timeout=SWAP_S, stdin=subprocess.DEVNULL,
			creationflags=NO_WINDOW,
		)
	except (OSError, subprocess.TimeoutExpired) as error:
		LOG.warning("claude-swap did not answer: %s", error)
		return None
	if done.returncode:
		LOG.warning("claude-swap failed (%s), code %d", arguments[0], done.returncode)
		return None
	return done.stdout


def slots() -> list[Slot]:
	""" The accounts the machine's terminals can go to, none without claude-swap. """
	if (told := swap("list")) is None:
		return []
	try:
		return msgspec.json.decode(told, type=Listed).accounts
	except msgspec.DecodeError as error:
		LOG.warning("claude-swap answered something else: %s", error)
		return []


def move_terminals(login: Login) -> list[Slot]:
	""" Signs the machine's Claude Code in as `login`, open sessions included, and returns the accounts it can go to. """
	held = slots()
	slot = next((slot for slot in held if slot.login == login), None)
	if slot is None or slot.active:
		return held
	if swap("switch", str(slot.number)) is None:
		return held
	LOG.warning("The terminals of this machine move to the account %d of claude-swap", slot.number)
	return [msgspec.structs.replace(each, active=each.number == slot.number) for each in held]

