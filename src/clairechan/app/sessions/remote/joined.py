""" The prompts of a turn of an interactive Claude Code. The hook of each comes as it is typed, and only the transcript
tells which ones the model read before the turn ended: the others start the next turn, whose start no hook tells. """
# Imports
import time
from pathlib import Path

from clairechan.claude_code import NOTES_OPEN, typed, unwrap_pastes
from clairechan.hub_protocol.events import echoes


# Classes
class Joined:
	"""
	>>> joined, transcript = Joined(), getfixture("tmp_path") / "s1.jsonl"
	>>> joined.add("Range.", opens=True)
	>>> joined.add(f"Et le lint ?{NOTES_OPEN}Tests ended)")
	>>> joined.add("Et les tests ?")
	>>> _ = transcript.write_text('{"type": "user", "message": {"content": "Et le lint ?"}}')
	>>> joined.unread(transcript), joined.unread(transcript)
	(['Et les tests ?'], [])
	"""

	def __init__(self) -> None:
		self.prompts: list[str] = []
		self.opening = ""
		""" The one typed while no turn ran, which waits all the same when another came first: a turn takes a second to close. """
		self.left: list[str] = []
		""" Those of the turn before, which the transcript shows once read. """
		self.since = 0.0

	def add(self, prompt: str, *, opens: bool = False) -> None:
		if not self.prompts:
			self.since = time.time()
		self.prompts.append(unwrap_pastes(prompt))
		if opens:
			self.opening = self.prompts[-1]

	def unread(self, transcript: Path) -> list[str]:
		""" The prompts the turn that just ended did not read. One a second turn does not show either is taken for read.

		Typed as a turn closes, a prompt seems to open the next one, though Claude Code answers first what came before it:

		>>> joined, transcript = Joined(), getfixture("tmp_path") / "s1.jsonl"
		>>> joined.add("Commit.", opens=True)
		>>> joined.add("<task-notification>Done")
		>>> waiting = '{"type": "queue-operation", "operation": "enqueue", "content": "Commit."}'
		>>> _ = transcript.write_text(waiting + '\\n{"type": "user", "message": {"content": "<task-notification>Done"}}')
		>>> joined.unread(transcript)
		['Commit.']
		"""
		if self.prompts == [self.opening]:
			self.prompts = []
		elif self.prompts:
			read = list(typed.taken(transcript, self.since, at_work=False))
			known = list(typed.taken(transcript, self.since, at_work=True))
			waiting: list[str] = []
			for prompt in self.prompts:
				said = prompt.split(NOTES_OPEN)[0]
				if found := next((text for text in read if echoes(text, said)), ""):
					read.remove(found)
				elif prompt != self.opening or any(echoes(text, said) for text in known):
					waiting.append(prompt)
			self.prompts = [prompt for prompt in waiting if prompt not in self.left]
		self.left, self.opening = [*self.prompts], ""
		return self.left

