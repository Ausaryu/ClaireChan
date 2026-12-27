""" The prompts typed during a turn of an interactive Claude Code. The hook of each comes as it is typed, and only the transcript
tells which ones the model read before the turn ended: the others start the next turn, whose start no hook tells. """
# Imports
import time
from pathlib import Path

from clairechan.claude_code import typed, unwrap_pastes
from clairechan.hub_protocol.events import echoes


# Classes
class Joined:
	"""
	>>> joined, transcript = Joined(), getfixture("tmp_path") / "s1.jsonl"
	>>> joined.add("Et le lint ?")
	>>> joined.add("Et les tests ?")
	>>> _ = transcript.write_text('{"type": "user", "message": {"content": "Et le lint ?"}}')
	>>> joined.unread(transcript), joined.unread(transcript)
	(['Et les tests ?'], [])
	"""

	def __init__(self) -> None:
		self.prompts: list[str] = []
		self.left: list[str] = []
		""" Those of the turn before, which the transcript shows once read. """
		self.since = 0.0

	def add(self, prompt: str) -> None:
		if not self.prompts:
			self.since = time.time()
		self.prompts.append(unwrap_pastes(prompt))

	def unread(self, transcript: Path) -> list[str]:
		""" The prompts the turn that just ended did not read. One a second turn does not show either is taken for read. """
		if self.prompts:
			read = list(typed.taken(transcript, self.since, at_work=False))
			waiting = [prompt for prompt in self.prompts if not any(echoes(text, prompt) for text in read)]
			self.prompts = [prompt for prompt in waiting if prompt not in self.left]
		self.left = [*self.prompts]
		return self.left

