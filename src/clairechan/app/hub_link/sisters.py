""" What the hub is told of a sister session of the PC, and asks of it: what it runs with, and what fills its context. """
# Imports
import threading
from collections.abc import Callable, Iterable
from functools import partial
from typing import TYPE_CHECKING, assert_never

from clairechan.app.hub_link.shell_tasks import transcript_of
from clairechan.app.sessions.remote.measure import measure_copy
from clairechan.claude_code import background, terminal
from clairechan.conversations.registry import Conversation, folder_of
from clairechan.hub_protocol import sister_jobs, sisters, to_hub, to_runner
from clairechan.hub_protocol.connection import images_of
from clairechan.hub_protocol.events import with_pictures
from clairechan.hub_protocol.receipts import Taken, Untaken
from clairechan.hub_protocol.sisters import job_of
from clairechan.i18n import tr
from clairechan.link import PEER, to_core, to_face

if TYPE_CHECKING:
	from clairechan.app.hub_link.bridge import HubBridge

# Constants
type Asked = (
	to_runner.ChildPrompt | to_runner.Model | to_runner.Promote | to_runner.Stop | to_runner.Background | to_runner.Context
	| to_runner.Verdict
)
""" What the hub asks of a sister session, as of any conversation. """
type Told = to_core.Child | to_core.ChildRefused | to_core.AgentsLogged | to_core.BotActs | Taken | Untaken


# Classes
class Teller(sisters.Teller):
	""" The PC's, which keeps the sister sessions with all of their steps, and measures their context. """

	def on_held(self, kept: dict[str, list[str]], children: Iterable[to_hub.Child]) -> None:
		""" Takes what the hub keeps, told each time the connection opens, and sends it what it missed. """
		self.kept = kept
		for child in children:
			self.tell(child)

	def opened(self, conversation_id: str, child: to_hub.Child | None, tell: Callable[[to_hub.Context], None]) -> None:
		""" The hub asks for a sister session's context as a client opens it, which may not have run since the app started,
		as after a reboot of the PC: it is told what it runs with, and measured when followed. """
		self.send(self.with_choice(to_hub.Child(conversation=conversation_id)))
		if child:
			# The copy takes none of the child's settings by itself, its window among them
			env = self.pool.environment_of(child.session)
			settings = background.settings_of(job_of(conversation_id), env)
			copy = partial(measure_copy, child.session, folder_of(child.cwd), env, tell, ["--settings", settings] if settings else [])
			threading.Thread(target=copy, daemon=True, name="context").start()


# Functions
def on_verdict(bridge: HubBridge, message: to_runner.Verdict) -> None:
	""" Answers a permission request from another device: one of her conversations', which her face then stops asking,
	or a sister session's. """
	if not bridge.core.registry.get(message.conversation):
		on_message(bridge, message)
		return
	answer = bridge.core.permissions.answer_by_id
	number = answer(message.conversation, message.request, allowed=message.allowed, answers=message.answers)
	if number is not None:
		bridge.settled.emit(number)


def on_context(bridge: HubBridge, message: to_runner.Context) -> None:
	""" Tells the hub what fills the context of a sister session, or of one of her conversations whose session is closed,
	as after a restart of the PC: it may have been compacted since the hub was last told. """
	conversation = bridge.core.registry.get(message.conversation)
	if not conversation:
		on_message(bridge, message)
	elif found := transcript_of(bridge, conversation.id):
		transcript, folder = found
		env, tell = bridge.core.pool.environment_of(transcript.stem), partial(bridge.link.tell, conversation.id)
		options = conversation.choice.options(bridge.core.listener.config.model)
		copy = partial(measure_copy, transcript.stem, folder_of(folder), env, tell, options)
		threading.Thread(target=copy, daemon=True, name="context").start()


