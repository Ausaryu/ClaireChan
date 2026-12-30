""" The terminal of a conversation, as the pages, the hub and the machine that runs it tell one another of it. """
# Imports
import msgspec


# Classes
class Opened(msgspec.Struct, frozen=True, tag_field="kind", tag="open"):
	""" The page shows the terminal at this size, and is told all it printed. """
	lines: int
	columns: int
	new: bool = False
	""" Whether one starts if there is none, once the user asked for it: a password typed as its terminal ended reaches no shell. """


class Typed(msgspec.Struct, frozen=True, tag_field="kind", tag="type"):
	text: str


class Closed(msgspec.Struct, frozen=True, tag_field="kind", tag="close"):
	""" Ends the terminal. """


class Sudo(msgspec.Struct, frozen=True, tag_field="kind", tag="sudo"):
	""" The session has a command run as root, in a new terminal where the user types their password each time. """
	command: str


class Ran(msgspec.Struct, frozen=True):
	""" What became of a command run as root: its exit code and the end of its output, or no code and `why`. """
	command: str
	code: int | None
	output: str = ""
	why: str = ""


type Asked = Opened | Typed | Closed
""" Everything a page asks of a terminal. """


class Ask(msgspec.Struct, frozen=True, tag_field="kind", tag="shell"):
	""" What the hub hands on to the machine: what a page, or the session itself, asks of a terminal that starts in `cwd`. """
	conversation: str
	asked: Asked | Sudo
	cwd: str = ""


class Printed(msgspec.Struct, frozen=True, tag_field="kind", tag="shell"):
	""" What a terminal printed, `reset` when it is all of it, and whether it `ended`, told to the hub and on to the pages. """
	conversation: str
	text: str
	reset: bool = False
	ended: bool = False
	ran: Ran | None = None


class Shown(msgspec.Struct, frozen=True, tag_field="kind", tag="shell_asked"):
	""" Tells the pages that the session opens the terminal of its conversation, or has a command wait there for the password. """
	conversation: str
	new: bool = False
	""" Whether the terminal is to start if there is none. """

