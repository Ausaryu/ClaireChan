""" What a Codex account used of its plan's limits, asked without any conversation. """
# Imports
import asyncio

from clairechan.codex import protocol
from clairechan.conversations.accounts import Account
from clairechan.engines.codex_process import CodexProcess
from clairechan.engines.engine import Engine, Told
from clairechan.hub_protocol import to_hub

# Constants
PROBE_WAIT_S: float = 15.0
""" How long a `codex app-server` started for one request, with no conversation, has to answer. """


# Functions
async def ignore(_agent: Engine[protocol.Message], _event: Told) -> None:
	""" The listener of a `CodexProcess` that only answers a request, whose conversation nobody follows. """


async def plan_limits(account: Account) -> to_hub.Limits | None:
	""" The limits told by a `codex app-server` started for this account alone, None when it did not answer within `PROBE_WAIT_S`. """
	probe = CodexProcess("limits", "", account, "", ignore)
	try:
		async with asyncio.timeout(PROBE_WAIT_S):
			await probe.initialize()
			limits = await probe.read_limits()
	except (TimeoutError, OSError, ValueError):
		return None
	finally:
		await probe.close()
	return to_hub.Limits(used=limits.used, allowed=limits.allowed, account=account.name, resets=limits.resets)

