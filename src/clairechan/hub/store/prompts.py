""" The prompts typed on a client, each kept until its session answered it. """
# Imports
import time
from dataclasses import dataclass, field

import msgspec

from clairechan.hub.store.files import Files

# Constants
HELD, WAITING, PAUSED, SENT, TAKEN, DONE = "held", "waiting", "paused", "sent", "taken", "done"
""" Where a prompt is: a machine holds it for its session's turn, as one said to the PC. It waits on the hub for a turn or a machine.
The turn it waited for was stopped, and the user says when it goes. It went to a machine that gave no receipt yet.
That machine has it. Its turn ended, and only its id is kept. """
ONCE_MADE: str = "once_made"
""" It is told to a sister session once it is a conversation, which the user asked for. An empty one only asks for the change. """
KEPT_S: float = 30 * 86400.0
""" How long the id of a prompt is known once done: a page that missed its receipt may send it again until then. """


# Classes
# Changes as it goes from the hub to its session
@dataclass
class Prompt:
	id: str
	""" Its name everywhere, given by the page that sent it. """
	conversation: str
	text: str = ""
	images: list[str] = field(default_factory=list[str])
	""" The names of its pictures, as the hub keeps them. """
	origin: str = ""
	""" Who wrote it, `table` for a round table, `made` for a sister session made a conversation, empty for the user. """
	state: str = WAITING
	since: float = 0.0
	""" When it came to that state, in seconds since 1970. """
	number: int = 0
	""" Its place among all of them, by which the clients name it. """
	key: int = 0
	""" The number of a held one on its machine. """
	event: int = 0
	""" Its event in the history, 0 while it has none. """
	opens: bool = False
	""" Whether it started a turn rather than joined one. """
	again: bool = False
	""" Whether it is sent once more, its turn having been cut. """
	typed: float = 0.0
	""" When it was first sent to be typed into a sister session, 0 before that. """
	tries: int = 0
	""" How many times its machine could not give it to its session. """
	due: float = 0.0
	""" When it may be sent again after such a failure. """
	why: str = ""
	""" The reason of the last one. """
	by_user: bool = False
	""" Whether the user wrote it on a page of the hub. """


class Prompts(Files):
	def add_prompt(self, prompt: Prompt) -> Prompt:
		""" Keeps a new prompt behind the others, and forgets those done for long. """
		prompt.since = time.time()
		with self.db:
			self.db.execute("DELETE FROM prompts WHERE state = ? AND since < ?", (DONE, prompt.since - KEPT_S))
			prompt.number = self.db.execute("SELECT COALESCE(MAX(number), 0) + 1 FROM prompts").fetchone()[0]
			self.db.execute(
				"INSERT INTO prompts (number, id, state, since, data) VALUES (?, ?, ?, ?, ?)",
				(prompt.number, prompt.id, prompt.state, prompt.since, msgspec.json.encode(prompt).decode()),
			)
		return prompt

	def set_prompt(self, prompt: Prompt, state: str) -> None:
		""" Keeps what became of a prompt, now in this `state`. """
		if state != prompt.state:
			prompt.state, prompt.since = state, time.time()
		kept = Prompt(prompt.id, prompt.conversation, state=DONE) if state == DONE else prompt
		with self.db:
			self.db.execute(
				"UPDATE prompts SET state = ?, since = ?, data = ? WHERE id = ?",
				(state, prompt.since, msgspec.json.encode(kept).decode(), prompt.id),
			)

	def cancel_prompt(self, prompt: Prompt) -> None:
		""" The user takes back a prompt that did not leave, with its pictures. """
		for path in filter(None, map(self.image, prompt.images)):
			path.unlink(missing_ok=True)
		self.set_prompt(prompt, DONE)

	def prompt(self, prompt_id: str) -> Prompt | None:
		row = self.db.execute("SELECT data FROM prompts WHERE id = ?", (prompt_id,)).fetchone()
		return msgspec.json.decode(row["data"], type=Prompt) if row else None

	def prompts(self, conversation_id: str = "", *states: str) -> list[Prompt]:
		""" The prompts that are not done, of one conversation or of all, in these states or in any, in the order they came. """
		rows = self.db.execute("SELECT data FROM prompts WHERE state <> 'done' ORDER BY number")
		found = [msgspec.json.decode(row["data"], type=Prompt) for row in rows]
		return [
			prompt for prompt in found
			if (not conversation_id or prompt.conversation == conversation_id) and (not states or prompt.state in states)
		]

	def end_prompts(self, conversation_id: str, *states: str) -> None:
		""" The prompts of a conversation in these states, or in any, need nothing more. """
		for prompt in self.prompts(conversation_id, *states):
			self.set_prompt(prompt, DONE)

