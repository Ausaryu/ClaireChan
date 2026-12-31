""" Resolve desktop conversations to engines and relay their events to the avatar, voice and hub. """
import logging
import time
import uuid
from functools import partial
from typing import TYPE_CHECKING

from clairechan.app.sessions import codex, forum_posts
from clairechan.app.sessions.forum_session import ForumSession
from clairechan.app.sessions.remote.typed_into import TypedSession
from clairechan.app.sessions.session import Session
from clairechan.app.sessions.stream import StreamSession
from clairechan.claude_code import Choice, hooks as claude_hooks, is_claude, peers, stream
from clairechan.claude_code.thinking import Thought
from clairechan.conversations import registry
from clairechan.conversations.accounts import Account
from clairechan.conversations.permission import ACTING_TOOLS
from clairechan.conversations.registry import Conversation
from clairechan.engines.codex_process import CodexProcess
from clairechan.engines.engine import Engine, Told
from clairechan.hub_protocol import to_hub
from clairechan.hub_protocol.handoff import handoff
from clairechan.hub_protocol.session_messages import started_by
from clairechan.link import PEER, to_face
from clairechan.paths import APP_DATA

if TYPE_CHECKING:
	from clairechan.app.core import Core

LOG = logging.getLogger("clairechan")
IDLE_CLOSE_S: float = 30 * 60.0
""" How long the session of a conversation her voice does not talk to may run nothing before it is closed. """
POST_CLOSE_S: float = 5 * 60.0
""" The same for that of a Discord post, of which there may be many. """


def session_tool(core: Core, session: Session, name: str, args: dict[str, object]) -> str | CodexProcess | None:
	conversation = session.conversation
	codex = session.process if isinstance(session, StreamSession) and isinstance(session.process, CodexProcess) else None
	if name == "child_session" and args.get("brief"):
		args["brief"] = f"{args['brief']}{started_by(registry.name(conversation), conversation.id)}"
	match name:
		case "child_session" if args["engine"] == "codex":
			return core.sisters.launch_sister(conversation.id, args)
		# The face starts these sisters, on the account told here
		case "child_session" | "dream":
			args["account"] = core.pool.for_sister(session.account.name).name
		case "model":
			model = str(args.get("model", ""))
			if model not in core.pool.models:
				raise ValueError("Choose a model available on this PC")
			return request_model(core, conversation, model)
		case "stop_all":
			core.tools.compactions.discard(conversation.id)
			if core.hub:
				core.hub.held.pop(conversation.id, None)
			session.stop()
			return "Stopping this conversation."
		case "agent_progress":
			progress = core.sisters.progress(conversation.id)
			if session.account.engine == "codex":
				return progress or "No sister sessions."
			args["session"] = conversation.session
			args["sisters"] = progress
		case _ if f"mcp__clairechan__{name}" in ACTING_TOOLS:
			return codex
		case "context" | "plan_usage":
			if codex:
				return codex
			args["session"] = conversation.session
			args["account"] = session.account.name
		case _:
			raise ValueError(f"Unknown session tool: {name}")
	return None


def pick_model(core: Core, conversation: Conversation, model: str) -> bool:
	if not any(a.engine == "codex" for a in core.pool.accounts):
		return False
	request_model(core, conversation, model)
	return True


def request_model(core: Core, conversation: Conversation, model: str) -> str:
	choice = Choice.offered(model, "").model
	if not choice:
		return "Invalid model"
	account = core.pool.find(conversation.account)
	if (account.engine == "claude") != is_claude(choice):
		provider = "Claude" if is_claude(choice) else "ChatGPT"
		PEER.send(to_face.ConfirmModel(conversation=conversation.id, provider=provider, model=choice))
		return f"Waiting for confirmation to switch to {provider} ({choice})."

	confirm_model(core, conversation.id, choice)
	return f"Selected {choice} for the next turn."


def confirm_model(core: Core, conversation_id: str, model: str) -> None:
	if conversation := core.registry.get(conversation_id):
		conversation.model = model
		core.registry.save()


