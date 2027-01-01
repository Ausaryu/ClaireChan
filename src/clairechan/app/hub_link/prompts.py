""" The prompts of the hub: each goes to its conversation's session once, with what it changes of the conversation,
and the hub is told what became of it. """
# Imports
import logging
from collections.abc import Iterable
from typing import TYPE_CHECKING

from clairechan.app.sessions.session import Session
from clairechan.claude_code import Choice, resume
from clairechan.conversations.registry import Conversation
from clairechan.discord_bot.guard import GUARD
from clairechan.hub_protocol import to_hub, to_runner
from clairechan.hub_protocol.connection import images_of
from clairechan.hub_protocol.events import echoes, with_pictures
from clairechan.hub_protocol.receipts import Taken, Untaken

if TYPE_CHECKING:
	from clairechan.app.hub_link.bridge import Core, HubBridge

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")


# Functions
def take_prompt(bridge: HubBridge, message: to_runner.Prompt) -> None:
	""" Gives a prompt to its session, unless it did already, and the hub its receipt, or why the session does not have it. """
	account = message.account if message.session else ""
	conversation = bridge.core.registry.adopt(
		message.conversation, message.title, message.session, message.cwd, account, post_of(bridge, message.conversation),
	)
	receipt: Taken | Untaken = Taken(prompts=[message.id])
	if message.id and message.id in conversation.taken:
		receipt = receipts([conversation], message.id)
	else:
		try:
			give(bridge, conversation, message)
		except Exception as error:
			LOG.exception("A prompt of the hub did not reach the session of the conversation %s", conversation.id[:8])
			bridge.core.cut.withdrawn(conversation, conversation.taken.pop(message.id, message.text))
			receipt = Untaken(prompt=message.id, text=str(error) or type(error).__name__)
	# A hub of an older version names no prompt, and expects no receipt
	if message.id:
		bridge.link.send(receipt)


def post_of(bridge: HubBridge, conversation_id: str) -> int:
	""" The Discord post a conversation of the hub answers in, 0 for none: known before its session starts, which must be guarded. """
	return int(entry.post or 0) if (entry := bridge.known.get(conversation_id)) else 0


def adopted(conversation: Conversation) -> to_hub.Adopt:
	""" What the hub is told of a conversation the PC started by itself. """
	if conversation.post:
		return to_hub.Adopt(
			conversation=conversation.id, title=conversation.title, runs=conversation.choice, post=str(conversation.post),
		)
	return to_hub.Adopt(conversation=conversation.id, title=conversation.title)


def give(bridge: HubBridge, conversation: Conversation, message: to_runner.Prompt) -> None:
	""" Sends a prompt, after the history of the conversation when its session here is a new one. """
	core, text = bridge.core, message.text
	before = core.pool.find(conversation.account)
	follow(core, conversation, message)
	session = core.session_of(conversation)
	GUARD.hear(conversation.id, text, session.account.engine)
	switched = before.engine != session.account.engine
	if message.history and (message.moved or switched or (not resumes(session) and conversation.id not in bridge.told)):
		text = message.history + text
	elif resumes(session) and (notice := message.notice):
		text = notice + text

	images = images_of(message.images)
	bridge.told.add(conversation.id)
	bridge.from_hub.setdefault(conversation.id, []).append(text)
	core.cut.asked(conversation, text, kept=with_pictures(text, images), prompt_id=message.id)
	# Not with a history or a notice before it, which may hold what others wrote
	if message.by_user and text == message.text:
		core.cut.asked_on_hub(conversation, text)
	session.send(text, images)


def receipts(conversations: Iterable[Conversation], only: str = "") -> Taken:
	""" Which prompts of the hub the PC has, and which it answered: all those it remembers, or `only` one. """
	prompts: list[str] = []
	done: list[str] = []
	for conversation in conversations:
		for prompt, text in conversation.taken.items():
			if not only or prompt == only:
				(prompts if text and text in conversation.unanswered else done).append(prompt)
	return Taken(prompts=prompts, done=done)


