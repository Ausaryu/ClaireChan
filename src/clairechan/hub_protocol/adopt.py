""" How a machine tells the hub of a conversation the hub did not give it. """
# Imports
import msgspec

from clairechan.claude_code import Choice


# Classes
class Adopt(msgspec.Struct, frozen=True, tag_field="kind", tag="adopt"):
	""" The runner holds a conversation it started by itself, such as one the PC app's voice talks to, or made of a sister session. """
	conversation: str
	title: str = ""
	runs: Choice | msgspec.UnsetType = msgspec.UNSET
	""" What a sister session made a conversation goes on with, as its job on the machine keeps it, or that of a Discord post. """
	post: str | msgspec.UnsetType = msgspec.UNSET
	""" The post of a Discord forum the conversation answers in, by its id. """

