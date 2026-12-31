""" What the hub asks of a sister session, which her face does on a thread of its own, and the priority of its process. """
# Imports
import logging
import threading
from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING, assert_never

import psutil

from clairechan.claude_code import Choice
from clairechan.conversations import accounts
from clairechan.hub_protocol import sister_jobs, sisters
from clairechan.hub_protocol.receipts import Taken, Untaken
from clairechan.link import to_core, to_face

if TYPE_CHECKING:
	from clairechan.face.actions.agents.children import Children

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
type Asked = (
	to_face.TellChild | to_face.PressChild | to_face.AnswerChild | to_face.ReleaseChild | to_face.RestartChild | to_face.MakeChild
)


# Functions
def later(children: Children, message: Asked) -> None:
	threading.Thread(target=do, args=(children, message), daemon=True).start()


def do(children: Children, message: Asked) -> None:
	""" Does what the hub asks of a sister session, and has the hub told why when it could not. """
	prompt, why, works = message.prompt if isinstance(message, to_face.TellChild | to_face.MakeChild) else "", "", False
	try:
		carry_out(children, message, accounts.Pool.held(accounts.FILE))
	except sister_jobs.RefusedError as error:
		why, works = str(error), isinstance(error, sister_jobs.StillWorksError)
	except Exception as error:
		LOG.exception("What the hub asked of a sister session failed")
		why = str(error) or type(error).__name__

	if prompt:
		children.changed.emit(Untaken(prompt=prompt, text=why) if why else Taken(prompts=[prompt]))
	elif why:
		conversation = message.conversation.id if isinstance(message, to_face.MakeChild) else sisters.conversation_of(message.id)
		children.changed.emit(to_core.ChildRefused(conversation=conversation, text=why, works=works))


def carry_out(children: Children, message: Asked, pool: accounts.Pool) -> None:
	match message:
		case to_face.TellChild(id=child_id, text=text, ago=ago):
			child = sister_jobs.tell(child_id, text, pool, ago)
			# Attaching starts again a child that has no process, at normal priority
			lower_priority(child_id)
			children.follow(child_id, child.name, config=child.config, quiet=True)
		case to_face.PressChild(id=child_id, key=key):
			sister_jobs.press(child_id, key, pool)
		case to_face.AnswerChild(id=child_id, request=request, allowed=allowed, answers=answers):
			sister_jobs.answer(child_id, request, pool, allowed=allowed, answers=answers)
		case to_face.ReleaseChild(id=child_id):
			released = sisters.conversation_of(child_id)
			sister_jobs.release(child_id, pool)
			children.changed.emit(to_core.Child(id=child_id, name="", state="released", conversation=released))
		case to_face.RestartChild(id=child_id, model=model, effort=effort, window=window, account=account):
			choice = Choice.offered(model, effort, autocompact=window)
			if account:
				lower_priority(move(children, child_id, account, choice, pool))
			elif choice != Choice():
				sister_jobs.restart(child_id, choice, pool)
				lower_priority(child_id)
		case to_face.MakeChild(conversation=conversation, text=text):
			options = children.options(conversation.autocompact, conversation.cwd)
			child_id = sister_jobs.start(conversation, pool, options)
			if text:
				child = sister_jobs.tell(child_id, text, pool)
				children.follow(child_id, child.name, config=child.config, quiet=True)
			lower_priority(child_id)
			# Told at rest: it is followed once it works
			children.changed.emit(to_core.Child(
				id=child_id, name=conversation.title, state=sisters.MADE_STATE, session=conversation.session, cwd=conversation.cwd,
			))
		case _:
			assert_never(message)


def move(children: Children, child_id: str, account: str, choice: Choice, pool: accounts.Pool) -> str:
	""" Has a sister session go on with another Claude account, watched there in place of where it ran, and gives its id there. """
	with sister_jobs.CHANGING:
		moved, child = sister_jobs.move(child_id, account, pool, choice)
		if moved == child_id:
			return moved
		children.unfollow(child_id)

	if child.awake:
		children.follow(moved, child.name, config=pool.find(account).config, quiet=True)
	else:
		# Nothing watches one at rest: the hub learns its account from this
		children.changed.emit(to_core.Child(id=moved, name=child.name, state="done", session=sisters.made()[moved].session))
	return moved


def lower_priority(child_id: str) -> None:
	""" Puts the child's `claude` at idle priority, which the daemon that started it left at normal, and so what it runs. """
	for process in psutil.process_iter(["cmdline"]):
		cmdline: list[str] = process.info["cmdline"] or []
		# A child started again on its conversation resumes it by its id or by the path of its transcript
		sessions = [cmdline[at + 1] for at, argument in enumerate(cmdline[:-1]) if argument in ("--session-id", "--resume")]
		if any(Path(session).stem.startswith(child_id) for session in sessions):
			# One that ended meanwhile must not keep the child it belonged to from being watched
			with suppress(psutil.NoSuchProcess):
				process.nice(getattr(psutil, "IDLE_PRIORITY_CLASS", 19))

