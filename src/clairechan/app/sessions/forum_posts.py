""" The conversations of the Discord posts: each call in a post is a prompt of the one conversation of that post, whose reply goes back
to the post through her face, which holds the bot. Her voice never goes to one by itself.
"""
# Imports
import uuid
from functools import partial
from typing import TYPE_CHECKING

from PySide6.QtCore import QTimer

from clairechan.app.sessions.forum_session import ForumSession
from clairechan.app.sessions.session import Session
from clairechan.claude_code import Choice, is_claude
from clairechan.conversations.accounts import Account
from clairechan.conversations.registry import Conversation
from clairechan.engines.engine import Told
from clairechan.hub_protocol import to_hub
from clairechan.link import PEER, to_core, to_face

if TYPE_CHECKING:
	from clairechan.app.core import Core

# Constants
ORIGIN: str = "discord"
""" Who wrote the prompts of a post, as the hub shows them apart from those the user types. """


# Functions
def on_face(core: Core, message: to_core.ForumTurn | to_core.ForumTaint) -> None:
	conversation = next((each for each in core.registry.conversations if each.post == message.post), None)
	match message:
		case to_core.ForumTurn():
			take(core, conversation or opened(core, message), message)
		case to_core.ForumTaint() if conversation:
			core.hooks.forums.taint(conversation.id)
			if isinstance(session := core.sessions.get(conversation.id), ForumSession):
				session.follow_owner()
		case to_core.ForumTaint():
			pass


def opened(core: Core, message: to_core.ForumTurn) -> Conversation:
	""" The conversation of a post that has none, on the account, the model and the effort its server is set to. """
	conversation = core.registry.adopt(str(uuid.uuid4()), message.title, account=message.account, post=message.post)
	conversation.picked = message.account
	conversation.choice = Choice.offered(message.model, message.effort)
	core.registry.save()
	return conversation


def take(core: Core, conversation: Conversation, message: to_core.ForumTurn) -> None:
	core.hooks.forums.watch(conversation.id, message.post)
	core.hooks.forums.expect(conversation.id, message.text, owned=message.owned, attached=frozenset(message.attached))
	conversation.owed = message.text
	core.type(message.text, ORIGIN, conversation)


def account_for(core: Core, conversation: Conversation) -> Account:
	""" Always a Claude one: `ForumTurns` follows the hooks of Claude Code, which no other engine asks before a tool runs. """
	if not is_claude(conversation.model):
		conversation.model = ""
	return core.pool.choose(conversation.next_account, engines=("claude",))


def on_told(core: Core, session: Session, told: Told) -> None:
	""" Gives the post the reply it waits for, or says that none comes. A turn of the user alone, who wrote on the hub, gives none. """
	conversation = session.conversation
	if isinstance(told, to_hub.Failed | to_hub.Died):
		core.hooks.forums.over(conversation.id, died=isinstance(told, to_hub.Died))
	if not conversation.owed:
		return
	match told:
		case to_hub.Reply(text=text) if conversation.owed not in conversation.unanswered:
			settle(core, conversation, text)
		case to_hub.Failed() | to_hub.Died():
			# Once what follows it is done: another account, or a new session, may take the prompt again
			QTimer.singleShot(0, partial(check, core, conversation))
		case _:
			pass


def check(core: Core, conversation: Conversation) -> None:
	""" Tells the post that no reply comes, unless a session still has its prompt. """
	if conversation.owed and conversation.id not in core.sessions:
		core.cut.answered(conversation)
	if conversation.owed not in conversation.unanswered:
		give_up(core, conversation)


def give_up(core: Core, conversation: Conversation) -> None:
	settle(core, conversation, "", failed=True)


def resume(core: Core) -> None:
	""" Tells the posts whose turn the last run of the app lost that no reply comes. `CutTurns` tells the others again. """
	for conversation in core.registry.conversations:
		if conversation.owed not in conversation.unanswered:
			give_up(core, conversation)


def settle(core: Core, conversation: Conversation, text: str, *, failed: bool = False) -> None:
	if conversation.owed:
		conversation.owed = ""
		core.registry.save()
		PEER.send(to_face.ForumAnswer(post=conversation.post, text=text, failed=failed))

