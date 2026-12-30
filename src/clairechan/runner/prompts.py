""" The prompts the hub gives a runner: each goes to its conversation's agent once, and the hub is told what became of it. """
# Imports
import logging
from typing import TYPE_CHECKING

from clairechan.claude_code import Choice
from clairechan.engines.engine import Told
from clairechan.engines.process import Process
from clairechan.hub_protocol import to_hub, to_runner
from clairechan.hub_protocol.connection import images_of
from clairechan.hub_protocol.receipts import Journal, Taken, Untaken
from clairechan.runner import shell_tasks

if TYPE_CHECKING:
	from clairechan.runner.client import Agent, Runner

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.runner")


# Functions
async def take(runner: Runner, message: to_runner.Prompt) -> None:
	""" Gives a prompt to its agent, unless it did already, and the hub its receipt, or why the agent does not have it. """
	receipt: Taken | Untaken = Taken(prompts=[message.id])
	if message.id not in runner.journal:
		# Before it leaves: a runner that stops in between finds it there, and has the hub send it again
		runner.journal.take(message.id, message.conversation)
		try:
			await give(runner, message)
		except Exception as error:
			LOG.exception("A prompt did not reach the agent of the conversation %s", message.conversation[:8])
			runner.journal.drop(message.id)
			receipt = Untaken(prompt=message.id, text=str(error) or type(error).__name__)
	# A receipt the hub misses is in the one it is given as it comes back
	await runner.send(receipt)


async def give(runner: Runner, message: to_runner.Prompt) -> None:
	""" Sends a prompt, after the history of the conversation when its session here is a new one. """
	conversation, text = message.conversation, message.text
	choice = Choice.offered(message.model, message.effort, message.reviewer, message.autocompact)
	if message.account_picked and runner.pool.refused.get(conversation) != message.account:
		runner.picked[conversation] = message.account
	elif runner.picked.get(conversation) == message.account:
		del runner.picked[conversation]  # The user let go of it
	# The hub changes them between turns only: the agent starts again with the new ones, resuming its session
	await runner.terminals.catch_up(runner)
	await let_go(runner, message, choice)
	process = runner.process_of(conversation, message.session, message.account, choice, message.cwd)
	if isinstance(process, Process) and process.session in runner.own.open:
		process.fork = process.session
	try:
		await process.ensure_started()
	except (OSError, ValueError, TimeoutError):
		runner.processes.pop(conversation, None)
		await process.close()
		raise

	switched = message.account and runner.pool.find(message.account).engine != process.account.engine
	if message.history and (message.moved or switched or (not process.resumed and conversation not in runner.told)):
		text = message.history + text
	elif process.resumed and (notice := message.notice):
		text = notice + text
	runner.told.add(conversation)
	await process.send(text, images_of(message.images), message.id)


async def let_go(runner: Runner, message: to_runner.Prompt, choice: Choice) -> None:
	""" Closes the agent of the conversation when its next turn needs another account or other settings. """
	conversation = message.conversation
	moves = await leaves(runner, message)
	live = runner.processes.get(conversation)
	if not live or not (moves or live.choice != choice or runner.picked.get(conversation, live.account.name) != live.account.name):
		return
	if moves and live.account.engine == "codex":
		# Another ChatGPT account has none of the thread, whose history its new one is told
		runner.told.discard(conversation)
	await live.close()
	del runner.processes[conversation]


async def leaves(runner: Runner, message: to_runner.Prompt) -> bool:
	""" Whether the rotation moved the turns off the account the conversation's agent runs on, which it leaves between two turns only,
	and once its background commands ended. """
	conversation = message.conversation
	live = runner.processes.get(conversation)
	if not live:
		return False
	# The terminals took its account over or left it, whose login then moved to another folder
	displaced = live.account != runner.pool.find(live.account.name)
	if not displaced and (conversation in runner.picked or runner.pool.seated(live.account.name) == live.account.name):
		return False
	if any(held == conversation and prompt != message.id for prompt, held in runner.journal.saved.running.items()):
		return False
	return not await shell_tasks.running(runner, conversation)


def receipts(journal: Journal, agent: Agent, told: Told) -> list[Taken]:
	""" What the hub is told of the prompts of an agent as its turn ends, or as it stops before that. """
	done: list[str] = []
	cut: list[str] = []
	if isinstance(told, to_hub.Died):
		cut = journal.cut(agent.conversation)
	elif isinstance(told, to_hub.Reply | to_hub.Failed):
		done = journal.end(agent.conversation, agent.unread.prompts())
	return [Taken(done=done, cut=cut)] if done or cut else []

