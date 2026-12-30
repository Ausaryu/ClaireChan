""" What a page, or the session itself, asks of a conversation's terminal, which the hub hands on to its machine. """
# Imports
import msgspec


# Classes
class Opened(msgspec.Struct, frozen=True, tag_field="kind", tag="open"):
	""" The page shows the terminal at this size: started if there is none, and all it printed told. """
	lines: int
	columns: int


class Typed(msgspec.Struct, frozen=True, tag_field="kind", tag="type"):
	text: str


class Closed(msgspec.Struct, frozen=True, tag_field="kind", tag="close"):
	""" Ends the terminal. """


class Sudo(msgspec.Struct, frozen=True, tag_field="kind", tag="sudo"):
	""" The session has a command run as root, in a new terminal where the user types their password each time. """
	command: str


class Ran(msgspec.Struct, frozen=True):
	""" What became of a command run as root: its exit code and the end of its output, or no code and why it did not run. """
	command: str
	code: int | None
	output: str


type Asked = Opened | Typed | Closed
""" Everything a page asks of a terminal. """

