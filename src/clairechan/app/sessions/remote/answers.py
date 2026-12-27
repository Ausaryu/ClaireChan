""" What a `PermissionRequest` hook waits for: the thread of the hook server blocks on the answer, which the Qt thread gives it. """
# Imports
import contextlib
import secrets
from concurrent.futures import Future, InvalidStateError

import msgspec
from PySide6.QtCore import SignalInstance

from clairechan.app.sessions.session import REFUSED
from clairechan.claude_code import hooks
from clairechan.conversations.permission import refusal

# Constants
WAITING: dict[str, Future[bytes]] = {}
""" The permission requests whose hook waits for the user's answer, by the id `settle` takes. """
ENDLESS_S: float = 24 * 3600.0
""" How long a permission request waits when the config sets no limit. The hook needs a timeout: a day outlasts any request,
and stays far below what a timer holds (24 days). Then Claude Code's own dialog asks it. """
LONGEST_MS: int = 2**31 - 1
""" The longest a QTimer waits, some 24 days: a longer limit is cut to it. """
MARGIN_S: float = 10.0
""" How much longer than its request waits the hook's timeout is, so that the app always answers it first. """


# Functions
def wait_ms(limit_s: float) -> int:
	""" How long a timer waits for the user's answer, `limit_s` being the limit of the config, 0 for none.

	>>> wait_ms(0.2), wait_ms(0), wait_ms(1e9)
	(200, 86400000, 2147483647)
	"""
	return min(round((limit_s or ENDLESS_S) * 1000), LONGEST_MS)


def wait_for_answer(relay: SignalInstance, conversation_id: str, event: hooks.PermissionRequest) -> bytes:
	""" Relays a permission request with the id `settle` takes, and waits for what the session gives it to Claude Code:
	the user's answer, or the leave to Claude Code's own dialog. """
	request = secrets.token_hex(8)
	answer: Future[bytes] = Future()
	WAITING[request] = answer
	relay.emit(conversation_id, msgspec.structs.replace(event, request=request))
	try:
		return answer.result()
	finally:
		WAITING.pop(request, None)


def settle(request: str, tool_input: dict[str, object], *, allowed: bool | None) -> None:
	""" Gives a permission request's hook the user's answer: allowed with `tool_input`, refused, or None to leave
	Claude Code's dialog as it is. """
	if answer := WAITING.pop(request, None):
		with contextlib.suppress(InvalidStateError):
			answer.set_result(hooks.permission_decision(allowed=allowed, reason=refusal(tool_input, REFUSED), tool_input=tool_input))

