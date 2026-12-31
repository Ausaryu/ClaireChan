""" What the hub asks of the machine that holds a conversation it forks or rewinds before one of its prompts, and the answer. """
# Imports
from typing import Literal

import msgspec

# Constants
type Action = Literal["restore", "create", "delete", "kept"]
""" What becomes of a file the conversation changed: put back as it was, created again, deleted, or left as it is,
something else having changed it since. """


# Classes
class Branch(msgspec.Struct, frozen=True, tag_field="kind", tag="branch"):
	""" Cut the session of a conversation before the prompt `text`, which the hub sent it `at`: the files changed since are listed,
	and with `cut` a new session is made of what came before, `restore` putting those files back. """
	conversation: str
	request: str
	session: str
	account: str
	title: str
	text: str
	at: float
	cut: bool = False
	restore: bool = False


class FileChange(msgspec.Struct, frozen=True):
	path: str
	action: Action


class Branched(msgspec.Struct, frozen=True, tag_field="kind", tag="branched"):
	""" The answer to the `branch` request of the same `request`. """
	request: str
	session: str = ""
	""" The new session, which holds what came before the prompt, empty when none was made. """
	exact: bool = False
	""" Whether the session can be cut there: a new one is told the history otherwise. """
	files: list[FileChange] = []
	backup: str = ""
	""" The folder of the machine that keeps the files as they were before being put back. """
	error: str = ""

