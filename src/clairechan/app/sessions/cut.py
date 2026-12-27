""" The prompts of each conversation until its model answered them: those of a turn a restart, a crash or an account at its limits cut
are told again to its session, and the hub is told what became of its own.

Claude Code writes "No response requested." after such a prompt as it resumes the session, and runs nothing.
"""
# Imports
import logging
import time
from collections.abc import Iterable
from typing import TYPE_CHECKING

from PySide6.QtCore import QTimer

from clairechan.app.hub_link.link import MACHINE
from clairechan.app.hub_link.prompts import took_sent
from clairechan.app.sessions.session import Session
from clairechan.claude_code import hooks
from clairechan.conversations.registry import Conversation
from clairechan.hub_protocol import to_hub
from clairechan.hub_protocol.events import PICTURES
from clairechan.hub_protocol.handoff import told_again
from clairechan.hub_protocol.receipts import Taken, Untaken
from clairechan.link import PEER, to_face

if TYPE_CHECKING:
	from clairechan.app.core import Core

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
SESSION_RETRY_S: float = 60.0
""" A Claude Code that stops sooner than this after it started is not started again, as it would stop again. """
HUB_WAIT_MS: int = 5000
""" How long the hub may take to tell its conversations as the app starts, one of which the server may have taken over. """
KEPT: int = 50
""" How many prompts of the hub each conversation remembers, more than the hub may send again. """


