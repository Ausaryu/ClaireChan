""" Who is signed in to each account, and the accounts of the machine that claude-swap holds. """
# Imports
import base64
import json
import logging
import re
import shutil
from collections import Counter
from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path

from clairechan.claude_code import CONFIG, PROJECTS, swap
from clairechan.claude_code.swap import Slot
from clairechan.conversations.account import Account, Login

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")


# Functions
def login_of(account: Account) -> Login:
	""" Who is signed in to the account, empty when nothing tells it, as for one signed in by a token file alone. """
	if account.login:
		return account.login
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


def name_of(email: str) -> str:
	""" What an account is called on every machine, so that a pick on one is the same account on all.

	>>> name_of("jo.b+c@x.org"), name_of("@")
	('jo.b-c', 'Claude')
	"""
	return re.sub(r"[^A-Za-z0-9_.-]", "-", email.split("@")[0])[:48].strip("-_.") or "Claude"


def accounts_of(slots: Iterable[Slot]) -> list[Account]:
	""" The accounts claude-swap holds, the active one running on the machine's own folder and the others on theirs. """
	slots = list(slots)
	shared = Counter(name_of(slot.email) for slot in slots)
	return [
		Account(
			name if shared[name := name_of(slot.email)] == 1 else f"{name}-{slot.organization_uuid[:4] or slot.number}",
			None if slot.active else swap.folder_of(slot), login=Login(slot.email, slot.organization_uuid), slot=slot.number,
			plan=slot.plan.label if slot.plan else "",
		)
		for slot in slots
	]


def is_ready(account: Account) -> bool:
	""" Whether a Claude account can be lent as it is, by its folder. """
	if account.login and account.config:
		return swap.is_ready(account.config)
	return ((account.config or CONFIG) / ".credentials.json").is_file()


def prepare(account: Account) -> None:
	""" Makes an account of claude-swap ready for Claude Code to start on. """
	if not account.login or not account.config:
		return
	if not swap.prepare(account.slot):
		raise ValueError(f"The account {account.name} cannot be used now: claude-swap refused it, sign in to it again")
	account.share_config()


def take_in(folder: Path) -> bool:
	""" Has claude-swap hold the login of a folder Claire signed in, then deletes that copy, its transcripts joining the machine's. """
	login = login_of(Account("", folder))
	if not login.email or not swap.take_in(folder):
		return False
	if not any(Login(slot.email, slot.organization_uuid) == login for slot in swap.slots() or []):
		return False

	for transcript in (folder / "projects").rglob("*"):
		target = PROJECTS / transcript.relative_to(folder / "projects")
		if transcript.is_file() and not (target.exists() and target.stat().st_mtime >= transcript.stat().st_mtime):
			target.parent.mkdir(parents=True, exist_ok=True)
			shutil.copy2(transcript, target)
	(folder / ".credentials.json").unlink(missing_ok=True)
	return True