def on_rate_limit(core: Core, session: Session, reset: int) -> None:
	""" Has the conversation of a turn that failed on its plan's limits go on with another Claude account, never with Codex,
	which only the user picks. Called once the hooks of that turn are all followed, as it replaces their session.
	`reset` is when the failure told that the limits reset, 0 when it told nothing of it. """
	conversation = session.conversation
	if core.sessions.get(conversation.id) is not session:
		return
	if conversation.parent or session.account.engine != "claude":
		core.cut.turn_over(session)
		return

	core.pool.exhaust(session.account.name, conversation.id, reset)
	if conversation.picked == session.account.name:
		conversation.picked = ""
	if core.hub:
		core.hub.machine.rotate()
	account = core.pool.for_model(core.pool.seated(session.account.name), "", conversation.picked)
	if account == session.account:
		core.cut.turn_over(session)
		return

	core.drop(session)
	fresh = core.session_of(conversation)
	history = handoff(core.turns.get(conversation.id, [])) if not conversation.session else ""
	core.cut.tell(conversation, conversation.unanswered, history)
	PEER.send(to_face.AccountSwitched(account=fresh.account.name))


def on_thought(core: Core, conversation_id: str, thought: Thought) -> None:
	""" Tells the hub the reasoning read in the transcript of a session, but for a headless one, whose engine tells it. """
	session = core.sessions.get(conversation_id)
	if session and not isinstance(session, StreamSession):
		session.happened.emit(session, to_hub.Thought(text=thought.text))


def on_stuck(core: Core, session: Session, screen: str) -> None:
	""" Shows what holds the hidden screen of a session: on her face for the conversation her voice talks to,
	else in its thread on the hub. The session goes on trying. """
	if session.conversation.id == core.registry.focused:
		PEER.send(to_face.SessionStuck(screen=screen))
	elif core.hub:
		said = f"Claude Code did not take this message yet. Its screen shows:\n\n```\n{screen}\n```"
		core.hub.link.tell(session.conversation.id, to_hub.Said(text=said))


def account_for(core: Core, conversation: Conversation) -> Account:
	""" A sister stays on Codex until a Claude model is picked for it. Ordinary conversations change accounts at their limits. """
	if conversation.parent and not is_claude(conversation.model):
		if not any(entry.engine == "codex" for entry in core.pool.accounts):
			raise ValueError("This sister needs a ChatGPT account")
		return core.pool.choose(conversation.account, engines=("codex",))
	if conversation.post:
		return forum_posts.account_for(core, conversation)
	preferred = conversation.account if conversation.session else core.pool.preferred or conversation.account
	return core.pool.for_model(core.pool.seated(preferred), conversation.model, conversation.picked)


def leaves(core: Core, session: Session) -> bool:
	""" Whether the turns moved off the account a session runs on, which it leaves once its background commands ended. """
	conversation, account = session.conversation, session.account
	# The terminals took its account over or left it, whose login then moved to another folder
	displaced = account != core.pool.find(account.name)
	kept = conversation.picked or conversation.parent or core.pool.seated(account.name) == account.name
	return (displaced or not kept) and "tasks" not in conversation.pending


def start_sessions(core: Core) -> None:
	focused = core.focused()
	# A scheduled prompt or another session's message only comes to a session that runs, and the tasks ended with the app
	for conversation in core.registry.conversations:
		if conversation.pending == "prompts" or conversation.awaited:
			session_of(core, conversation)
		conversation.pending = conversation.pending.replace("tasks", "")

	others = {a.name: a for a in core.pool.accounts if a.engine != focused.account.engine}
	if not others:
		return

	for conversation in core.registry.conversations:
		if not (conversation.parent or conversation.post) and conversation.next_account in others and conversation.session:
			session_of(core, conversation, others[conversation.next_account])
			return

	account = others.get(core.pool.preferred) or next(iter(others.values()))
	conversation = Conversation(str(uuid.uuid4()), account=account.name)
	core.registry.conversations.append(conversation)
	core.registry.save()
	session_of(core, conversation, account)


def ready_ids(core: Core) -> set[str]:
	ready = {
		s.account.engine: s.conversation.id
		for s in sorted(core.sessions.values(), key=lambda s: s.active_at) if not (s.conversation.parent or s.conversation.post)
	}
	if focused := core.sessions.get(core.registry.focused):
		ready[focused.account.engine] = focused.conversation.id
	return set(ready.values())


def close_idle(core: Core) -> None:
	""" Closes the sessions left aside that ran nothing for a while and expect nothing. """
	ready = ready_ids(core)
	for conversation_id, session in list(core.sessions.items()):
		kept = conversation_id in ready or session.occupied or session.conversation.pending or session.conversation.awaited
		if not kept and time.monotonic() - session.active_at > (POST_CLOSE_S if session.conversation.post else IDLE_CLOSE_S):
			core.drop(session)