def on_choice(bridge: HubBridge, conversation: Conversation, message: to_runner.Model) -> None:
	""" Keeps what the user picked for the conversation, whose session on another account is told its history unless it resumes it. """
	if message.account:
		bridge.core.pool.pick(message.account, conversation.id)
		bridge.told.discard(conversation.id)
	choose(bridge.core, conversation, message, picked="" if message.release else message.account or None)


def follow(core: Core, conversation: Conversation, message: to_runner.Prompt | to_runner.Listed) -> None:
	""" Keeps what the hub names for the conversation, its account too unless that one just refused a turn or is full here:
	the hub named it before the conversation moved away from it. """
	pool, account = core.pool, message.account
	if message.account_picked and pool.refused.get(conversation.id) != account:
		choose(core, conversation, message, picked=account)
		return

	# The user let go of the account while this machine was out of reach
	choose(core, conversation, message, picked="" if conversation.picked == account else None)
	live = core.sessions.get(conversation.id)
	if not message.session or account in (conversation.account, conversation.picked) or (live and live.occupied):
		return
	if pool.choose(account).name == account:
		core.registry.move(conversation, pool.find(conversation.account), pool.find(account))


def choose(
	core: Core, conversation: Conversation, message: to_runner.Prompt | to_runner.Model | to_runner.Listed, picked: str | None = None,
) -> None:
	""" Keeps the model, effort and account picked, which a session started with others takes once it runs nothing.
	`picked` is empty to let go of the account held, None to leave it as it is. """
	choice = Choice.offered(message.model, message.effort, message.reviewer, message.autocompact)
	held = conversation.picked if picked is None else picked
	if (choice, held) != (conversation.choice, conversation.picked):
		conversation.choice, conversation.picked = choice, held
		core.registry.save()


def stop(bridge: HubBridge, conversation: Conversation) -> None:
	""" Stops a conversation's turn, and drops what was held for it.
	One the hub still thinks runs, though it ended without telling it, is ended there at once. """
	bridge.held.pop(conversation.id, None)
	session = bridge.core.sessions.get(conversation.id)
	if session and session.occupied:
		session.stop()
	else:
		bridge.on_stopped(conversation)


def unqueue(bridge: HubBridge, conversation: Conversation, key: int) -> None:
	""" Drops the prompt held under a number for the conversation's turn, as the user cancelled it. """
	held = bridge.held.get(conversation.id, [])
	bridge.held[conversation.id] = [(number, text) for number, text in held if number != key]
	for text in (text for number, text in held if number == key):
		bridge.core.cut.withdrawn(conversation, text)


def took_sent(sent: list[str], prompt: str) -> bool:
	""" Whether the prompt that starts a turn is one of those sent, then forgotten: the longest of them it starts with,
	as the remote control mode types a prompt's pictures after it. A picture sent alone has an empty text, which still counts.
	A headless Claude Code takes up those that waited together, as one prompt that holds them all.

	>>> sent = ["", "Et ça ?"]
	>>> took_sent(sent, "Et ça ? (pictures: C:/captures/pasted-1.png)"), sent
	(True, [''])
	>>> took_sent(sent, ""), sent
	(True, [])
	>>> took_sent(sent, "Lance les tests.")
	False
	>>> sent = ["Ajoute :\\r\\n\\tun prestige", "Range.", "Commit."]
	>>> took_sent(sent, "Ajoute :\\n    un prestige\\nRange."), sent
	(True, ['Commit.'])
	"""
	taken: list[str] = []
	rest = " ".join(prompt.split())
	while found := [text for text in sent if echoes(rest, text) and (text.strip() or not taken)]:
		taken.append(max(found, key=len))
		sent.remove(taken[-1])
		rest = rest[len(" ".join(taken[-1].split())):].strip()
	return bool(taken)


def resumes(session: Session) -> bool:
	""" Whether the session resumes its conversation, as `Session.resume` decides, so that it needs no history of it. """
	conversation = session.conversation
	if session.account.engine == "codex":
		return bool(conversation.session)
	return bool(resume.resumed(conversation.session, conversation.id, session.account.projects))

