""" What the hub shows at a glance: the sessions the user runs by hand on the machines, the conversations that wait for them,
and what they chose to be told and to have done. """
# Imports
from typing import Literal

import msgspec

# Constants
type Why = Literal["asked", "reply", "failed"]
type Doing = Literal["busy", "waiting", "idle", "ended"]


# Classes
class OwnSession(msgspec.Struct, frozen=True, omit_defaults=True):
	""" A session the user started by hand in a terminal or an editor. """
	id: str
	title: str
	state: Doing
	""" "waiting" for a permission or an answer in its terminal, "ended" once nothing runs it. """
	since: float
	""" When it took that state, in Unix seconds. """
	cwd: str = ""
	engine: Literal["claude", "codex"] = "claude"


class OwnSessions(msgspec.Struct, frozen=True, tag_field="kind", tag="own_sessions"):
	""" Those of a runner's machine, told each time one changes. """
	sessions: list[OwnSession]


class ReadSession(msgspec.Struct, frozen=True, tag_field="kind", tag="read_session"):
	""" The hub asks for the last steps of one of them, by its id. """
	request: str
	session: str


class SessionSteps(msgspec.Struct, frozen=True, tag_field="kind", tag="session_steps"):
	""" The answer to the `read_session` of the same `request`, without a `session` when the machine has it no more. """
	request: str
	session: OwnSession | None
	account: str
	""" The account that can go on with it, empty when Claire has none there. """
	events: list[dict[str, object]]
	""" Its last steps, as a conversation's history holds them. """
	cut: bool
	""" Whether it has older ones. """


class Awaiting(msgspec.Struct, frozen=True):
	""" A conversation that waits for the user. """
	why: Why
	""" A permission or a question, a reply not read yet, or a turn that failed. """
	since: float


class Choices(msgspec.Struct, frozen=True, omit_defaults=True):
	""" What the user chose for every machine. """
	tell_account: bool = True
	""" Whether they are told a machine went to another account by itself. """
	tell_quota: bool = True
	""" Whether they are told a window of an account is nearly full, then free again. """
	resume: bool = False
	""" Whether a conversation its plan's limits stopped goes on by itself once they reset. """


class Overview(msgspec.Struct, frozen=True, tag_field="kind", tag="overview", omit_defaults=True):
	""" All of it, as the clients are told it each time it changes. """
	sessions: dict[str, list[OwnSession]] = {}
	""" By machine, those of the connected ones. """
	awaiting: dict[str, Awaiting] = {}
	""" By conversation. """
	choices: Choices = Choices()


class Alert(msgspec.Struct, frozen=True, tag_field="kind", tag="alert", omit_defaults=True):
	""" Something about the accounts the clients word in their own language, also sent as a notification. """
	what: Literal["account", "full", "free"]
	account: str
	left: str = ""
	""" The account the machine was on before. """
	machine: str = ""
	window: str = ""
	used: float = 0.0


class Seen(msgspec.Struct, frozen=True, tag_field="kind", tag="seen"):
	""" The user reads the conversation, which then waits for them no more unless it asks something. """
	conversation: str


class Choose(msgspec.Struct, frozen=True, tag_field="kind", tag="choose"):
	choices: Choices

