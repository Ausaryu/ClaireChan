""" What last filled each conversation's context, shown again after a restart of the hub or of the machine that holds it. """
# Imports
import msgspec

from clairechan.hub.store.database import Database
from clairechan.hub_protocol import to_hub


# Classes
class Context(msgspec.Struct, frozen=True, tag_field="kind", tag="context"):
	""" What fills the conversation's context, with the tokens it gained since the measure before. """
	conversation: str
	model: str
	used: int
	window: int
	categories: list[to_hub.Category]
	mcp_tools: list[str]
	mcp_deferred: list[str]
	agents: list[str]
	added: int
	estimated: bool | msgspec.UnsetType = msgspec.UNSET

	def grown(self, used: int) -> Context:
		""" The same context once it holds `used` tokens, its messages taking from the free space what it gained,
		so that its categories still add up. The same size keeps the gain that led to it.

		>>> rows = [to_hub.Category("messages", "Messages", 900, "used"), to_hub.Category("free_space", "Free space", 9100, "free")]
		>>> first = Context(
		... 	conversation="c1", model="m", used=900, window=10_000, categories=rows, added=0,
		... 	mcp_tools=[], mcp_deferred=[], agents=[],
		... )
		>>> [row.tokens for row in first.grown(1500).categories]
		[1500, 8500]
		>>> first.grown(1500).added, first.grown(1500).grown(1500).added
		(600, 600)
		"""
		gained = used - self.used
		moved = {"messages": gained, "free_space": -gained}
		categories = [msgspec.structs.replace(row, tokens=max(0, row.tokens + moved.get(row.id, 0))) for row in self.categories]
		return msgspec.structs.replace(self, used=used, categories=categories, added=gained or self.added)


class Contexts(Database):
	def context(self, conversation_id: str) -> Context | None:
		row = self.db.execute("SELECT data FROM contexts WHERE conversation = ?", (conversation_id,)).fetchone()
		return msgspec.json.decode(row["data"], type=Context) if row else None

	def set_context(self, context: Context) -> None:
		with self.db:
			self.db.execute(
				"INSERT OR REPLACE INTO contexts (conversation, data) VALUES (?, ?)",
				(context.conversation, msgspec.json.encode(context).decode()),
			)

	def forget_context(self, conversation_id: str) -> None:
		with self.db:
			self.db.execute("DELETE FROM contexts WHERE conversation = ?", (conversation_id,))

	def window_of(self, model: str) -> int:
		""" The window last told for a conversation on the model, 0 when none was. """
		row = self.db.execute(
			"SELECT data ->> 'window' AS window FROM contexts WHERE data ->> 'model' = ? AND window > 0 ORDER BY rowid DESC LIMIT 1",
			(model,),
		).fetchone()
		return row["window"] if row else 0

