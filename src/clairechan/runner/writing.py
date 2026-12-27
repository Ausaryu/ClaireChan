""" The texts a runner's conversations and the sister sessions of its machine are writing, told to the hub as they grow. """
# Imports
import asyncio
import contextlib
from typing import TYPE_CHECKING

from websockets.exceptions import WebSocketException

from clairechan.claude_code import displayed, hooks
from clairechan.hub_protocol import to_hub
from clairechan.hub_protocol.writing import Writer, Writing

if TYPE_CHECKING:
	from clairechan.runner.client import Runner


# Classes
class Texts:
	""" What the runner's loop, which owns it, tells of the texts being written. """

	def __init__(self, runner: Runner) -> None:
		self.runner, self.writer, self.displayed = runner, Writer(), displayed.Texts()

	def hear(self, event: hooks.MessageDisplay) -> None:
		""" Takes a piece of a sister session's text from the thread that heard it, dropped before the first connection. """
		if loop := self.runner.loop:
			asyncio.run_coroutine_threadsafe(self.on_displayed(event), loop)

	async def on_displayed(self, event: hooks.MessageDisplay) -> None:
		text, _ = self.displayed.take(event)
		for entry in self.runner.known.values():
			if entry.child and entry.session == event.session_id:
				await self.write(entry.id, text.strip())

	async def write(self, conversation: str, text: str) -> None:
		""" Tells what the hub lacks of a text, given from its start. """
		if piece := self.writer.write(conversation, text):
			await self.send(conversation, piece)

	async def follow(self, conversations: list[str]) -> None:
		for conversation, piece in self.writer.follow(conversations):
			await self.send(conversation, piece)

	async def send(self, conversation: str, piece: Writing) -> None:
		# The hub follows its conversations again once it is back, and is then told each text from its start
		with contextlib.suppress(OSError, WebSocketException):
			await self.runner.send(to_hub.Event(conversation=conversation, event=piece))

