""" What the hub tells the PC of a round table. """
# Imports
import msgspec


# Classes
class Concluded(msgspec.Struct, frozen=True, tag_field="kind", tag="table_concluded"):
	""" The synthesis of a round table is ready, which the user decides from. """
	conversation: str
	""" The one that moderates it, which tells the user itself when her voice talks to it. """
	title: str
	recommendation: str

