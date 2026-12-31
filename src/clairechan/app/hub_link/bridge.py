""" The PC runs the phone's conversations in its own sessions and shares spoken and typed turns with the hub. """
# Imports
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, assert_never

import msgspec
import stouputils as stp
from PySide6.QtCore import QObject, Signal
from stouputils.typing import JsonDict

from clairechan.app import loop
from clairechan.app.hub_link import discord, machine, shell_tasks, sisters, waking
from clairechan.app.hub_link.link import MACHINE, HubLink
from clairechan.app.hub_link.prompts import adopted, follow, on_choice, post_of, receipts, stop, take_prompt, took_sent, unqueue
from clairechan.app.permissions import Permissions
from clairechan.app.sessions.session import Session
from clairechan.claude_code import NOTES_OPEN, PROJECTS, hooks, transcripts
from clairechan.conversations import usage_log
from clairechan.conversations.accounts import Account, Pool
from clairechan.conversations.registry import Conversation, Registry, folder_of
from clairechan.engines.codex_process import account_list
from clairechan.engines.sign_in import SignIns
from clairechan.hub_protocol import shell_asks, to_hub, to_runner
from clairechan.hub_protocol.events import STOPPED, echoes
from clairechan.hub_protocol.sisters import conversation_of
from clairechan.i18n import tr
from clairechan.link import PEER, to_core, to_face

if TYPE_CHECKING:
	# Imported at run time, the audio libraries of `Listener` set COM's thread mode before `voice.mixer` can, which fails the start
	from clairechan.app.sessions.cut import CutTurns
	from clairechan.voice.listener import Listener


# Classes
class Core(Protocol):
	""" What the bridge needs of the app's core. """
	registry: Registry
	sessions: dict[str, Session]
	listener: Listener
	permissions: Permissions
	pool: Pool
	cut: CutTurns

	def session_of(self, conversation: Conversation, account: Account | None = None) -> Session: ...

	def forget(self, conversation_id: str) -> None: ...

	def clear(self, conversation_id: str, session_id: str) -> None: ...

	def drop(self, session: Session) -> None: ...

	def listen_to(self, conversation: Conversation) -> None: ...

	def detach(self) -> None: ...

	def matrix_tree(self) -> JsonDict: ...

	def appearance(self) -> to_hub.Appearance: ...

	def set_switch(self, path: str, *, on: bool) -> None: ...


