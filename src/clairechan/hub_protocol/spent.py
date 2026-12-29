""" The tokens a runner tells the hub that the sessions of its machine used. """
# Imports
import msgspec

from clairechan.conversations.token_log import Spent


# Classes
class Tokens(msgspec.Struct, frozen=True, tag_field="kind", tag="tokens"):
	""" What sessions of the machine used, terminals included, each in all for its day and model. """
	spent: list[Spent]

