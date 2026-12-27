""" The hub's copies of the conversations a runner's machine holds, brought up to date from their transcripts. """
# Imports
import asyncio
from typing import TYPE_CHECKING

from clairechan.conversations.disk import lower_priority
from clairechan.runner import shell_tasks

if TYPE_CHECKING:
	from clairechan.runner.client import Runner

# Constants
KNOWN_WAIT_S: float = 60.0
""" How long a copy waits for the hub to tell what it holds. """


# Functions
def copy_all(runner: Runner) -> None:
	""" Brings up to date the copies of every conversation this machine holds, once the hub told the sizes it has. """
	for conversation, entry in runner.known.items():
		if entry.runner == runner.machine and not entry.child:
			copy_soon(runner, conversation)


def copy_soon(runner: Runner, conversation: str) -> None:
	""" Brings the hub's copy of a conversation up to date on a thread of its own, at a low priority. """
	if conversation in runner.copying or runner.loop is None:
		return
	runner.copying.add(conversation)
	task = asyncio.ensure_future(asyncio.to_thread(copy_now, runner, conversation))
	task.add_done_callback(lambda _task: runner.copying.discard(conversation))


def copy_now(runner: Runner, conversation: str) -> None:
	lower_priority()
	if not runner.copier.known.wait(KNOWN_WAIT_S) or not (found := shell_tasks.transcript_of(runner, conversation)):
		return
	for piece in runner.copier.pieces(conversation, *found):
		if not runner.send_now(piece):
			runner.copier.lost()
			return