def on_message(bridge: HubBridge, message: Asked) -> None:
	""" Has her face, which holds the terminals of the sister sessions, do what the hub asks of one. A choice restarts it:
	typed into it, `/model` and `/effort` would change the defaults of its account too. """
	conversation_id, entry = message.conversation, bridge.known.get(message.conversation)
	# The same message makes one of her conversations a sister session, and a sister session a conversation
	if isinstance(message, to_runner.Promote) and entry and not entry.child and (held := bridge.core.registry.get(conversation_id)):
		if bridge.core.pool.find(held.account).engine == "codex":
			free(bridge, held)
			return
		bridge.told.discard(conversation_id)
		bridge.core.forget(conversation_id)
		PEER.send(to_face.MakeChild(conversation=entry))
		return
	if not (child_id := job_of(conversation_id)) or (entry and not entry.child):
		if isinstance(message, to_runner.ChildPrompt) and message.id:
			why = tr("The PC has no such sister session.", "Le PC n'a pas cette session sœur.")
			bridge.link.send(Untaken(prompt=message.id, text=why))
		return

	match message:
		case to_runner.ChildPrompt():
			type_into(bridge, child_id, message)
		case to_runner.Verdict(request=request, allowed=allowed, answers=answers):
			PEER.send(to_face.AnswerChild(id=child_id, request=request, allowed=allowed, answers=answers))
		case to_runner.Promote():
			PEER.send(to_face.ReleaseChild(id=child_id))
		case to_runner.Stop():
			PEER.send(to_face.PressChild(id=child_id, key=terminal.ESCAPE))
		case to_runner.Background():
			PEER.send(to_face.PressChild(id=child_id, key=terminal.BACKGROUND))
		case to_runner.Model(model=model, effort=effort, autocompact=window, account=account):
			if model or effort or window or account:
				PEER.send(to_face.RestartChild(id=child_id, model=model, effort=effort, window=window, account=account))
		case to_runner.Context():
			known = bridge.child_sessions.get(conversation_id)
			bridge.teller.opened(conversation_id, known, lambda told: bridge.link.tell(conversation_id, told))
		case _:
			assert_never(message)


def free(bridge: HubBridge, conversation: Conversation) -> None:
	""" Makes a Codex sister session a conversation like the others, which has all of her tools and reports to nobody:
	its session starts again, unless it runs a turn. """
	live = bridge.core.sessions.get(conversation.id)
	if conversation.parent and live and live.occupied:
		bridge.link.tell(conversation.id, to_hub.Failed(text=str(sister_jobs.StillWorksError()), works=True))
		return

	if conversation.parent:
		conversation.parent = ""
		bridge.core.registry.save()
		if live:
			bridge.core.drop(live)
		bridge.core.session_of(conversation)
	bridge.adopt(conversation)


def type_into(bridge: HubBridge, child_id: str, message: to_runner.ChildPrompt) -> None:
	entry, typed = bridge.known.get(message.conversation), with_pictures(message.text, images_of(message.images))
	if entry and not sisters.account_of(message.conversation, bridge.core.pool):
		# Its job is gone, as a restart of the PC may leave it: it starts again on its session, then takes the message
		PEER.send(to_face.MakeChild(conversation=entry, text=typed, prompt=message.id))
	else:
		PEER.send(to_face.TellChild(id=child_id, text=typed, prompt=message.id, ago=message.ago))


def on_face(bridge: HubBridge, message: Told) -> None:
	""" Tells the hub what her face says of the sister sessions, of her agents and of the Discord bot. """
	match message:
		case to_core.Child():
			bridge.on_child(message)
		case to_core.ChildRefused(conversation=conversation_id, text=text, works=works):
			bridge.link.tell(conversation_id, to_hub.Failed(text=text, works=works))
		case Taken() | Untaken():
			bridge.link.send(message)
		case to_core.AgentsLogged():
			bridge.tell_agent_usage()
		case to_core.BotActs():
			bridge.bot.tell(message)
		case _:
			assert_never(message)


def promote(bridge: HubBridge, child: to_core.Child) -> None:
	""" Makes a sister session whose process ended one of the PC's conversations, resumed on the account that holds it,
	at once: the sessions that write to it go on doing so under the name its transcript keeps. """
	bridge.child_sessions.pop(child.conversation, None)
	if conversation := bridge.taken(child.conversation):
		pool = bridge.core.pool
		conversation.account = bridge.teller.accounts.get(conversation.id) or pool.holder_of(conversation.session).name
		conversation.peers = True
		# What the hub is told too: with another choice, its next prompt would start the session again
		if flags := sisters.flags_of(child.id, pool):
			conversation.choice = background.whole_choice(flags)
		bridge.core.registry.save()
		bridge.link.send(to_hub.Adopt(conversation=conversation.id, title=conversation.title, runs=conversation.choice))
		bridge.on_session(conversation)
		bridge.core.session_of(conversation)

