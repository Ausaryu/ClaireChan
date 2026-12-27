""" The texts the conversations are writing, which the clients that show them see grow: kept in memory only,
until the step that tells each one whole joins the history. """
# Imports
import contextlib
from collections.abc import Collection
from typing import TYPE_CHECKING

from fastapi import WebSocket

from clairechan.claude_code import displayed
from clairechan.hub import clients, to_client
from clairechan.hub.store import Conversation
from clairechan.hub_protocol import to_hub, to_runner

if TYPE_CHECKING:
	from clairechan.hub.server import Hub


# Classes
class Writing:
	""" What is being written, and who reads it. """

	def __init__(self, hub: Hub) -> None:
		self.hub = hub
		self.texts: dict[str, list[str]] = {}
		""" The texts of each conversation that its history lacks, the last one being written: a sister session's steps come
		a few seconds after its texts. """
		self.told: dict[str, str] = {}
		""" What the clients were told of them. """
		self.shown: dict[WebSocket, str] = {}
		""" The conversation each client shows. """
		self.terminals = displayed.Texts()
		""" The texts the terminals' sessions are writing. """

	async def on_piece(self, conversation: Conversation, piece: to_hub.Writing) -> None:
		""" Adds what a runner tells of a text, whose start the hub may lack when it was forgotten meanwhile. """
		known = (self.texts.get(conversation.id) or [""])[-1]
		if piece.start <= len(known):
			await self.on_text(conversation, known[:piece.start] + piece.text)

	async def on_text(self, conversation: Conversation, text: str) -> None:
		""" Takes a text being written, as far as it went. """
		texts = self.texts.setdefault(conversation.id, [])
		if texts and text.startswith(texts[-1]):
			texts[-1] = text
		else:
			texts.append(text)
		await self.tell(conversation)

	def settle(self, conversation: Conversation, kind: str, fields: to_client.Fields) -> to_client.Fields:
		""" Forgets the texts a step tells whole, or all of them once the turn ended or another begins,
		and gives what the event of that step tells the clients of what is still being written, nothing when that stays the same. """
		texts, text = self.texts.get(conversation.id, []), str(fields.get("text", ""))
		if kind in ("reply", "failed", "died") or (kind == "prompt" and conversation.id not in self.hub.busy):
			texts.clear()
		elif kind == "said":
			told = next((index for index, each in enumerate(texts) if text.startswith(each) or each.startswith(text)), -1)
			del texts[:told + 1]
		return self.left(conversation)

	def left(self, conversation: Conversation) -> to_client.Fields:
		# A sister session at rest writes nothing
		text = "\n\n".join(self.texts.get(conversation.id, [])) if conversation.child in ("", "running") else ""
		if text == self.told.get(conversation.id, ""):
			return {}
		self.told[conversation.id] = text
		return {"writing": text}

	async def tell(self, conversation: Conversation) -> None:
		""" Tells the clients that show the conversation what changed of what it is writing. """
		before = self.told.get(conversation.id, "")
		if not self.left(conversation):
			return

		text = self.told[conversation.id]
		more = bool(before) and text.startswith(before)
		added = to_client.Writing(conversation=conversation.id, text=text[len(before):] if more else text, more=more)
		for client in [client for client, shown in self.shown.items() if shown == conversation.id]:
			with contextlib.suppress(*clients.SOCKET_ERRORS):
				await client.send_text(to_client.encode(added))

	def forget(self, conversation_id: str) -> None:
		self.texts.pop(conversation_id, None)
		self.told.pop(conversation_id, None)

	async def connected(self, runner: str) -> None:
		""" A runner is back: what its conversations were writing is over, or it tells it again from its start. """
		for conversation_id in list(self.texts):
			if (conversation := self.hub.store.conversation(conversation_id)) and conversation.runner == runner:
				del self.texts[conversation_id]
				await self.tell(conversation)
		if self.shown:
			await self.tell_runners([runner])

	async def follow(self, client: WebSocket, conversation_id: str) -> None:
		""" A client shows this conversation from now on, none when it is empty: it is told what is being written there. """
		before = set(self.shown.values())
		if conversation_id:
			self.shown[client] = conversation_id
		else:
			self.shown.pop(client, None)

		if before != set(self.shown.values()):
			await self.tell_runners(list(self.hub.runners))
		if conversation_id:
			text = self.told.get(conversation_id, "")
			await client.send_text(to_client.encode(to_client.Writing(conversation=conversation_id, text=text, more=False)))

	async def tell_runners(self, runners: Collection[str]) -> None:
		""" Tells the runners which conversations the clients show. """
		followed = to_runner.Followed(conversations=sorted(set(self.shown.values())))
		for name in runners:
			await self.hub.send_runner(name, followed)