@stp.inheritable
class HubBridge(QObject):
	""" Carries out in her sessions what the hub asks of the PC, and tells the hub what her conversations do. """
	settled = Signal(int)
	""" A permission request her face asks was answered on another device: the number her face was given. """

	def __init__(self, link: HubLink, core: Core) -> None:
		super().__init__()
		self.link, self.core = link, core
		self.from_hub: dict[str, list[str]] = {}
		""" The prompts the hub sent each conversation, whose turns it already knows of. """
		self.remote: set[str] = set()
		""" The conversations whose running turn came from the hub. """
		self.told: set[str] = set()
		""" The conversations whose session here was told their history. """
		self.known: dict[str, to_runner.Listed] = {}
		""" The hub's conversations, by their id, as it tells them: the PC's voice lists and picks them too. """
		self.held: dict[str, list[tuple[int, str]]] = {}
		""" The prompts said during each conversation's turn, by their number, kept until the turn's next step. """
		self.written: dict[str, list[tuple[str, str]]] = {}
		""" The prompts the app wrote itself into each conversation, with who wrote them, until their turn starts. """
		self.numbers, self.sign_ins, self.voice = 0, SignIns(), ""
		""" The conversation the hub was last told her `voice` talks to, empty while it is blank. """
		self.child_sessions: dict[str, to_hub.Child] = {}
		""" Each child session with all of its steps, by its conversation's id. """
		self.machine = machine.Machine(self)
		""" The PC's terminals, tokens and accounts, followed as a runner follows those of its machine. """
		self.teller, self.bot = sisters.Teller(link.send, core.pool), discord.BotTeller(link)
		link.received.connect(self.on_message)
		link.opened.connect(self.adopt_all)

	def on_message(self, message: to_runner.Message) -> None:
		match message:
			case to_runner.Prompt(conversation=conversation_id, text=to_runner.CLEAR):
				self.told.discard(conversation_id)
				self.core.clear(conversation_id, message.session)
			case to_runner.Prompt():
				take_prompt(self, message)
			case to_runner.Model(conversation=conversation_id) if conversation := self.core.registry.get(conversation_id):
				on_choice(self, conversation, message)
			case to_runner.Verdict():
				sisters.on_verdict(self, message)
			case to_runner.Rename(conversation=conversation_id) if conversation := self.core.registry.get(conversation_id):
				conversation.title = message.title
				self.core.registry.save()
			case to_runner.Forget(conversation=conversation_id):
				self.told.discard(conversation_id)
				self.core.forget(conversation_id)
			case to_runner.Focus(conversation=""):
				self.core.detach()
			case to_runner.Focus(conversation=wanted) if conversation := self.core.registry.get(wanted) or self.taken(wanted):
				self.core.listen_to(conversation)
			case to_runner.Conversations() | to_runner.Conversation() | to_runner.CopyWanted() | to_runner.Carried():
				self.on_copies(message)
			case to_runner.Deleted(conversation=conversation_id):
				self.known.pop(conversation_id, None)
				self.child_sessions.pop(conversation_id, None)
				self.teller.kept.pop(conversation_id, None)
			case to_runner.Held(steps=kept):
				self.teller.on_held(kept, self.child_sessions.values())
			case to_runner.Stop(conversation=conversation_id) if conversation := self.core.registry.get(conversation_id):
				stop(self, conversation)
			case to_runner.Context(conversation=conversation_id):
				session.measure() if (session := self.core.sessions.get(conversation_id)) else sisters.on_message(self, message)
			case to_runner.Background(conversation=conversation_id) if session := self.core.sessions.get(conversation_id):
				session.background()
			case to_runner.ChildPrompt() | to_runner.Model() | to_runner.Promote() | to_runner.Stop() | to_runner.Background():
				sisters.on_message(self, message)
			case to_runner.MatrixSet(path=path, on=on):
				self.core.set_switch(path, on=on)
			case to_runner.Unqueue(conversation=conversation_id, key=key) if conversation := self.core.registry.get(conversation_id):
				unqueue(self, conversation, key)
			case to_runner.SignIn():
				loop.submit(self.sign_ins.handle(message, self.core.pool, self.signed_in))
			case to_runner.Prefer() | to_runner.Limits() | to_runner.ReadSession():
				self.machine.on_message(message)
			case to_runner.Tasks():
				shell_tasks.answer(self, message)
			case to_runner.Wake(to=to):
				waking.wake(self.core, to)
			case to_runner.Concluded(title=title, recommendation=said) if message.conversation != self.core.registry.focused:
				PEER.send(to_face.Background(title=tr(f"Round table {title}", f"Table ronde « {title} »"), reply=said, failed=False))
			case (
				to_runner.Rename() | to_runner.Focus() | to_runner.Unqueue() | to_runner.Copy() | to_runner.Carry() | to_runner.Video()
				| to_runner.Locate() | to_runner.Reveal() | to_runner.Copied() | to_runner.Uncopy() | shell_asks.Ask()
				| to_runner.McpAnswer() | to_runner.McpCall() | to_runner.Transcribe() | to_runner.Followed() | to_runner.Concluded()
				| to_runner.Branch() | to_runner.Meet() | to_runner.KeptTranscripts() | to_runner.Browse()
			):
				pass  # Of a conversation the PC does not hold, or kept and answered by the link before it reaches the Qt thread
			case _:
				assert_never(message)

	def on_copies(self, message: to_runner.Conversations | to_runner.Conversation | to_runner.CopyWanted | to_runner.Carried) -> None:
		""" Follows the hub's list of conversations, has the copies it asks for brought up to date, and makes the PC's
		a conversation that moved to it with its copy, which her session resumes. """
		match message:
			case to_runner.Conversations(conversations=entries):
				self.known = {entry.id: entry for entry in entries}
				# The sessions started in a terminal of the PC, which her app follows nowhere else
				for entry in self.known.values():
					if entry.runner == MACHINE and not entry.child and not self.core.registry.get(entry.id):
						self.copy(entry.id)
			case to_runner.Conversation():
				self.known[message.id] = message
			case to_runner.CopyWanted(conversation=conversation_id):
				self.copy(conversation_id)
			case to_runner.Carried(conversation=conversation_id, session=session, cwd=cwd):
				title = self.known[conversation_id].title if conversation_id in self.known else ""
				conversation = self.core.registry.adopt(conversation_id, title, session, cwd, post=post_of(self, conversation_id))
				conversation.session, conversation.cwd = session, cwd
				self.core.registry.save()
			case _:
				assert_never(message)

	def copy(self, conversation_id: str) -> None:
		""" Has the hub's copy of a conversation the PC holds brought up to date: one of hers, a child session's or a terminal's. """
		if found := shell_tasks.transcript_of(self, conversation_id):
			self.link.copy_later(conversation_id, *found)

	def others(self) -> list[to_runner.Listed]:
		""" The hub's conversations that are not the PC's yet, the last used first. """
		return sorted(
			(entry for entry in self.known.values() if not entry.child and not self.core.registry.get(entry.id)),
			key=lambda entry: -entry.updated,
		)

	def taken(self, conversation_id: str) -> Conversation | None:
		""" A conversation of the hub, made the PC's, None when the hub never told it. """
		return self.take(entry) if (entry := self.known.get(conversation_id)) else None

	def take(self, entry: to_runner.Listed) -> Conversation:
		""" A conversation of the hub, made the PC's: its session and folder kept, so that it resumes where it ran. """
		conversation = self.core.registry.adopt(entry.id, entry.title, entry.session, entry.cwd, entry.account, int(entry.post or 0))
		follow(self.core, conversation, entry)
		return conversation

	def take_back(self, conversation: Conversation) -> None:
		""" Readies a conversation another machine holds for the prompt the PC is about to send it, as a move to the PC would:
		the copy of it the hub passed on put where her session resumes it, when it holds more than the PC's own transcript,
		the session started again if it ran, and the PC's files sent whole to the hub from then on. """
		live = self.core.sessions.get(conversation.id)
		if (entry.runner if (entry := self.known.get(conversation.id)) else "") in ("", MACHINE) or (live and live.occupied):
			return
		# What was sent belongs to the loop, where `lost` walks it
		self.link.loop.call_soon_threadsafe(self.link.copier.sent.pop, conversation.id, None)

		folder, copy = self.link.mirror.files(conversation.id), self.link.mirror.transcript(conversation.id)
		if not folder or not copy or self.link.mirror.meta(conversation.id).cut:
			return
		projects = live.account.projects if live else PROJECTS
		if (own := transcripts.sessions(copy.stem, projects)) and own[0].stat().st_size >= copy.stat().st_size:
			return

		transcripts.place(copy.stem, folder, projects, folder_of(conversation.cwd))
		conversation.session = copy.stem
		self.core.registry.save()
		if live:
			self.core.drop(live)

	def adopt_all(self) -> None:
		""" Tells the hub the prompts and the conversations the PC holds, each time the connection opens. """
		self.link.send(receipts(self.core.registry.conversations))
		self.link.resend()
		for conversation in self.core.registry.conversations:
			if not conversation.blank:
				self.adopt(conversation)
				self.copy(conversation.id)
		self.tell_matrix()
		self.tell_appearance()
		self.tell_agent_usage()
		self.link.send(account_list(self.core.pool))
		self.on_focus()
		self.machine.refresh()

	async def signed_in(self, message: to_hub.SignInStatus | to_hub.Accounts) -> None:
		self.link.send(message)

	def tell_agent_usage(self) -> None:
		""" Sends the hub what each background agent used, which its consumption page shows with the turns of the conversations. """
		self.link.send(to_hub.Agents(agents=usage_log.for_hub()))

	def tell_appearance(self) -> None:
		""" Sends the hub her name and the face of her skin, which the phones show in place of Claire's. """
		self.link.send(self.core.appearance())

	def tell_matrix(self) -> None:
		""" Sends the hub the whole tool matrix, which the PC owns, and the tools it leaves to the other machines. """
		self.link.send(msgspec.convert(self.core.matrix_tree() | {"remote": self.link.offered()}, to_hub.Matrix))

	def on_focus(self) -> None:
		current = self.core.registry.current()
		self.voice = "" if current.blank else current.id
		if self.voice:
			self.adopt(current)
			if current.session:
				self.on_session(current)
		self.link.send(to_hub.Focus(conversation=self.voice))

	def on_child(self, child: to_core.Child) -> None:
		""" Tells the hub what a child session her face follows did since the last time, all of it kept to be told on reconnection. """
		if child.state == "released":
			sisters.promote(self, child)
			return
		conversation_id = conversation_of(child.id)
		known = before.events if (before := self.child_sessions.get(conversation_id)) else []
		self.child_sessions[conversation_id] = told = to_hub.Child(
			conversation=conversation_id, title=child.name, state=child.state, session=child.session, cwd=child.cwd,
			events=known[:child.start] + child.events, asked=child.asked,
		)
		self.teller.tell(told)
		self.link.writer.end(conversation_id)
		if child.state != "running":
			self.copy(conversation_id)
		elif found := shell_tasks.transcript_of(self, conversation_id):
			shell_tasks.tell_live(self, conversation_id, found[0])

	def adopt(self, conversation: Conversation) -> None:
		self.link.send(adopted(conversation))

	def on_hook(self, conversation: Conversation, event: hooks.Event) -> bool:
		""" Tells the hub a turn's prompt when it came another way than the hub, sends the prompts held for the turn at its next
		step, and has the conversation's copy brought up to date once it ended. The rest of the turn is told by its session.
		Says whether the turn that ends came from the hub, which her face then does not announce on the PC. """
		match event:
			case hooks.UserPromptSubmit(prompt=prompt):
				self.on_prompt(conversation, prompt)
			case hooks.PreToolUse() | hooks.Stop() | hooks.StopFailure():
				self.release(conversation)
			# A /compact asked for is no turn of the model: no hook but this one ends it
			case hooks.PostCompact(trigger=trigger) if trigger != "auto":
				self.release(conversation)
				sent = self.from_hub.get(conversation.id, [])
				self.from_hub[conversation.id] = [text for text in sent if not text.startswith("/compact")]
			case (
				hooks.PostToolUse() | hooks.PostToolUseFailure() | hooks.MessageDisplay() | hooks.PostCompact() | hooks.SubagentStart()
				| hooks.SubagentStop() | hooks.PreCompact() | hooks.PermissionRequest()
			):
				# What the turn does, which its session tells
				pass
			case _:
				assert_never(event)
		if event.transcript_path and not isinstance(event, hooks.MessageDisplay):
			shell_tasks.tell_live(self, conversation.id, Path(event.transcript_path))
		if isinstance(event, hooks.Stop) and event.transcript_path:
			self.link.copy_later(conversation.id, Path(event.transcript_path), event.cwd)
		return isinstance(event, hooks.TurnEnd) and conversation.id in self.remote

	def on_prompt(self, conversation: Conversation, prompt: str) -> None:
		""" Tells the hub a prompt that came another way than the hub, with who wrote it when the app did. """
		if took_sent(self.from_hub.get(conversation.id, []), prompt):
			self.remote.add(conversation.id)
			return

		self.remote.discard(conversation.id)
		self.adopt(conversation)
		if conversation.id == self.core.registry.focused != self.voice:
			self.voice = conversation.id
			self.link.send(to_hub.Focus(conversation=conversation.id))
		prompt = prompt.split(NOTES_OPEN)[0]
		heard = self.core.listener.corrector.heard_as(prompt)
		if found := next((item for item in self.written.get(conversation.id, []) if echoes(prompt, item[0])), None):
			self.written[conversation.id].remove(found)
		self.link.tell(conversation.id, to_hub.Prompt.of(prompt, found[1] if found else "", heard))

	def expect(self, conversation: Conversation, text: str, origin: str) -> None:
		""" Keeps who wrote a prompt the app sends, such as `child` for a child's report: the hub shows it apart from the user's. """
		self.written.setdefault(conversation.id, []).append((text, origin))

	def hold(self, conversation: Conversation, text: str) -> None:
		""" Keeps a prompt said during a turn until the turn's next step, and shows it on the hub, which may cancel it until then. """
		self.numbers += 1
		self.held.setdefault(conversation.id, []).append((self.numbers, text))
		self.adopt(conversation)
		self.link.tell(conversation.id, to_hub.Waiting(text=text, key=self.numbers))

	def release(self, conversation: Conversation) -> None:
		""" Sends the session the prompts held for it, which Claude Code takes at its next step. """
		for _number, text in self.held.pop(conversation.id, []):
			self.core.session_of(conversation).send(text)

	def on_stopped(self, conversation: Conversation, *, told: bool = False) -> None:
		""" Ends on the hub a turn that stopped, unless its engine `told` it, and drops what was held for it. """
		self.held.pop(conversation.id, None)
		self.written.pop(conversation.id, None)
		if not told:
			self.link.tell(conversation.id, to_hub.Failed(text=STOPPED))

	def on_session(self, conversation: Conversation) -> None:
		self.link.tell(conversation.id, to_hub.Session(session=conversation.session, account=conversation.next_account))

	def on_lost(self, conversation: Conversation) -> None:
		""" Ends on the hub a turn whose session stopped before it did, with the prompts held for it. """
		self.on_stopped(conversation, told=True)
		self.from_hub.pop(conversation.id, None)
		self.link.tell(conversation.id, to_hub.Died())