# Classes
class CutTurns:
	def __init__(self, core: Core) -> None:
		self.core = core
		self.cut = {each.id: each.unanswered for each in core.registry.conversations if each.unanswered}
		""" The prompts each conversation is to be told again, those of the last run of the app first. """
		self.sent: dict[str, list[str]] = {}
		""" The prompts the app gave each session, until the hook of theirs comes. """
		self.given: dict[str, dict[str, list[str]]] = {}
		""" The `unanswered` prompts each text given to a session holds, by `plain`: all those of a turn told again. """
		self.retried: set[str] = set()
		""" The conversations told again since a Claude Code died, until a turn of theirs ends. """

	def tell_again(self) -> None:
		""" Gives each conversation the prompts of its turn that was cut, once the hub said which ones another machine holds. """
		QTimer.singleShot(HUB_WAIT_MS if self.core.hub and not self.core.hub.known else 0, self.tell_all)

	def tell_all(self) -> None:
		known = self.core.hub.known if self.core.hub else {}
		for conversation_id in list(self.cut):
			prompts, conversation = self.cut.pop(conversation_id), self.core.registry.get(conversation_id)
			if not conversation:
				continue
			if conversation_id in known and known[conversation_id].runner not in ("", MACHINE):
				self.answered(conversation)
			else:
				self.tell(conversation, prompts)

	def tell(self, conversation: Conversation, prompts: list[str], history: str = "") -> None:
		conversation.unanswered = prompts + [text for text in conversation.unanswered if text not in prompts]
		self.core.registry.save()
		text = history + told_again(prompts)
		LOG.info("Conversation %s is told again %d prompts its last turn did not answer", conversation.id[:8], len(prompts))

		if conversation.parent:
			self.core.sisters.waiting_sisters.add(conversation.id)
		if self.core.hub:
			self.core.hub.expect(conversation, text, "app")
		# Those the session before was given come in this one
		given, sent = self.given.get(conversation.id, {}), self.sent.get(conversation.id, [])
		self.sent[conversation.id] = [each for each in sent if not set(given.get(plain(each), [each])) <= set(prompts)]
		self.give(conversation, text, prompts)
		self.core.session_of(conversation).send(text)

	def asked(self, conversation: Conversation, prompt: str, *, kept: str = "", prompt_id: str = "") -> None:
		""" Keeps a prompt the app gives a session, which may wait for Claude Code to start or for the running turn.

		Args:
			kept:      What is told again of it, with the files of its pictures, when it is not the prompt itself.
			prompt_id: Its id on the hub, for one the hub sent.
		"""
		kept = kept or prompt
		if prompt_id:
			conversation.taken = dict([*conversation.taken.items(), (prompt_id, kept)][-KEPT:])
		if prompt.startswith("/"):
			self.core.registry.save()
		else:
			self.give(conversation, prompt, [kept])
			self.keep(conversation, [*conversation.unanswered, kept])

	def give(self, conversation: Conversation, text: str, prompts: list[str]) -> None:
		self.sent.setdefault(conversation.id, []).append(text)
		self.given.setdefault(conversation.id, {})[plain(text)] = prompts

	def withdrawn(self, conversation: Conversation, prompt: str) -> None:
		self.sent[conversation.id] = [text for text in self.sent.get(conversation.id, []) if plain(text) != plain(prompt)]
		self.keep(conversation, [text for text in conversation.unanswered if text != prompt])

	def on_hook(self, session: Session, event: hooks.Event) -> None:
		if isinstance(event, hooks.UserPromptSubmit):
			self.on_prompt(session.conversation, event.prompt)
		# A headless engine tells the end of its turn itself, with what it left
		elif isinstance(event, hooks.Stop) and session.terminal:
			self.turn_over(session)

	def on_prompt(self, conversation: Conversation, prompt: str) -> None:
		""" Keeps a prompt that the app did not give, such as one written in Claude's own apps. """
		known = took_sent(self.sent.get(conversation.id, []), prompt) or plain(prompt) in self.given.get(conversation.id, {})
		if not known:
			self.keep(conversation, [*conversation.unanswered, prompt])

	def turn_over(self, session: Session, *, stopped: bool = False) -> None:
		""" Settles the prompts of a turn that ended: those its model did not read stay, and those said during it unless it was
		`stopped`. """
		conversation, hub = session.conversation, self.core.hub
		said = [text for _number, text in hub.held.get(conversation.id, [])] if hub else []
		known = [*session.left, *said]
		# A headless engine tells what it left from its own thread: one given since is not among them, unless a second turn ends too
		late = [] if session.terminal else [text for text in self.sent.get(conversation.id, []) if text not in known]
		self.answered(conversation, [*session.left, *late, *([] if stopped else said)])
		self.sent[conversation.id] = [text for text in self.sent[conversation.id] if text not in late]

	def on_rested(self, session: Session, lost: list[str]) -> None:
		""" Settles a turn that ended without telling it, and gives the session what waited for its end.
		The prompts of the app it may not have read are told again, once. """
		conversation, hub = session.conversation, self.core.hub
		given = self.given.get(conversation.id, {})
		unread = [text for prompt in lost for text in given.get(plain(prompt), [])] if conversation.id not in self.retried else []
		self.turn_over(session)
		# Its last hook told the start of a turn, whose end nobody knows of
		if session.active_at > session.stopped_at:
			if hub:
				hub.link.tell(conversation.id, to_hub.Failed(text="Its turn ended without a reply."))
			if conversation.id == self.core.registry.focused:
				PEER.send(to_face.Stopped())
		if unread:
			self.retried.add(conversation.id)
			self.tell(conversation, unread)
		if hub:
			hub.release(conversation)

	def answered(self, conversation: Conversation, left: Iterable[str] = ()) -> None:
		""" Forgets the prompts of a turn that is over but for those `left` for the next one, and tells the hub its own are done. """
		given = self.given.get(conversation.id, {})
		held = self.given[conversation.id] = {plain(text): given.get(plain(text), [text]) for text in left}
		self.sent[conversation.id] = [text for text in self.sent.get(conversation.id, []) if plain(text) in held]
		if not held:
			self.retried.discard(conversation.id)

		kept = [text for texts in held.values() for text in texts]
		unanswered = [text for text in kept if not text.startswith("/")]
		done = [prompt for prompt, text in conversation.taken.items() if text and text not in kept]
		conversation.taken |= dict.fromkeys(done, "")
		if done or unanswered != conversation.unanswered:
			self.keep(conversation, unanswered)
		if done and self.core.hub:
			self.core.hub.link.send(Taken(done=done))

	def drop_running(self) -> None:
		""" Forgets the turn her voice's conversation runs, as she was told to stop everything.
		A prompt still waiting for Claude Code to start is kept. """
		if (session := self.core.sessions.get(self.core.registry.focused)) and session.busy:
			self.answered(session.conversation)

	def quitting(self) -> None:
		""" Forgets the turns that run as the user quits, but not what the hub sent that no model read yet. """
		for conversation in self.core.registry.conversations:
			sent = {plain(text) for text in self.sent.get(conversation.id, [])}
			self.answered(conversation, [text for text in conversation.taken.values() if text and plain(text) in sent])

	def give_back(self, conversation: Conversation) -> None:
		""" Has the hub send again its prompts to a conversation whose Claude Code stopped and is not started again:
		later those it never read, once more those of the turn it left. """
		held = {prompt: text for prompt, text in conversation.taken.items() if text}
		if not held or not self.core.hub:
			return
		unread = {plain(text) for text in self.sent.pop(conversation.id, [])}
		conversation.taken = {prompt: text for prompt, text in conversation.taken.items() if not text}
		self.keep(conversation, [text for text in conversation.unanswered if text not in held.values()])

		send = self.core.hub.link.send
		if cut := [prompt for prompt, text in held.items() if plain(text) not in unread]:
			send(Taken(cut=cut))
		for prompt in held.keys() - set(cut):
			send(Untaken(prompt=prompt, text="Its session stopped before it read the message."))

	def keep(self, conversation: Conversation, prompts: list[str]) -> None:
		conversation.unanswered = prompts
		self.core.registry.save()

	def mark(self, conversation: Conversation) -> None:
		""" Has the prompts of a turn about to be cut told again by the next `tell_again`. """
		if conversation.unanswered:
			self.cut[conversation.id] = conversation.unanswered

	def on_session_died(self, session: Session) -> None:
		""" Starts again the Claude Code of the conversation her voice talks to, or of a turn it cut, told again once. """
		core, conversation = self.core, session.conversation
		if core.sessions.get(conversation.id) is not session:
			return
		core.lost(session)
		core.tools.revoke(conversation.id)
		cut = bool(conversation.unanswered) and not conversation.parent and conversation.id not in self.retried
		if conversation.id in core.sisters.waiting_sisters:
			core.sisters.finish_sister(conversation, "The session stopped unexpectedly.")
		del core.sessions[conversation.id]
		core.permissions.forget(session)

		at_once = time.monotonic() - session.started_at < SESSION_RETRY_S
		if at_once or not cut:
			self.give_back(conversation)

		focused = conversation.id == core.registry.focused
		if not (focused or cut):
			LOG.warning("Claude Code of the conversation %s stopped by itself", conversation.id[:8])
			return

		if at_once:
			LOG.error("Claude Code stopped right after it started: it is not started again before the next prompt")
			return

		LOG.warning("Claude Code of the conversation %s stopped by itself: starting it again", conversation.id[:8])
		core.session_of(conversation)
		if focused:
			PEER.send(to_face.SessionLost())
		if cut:
			self.retried.add(conversation.id)
			self.mark(conversation)
			self.tell_again()


# Functions
def plain(prompt: str) -> str:
	""" What tells a prompt from another wherever it is read: without the files of its pictures, its white space made even.

	>>> plain("Ajoute :\\r\\n\\tun prestige (pictures: a.png)") == plain("Ajoute :\\n    un prestige")
	True
	"""
	return " ".join(prompt.partition(PICTURES)[0].split())

