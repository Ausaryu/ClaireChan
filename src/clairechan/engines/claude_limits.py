""" What a Claude account used of its plan's limits, asked of a `claude` started for it, without any conversation. """
# Imports
import logging
import subprocess

from clairechan.claude_code import HOME, PROBE_FLAGS, environment, panels
from clairechan.conversations.accounts import Account
from clairechan.hub_protocol import to_hub

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")


# Functions
def plan_usage(account: Account) -> panels.PlanUsage | None:
	""" The limits of a Claude account, read with the login of its config folder.
	None for an account signed in by a token file alone, which would read the default account's, and when it takes too long. """
	if account.token and not account.config:
		return None
	HOME.mkdir(parents=True, exist_ok=True)
	try:
		return panels.plan_usage(PROBE_FLAGS, env=environment(account.config))
	except subprocess.TimeoutExpired as error:
		LOG.warning("The limits of %s were not read: %s", account.name, error)
		return None


def plan_limits(plan: panels.PlanUsage, account: str) -> to_hub.Limits:
	windows = {"five_hour": plan.window, "seven_day": plan.week}
	used = {name: limit.percent / 100 for name, limit in windows.items()}
	resets = {name: int(limit.resets_at.timestamp()) for name, limit in windows.items() if limit.resets_at}
	return to_hub.Limits(used=used, allowed=max(used.values()) < 1, account=account, resets=resets)

