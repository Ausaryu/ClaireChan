""" The texts Claude Code displays, put together from the pieces its `MessageDisplay` hooks post, a few lines each. """
# Imports
from itertools import count, takewhile

from clairechan.claude_code import hooks

# Constants
MESSAGES: int = 50
""" The most messages kept unfinished, the oldest dropped first: one whose turn was stopped never ends. """


# Classes
class Texts:
	""" The messages being written, by their id. Claude Code runs their hooks side by side: a piece may come before the one it follows.

	>>> def piece(index: int, delta: str, *, final: bool = False) -> hooks.MessageDisplay:
	... 	return hooks.MessageDisplay(session_id="s", transcript_path="", message_id="m1", index=index, delta=delta, final=final)
	>>> texts = Texts()
	>>> texts.take(piece(0, "One. ")), texts.take(piece(2, "Three.", final=True)), texts.take(piece(1, "Two. "))
	(('One. ', False), ('One. ', False), ('One. Two. Three.', True))
	"""

	def __init__(self) -> None:
		self.messages: dict[str, dict[int, hooks.MessageDisplay]] = {}

	def take(self, event: hooks.MessageDisplay) -> tuple[str, bool]:
		""" The message a piece belongs to, as far as its pieces follow one another, and whether it is whole. """
		pieces = self.messages.setdefault(event.message_id, {})
		pieces[event.index] = event
		read = [pieces[index] for index in takewhile(pieces.__contains__, count())]

		whole = bool(read) and read[-1].final
		if whole:
			del self.messages[event.message_id]
		elif len(self.messages) > MESSAGES:
			del self.messages[next(iter(self.messages))]
		return "".join(piece.delta for piece in read), whole