def follow_peers(core: Core, conversation: Conversation, event: claude_hooks.Event) -> None:
	""" Keeps that a conversation got a message of another session, or wrote to one, whose answer then comes. """
	match event:
		case claude_hooks.UserPromptSubmit(prompt=prompt) if peers.received(prompt):
			core.registry.connect(conversation)
		case claude_hooks.PreToolUse(tool_name=peers.SEND):
			core.registry.connect(conversation)
		case _:
			pass


def hub_servers(core: Core) -> dict[str, dict[str, str]]:
	""" The hub's MCP servers her sessions take, none without a hub. """
	return core.hub.link.relay.servers if core.hub else {}


def session_of(core: Core, conversation: Conversation, account: Account | None = None) -> Session:
	""" The conversation's Claude Code, started on the account the pool chooses when it does not run. """
	live = core.sessions.get(conversation.id)
	if conversation.id == core.registry.focused:
		core.hooks.assistant = "" if conversation.parent or conversation.blank else conversation.id
	hand_off = conversation.id == core.hooks.assistant
	# Model and assistant changes must leave a running turn intact.
	if live:
		if live.occupied or (suits(live, conversation) and live.hand_off == hand_off and not leaves(core, live)):
			return live
		core.drop(live)

	account = account or account_for(core, conversation)
	if not (conversation.account == conversation.next_account == account.name):
		settle(core, conversation, account)
	session = core.sessions[conversation.id] = opened(core, conversation, account, hand_off=hand_off)
	return session


def opened(core: Core, conversation: Conversation, account: Account, *, hand_off: bool) -> Session:
	url = core.tools.urls["child"] if conversation.parent else core.tools.for_session(conversation.id)
	engine = StreamSession if core.engine.terminal and account.engine == "codex" else core.engine
	if conversation.post:
		# Before its first hook comes
		core.hooks.forums.watch(conversation.id, conversation.post)
		engine = ForumSession

	session = engine(
		conversation, account, core.hooks.url, url, core.listener.config, hub_servers(core), hand_off=hand_off,
		fork=in_terminal(core, conversation),
	)
	session.hub_listens = core.hub is not None
	if isinstance(session, ForumSession):
		session.forums = core.hooks.forums

	session.happened.connect(core.on_happened)
	session.stopped.connect(core.on_stopped)
	session.stuck.connect(partial(on_stuck, core))
	if isinstance(session, TypedSession):
		session.rested.connect(core.cut.on_rested)
	return session


def suits(session: Session, conversation: Conversation) -> bool:
	""" Whether a session runs on what was picked for its conversation. """
	return session.choice == conversation.choice and session.account.name == conversation.next_account


def in_terminal(core: Core, conversation: Conversation) -> bool:
	""" Whether the user has the session of the conversation open in a terminal of theirs. """
	return core.hub is not None and conversation.session in core.hub.machine.own.open


def forget_files() -> None:
	""" Removes the settings and prompts of the sessions a past run left, such as one that crashed. """
	(APP_DATA / "session_prompt.md").unlink(missing_ok=True)
	for file in (APP_DATA / "sessions").glob("*.*"):
		file.unlink(missing_ok=True)


def settle(core: Core, conversation: Conversation, account: Account) -> None:
	""" Has the conversation go on with the account its session starts on.
	The pick of another one ends, as that account does not run the model picked since. """
	if conversation.picked != account.name:
		conversation.picked = ""
	if conversation.account != account.name:
		core.registry.move(conversation, core.pool.find(conversation.account), account)
	else:
		core.registry.save()
	# One without a session yet is told with its first hook, once the hub adopted it
	if core.hub and conversation.session:
		core.hub.on_session(conversation)


def on_told(core: Core, engine: Engine[stream.Event] | CodexProcess, told: Told, left: list[str]) -> None:
	""" Hands what an engine told on the loop to its session, unless a restart or another account replaced it since. """
	session = core.sessions.get(engine.conversation)
	if not isinstance(session, StreamSession) or session.process is not engine:
		return
	if isinstance(engine, CodexProcess):
		codex.on_told(core, engine, session, told, left)
	else:
		session.on_told(told, left)

