""" What a conversation's agent on a runner does the same in either engine: its process, started with its pipes, the lines it
writes read one by one, what it is sent, and how it is stopped with what it started. """
# Imports
import asyncio
import logging
import math
import os
import signal
import subprocess
import sys
import time
import uuid
from collections.abc import Awaitable, Callable, Iterable, Sequence
from pathlib import Path

import stouputils as stp

from clairechan.claude_code import AGENT_FLAGS, HOME, PROBE_FLAGS, Choice, stream
from clairechan.conversations.accounts import Account
from clairechan.conversations.permission import answered, refusal
from clairechan.conversations.registry import folder_of
from clairechan.engines.unread import Given, Unread
from clairechan.hub_protocol import to_hub
from clairechan.hub_protocol.events import asked_of
from clairechan.hub_protocol.pictures import IMAGES, in_reply

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.runner")
LINE_LIMIT: int = 64 * 1024 * 1024
""" The longest line read from an agent: one holds a whole tool result. """
PROMPT: str = (
	"You are Claire, the user's assistant. ClaireChan runs this session headless on their {machine}, "
	"as one of their conversations, which they reach from their phone or their PC through her hub. "
	"A tool call the permission mode does not allow is asked of the user on their device. "
	"They often read your replies on a phone: keep them short. "
	f"The hub displays up to {IMAGES} images in a final reply. Use ![caption](relative/path.png) inside the session's "
	"working directory. Copy requested screenshots from elsewhere into an ignored folder there before linking them. "
	"Asked which model you are, name your exact model and version, never just Claire.\n"
)
STOP_WAIT_S: float = 5.0
""" How long an agent has to end after SIGTERM before it is killed. """
REFUSED: str = "The user refused it."
UNANSWERED: str = "The user gave no answer in time."
STOPPED_REASON: str = "The user stopped the turn."
WRITING_S: float = 0.1
""" How often a text is told while it is written, at most: the model adds a few words to it some 30 times a second. """

type Listener[Message] = Callable[[Engine[Message], Told], Awaitable[None]]
""" Called with the agent that tells, and what happened in its conversation. """
type Told = to_hub.Events | to_hub.Live | to_hub.Writing | stream.Started | stream.Asked
""" What happened in a conversation, as its agent tells it: an event of the hub, shaped once, how far its turn is when the agent
knows it itself, the text it is writing from its start, or for the PC's core its start, with what it loaded,
and a permission request with the tool's whole input, which her face shows. """


# Classes
class Engine[Message]:
	""" A conversation's agent on one account, started on its first prompt: Claude Code (`Process`) or Codex (`CodexProcess`),
	each reading its own `Message`s from the lines its agent writes. """
	name: str = ""
	""" How the logs call the agent. """

	def __init__(
		self, conversation: str, session: str, account: Account, listener: Listener[Message], cwd: str = "",
	) -> None:
		self.conversation, self.session, self.account, self.listener = conversation, session, account, listener
		self.choice = Choice()
		""" The model and effort picked on the hub, set by the runner before the agent starts. """
		self.idle = False
		""" Whether the agent starts at idle priority, which what it runs inherits: set for a child session. """
		self.cwd: Path = folder_of(cwd)
		self.limited = False
		""" Whether the account's last word on its limits was that its calls do not pass. """
		self.resumed = False
		""" Whether the session given was found and resumed, so that it needs no history of the conversation. """
		self.process: asyncio.subprocess.Process | None = None
		self.started_at = math.inf
		""" When the process started, in seconds since 1970. """
		self.starting = asyncio.Lock()
		""" Held while the agent starts, so that prompts that come together start one. """
		self.closed = False
		""" Whether `close` ended this agent, which then tells its listener nothing. """
		self.readers: tuple[asyncio.Task[None], ...] = ()
		""" The tasks that read what the agent writes, kept so that they are not collected while they run. """
		self.stopping = False
		""" Whether the running turn was told to stop, which ends it as failed. """
		self.permission_wait_s = 0.0
		""" How long a permission request waits for the user's verdict before it is refused, 0 for ever: set by the runner. """
		self.unread = Unread()
		self.asked: dict[str, dict[str, object]] = {}
		""" The input of each tool call that waits for the user's verdict, by its request. """
		self.permits: dict[str, asyncio.Future[bool]] = {}
		""" The requests of `permit`, whose verdict the agent is not told. """
		self.expiries: dict[str, asyncio.Task[None]] = {}
		""" What refuses each of them once `permission_wait_s` passed. """
		self.text = ""
		""" The text the model is writing, from its start. """
		self.text_told_at = -math.inf
		""" When it was last told, in `time.monotonic` seconds. """
		self.telling: asyncio.Task[None] | None = None
		""" What tells it next. """

	async def start(self) -> None:
		raise NotImplementedError

	async def ensure_started(self) -> None:
		""" Starts the agent unless it runs, once whoever asks first: the others wait for it. """
		async with self.starting:
			if self.process is None or self.process.returncode is not None:
				await self.start()

	async def send(self, text: str, images: Sequence[stream.Image] = (), prompt: str = "") -> None:
		""" Sends a prompt, which starts a turn or joins the one that runs.

		Args:
			prompt: What the host calls it, as `Unread.prompts` gives it back, empty for one it does not follow.
		"""
		await self.ensure_started()
		name = self.unread.add(Given(text, images, prompt))
		try:
			await self.give(name, text, images)
		except BaseException:
			self.unread.waiting.pop(name, None)
			raise

	async def give(self, name: str, text: str, images: Sequence[stream.Image]) -> None:
		""" Hands the agent a prompt, under the `name` it tells once it takes it up. """
		raise NotImplementedError

	async def give_again(self, left: Iterable[Given]) -> None:
		""" Sends the prompts another turn or another agent left unread. An agent that fails to take them ends,
		so that they are sent again as those of any agent that dies. """
		try:
			for given in left:
				await self.send(given.text, given.images, given.prompt)
		except (OSError, ValueError, TimeoutError):
			LOG.exception("%s (%s): the prompts left unread were not sent", self.name, self.conversation[:8])
			if self.process:
				self.process.kill()

	async def stop(self) -> None:
		""" Stops the running turn, which then ends as failed. """
		raise NotImplementedError

	async def background(self) -> None:
		""" Has the commands the running turn waits for go on in the background: nothing for an agent that cannot. """

	async def measure(self) -> None:
		""" Has the agent tell what fills its context, as a `context` event: none for an agent that cannot. """

	def verdict(self, request: str, tool_input: dict[str, object], *, allowed: bool, reason: str) -> str:
		""" The line that answers a permission request. """
		raise NotImplementedError

	def ask(self, request: str, tool_input: dict[str, object]) -> None:
		""" Keeps a permission request until the user's verdict, refused once `permission_wait_s` passed when that is set. """
		self.asked[request] = tool_input
		if self.permission_wait_s:
			self.expiries[request] = asyncio.create_task(self.expire(request))

	async def permit(self, tool: str, tool_input: dict[str, object]) -> bool:
		""" Asks the user about a call the agent makes without asking, as Codex does of her tools, and waits for the verdict. """
		request = uuid.uuid4().hex
		self.permits[request] = allowed = asyncio.get_running_loop().create_future()
		self.ask(request, tool_input)
		await self.report(asked_of(request, tool, tool_input))
		await self.report(stream.Asked(request, tool, tool_input))
		return await allowed

	async def expire(self, request: str) -> None:
		await asyncio.sleep(self.permission_wait_s)
		self.expiries.pop(request, None)
		LOG.warning("%s (%s): no verdict for %s, refused", self.name, self.conversation[:8], request)
		try:
			await self.answer(request, allowed=False, reason=UNANSWERED)
		except (OSError, ConnectionError) as error:
			LOG.warning("%s (%s): the refusal was not sent (%s)", self.name, self.conversation[:8], error)
		await self.report(to_hub.Expired(request=request))

	async def answer(self, request: str, *, allowed: bool, reason: str = "", answers: dict[str, str] | None = None) -> None:
		""" Answers a permission request that still waits, the `reason` of a refusal told to the model, the user's own when
		empty, the `answers` of a question given to it with the tool's input. """
		if expiry := self.expiries.pop(request, None):
			expiry.cancel()
		tool_input = self.asked.pop(request, None)
		if tool_input is not None:
			if permit := self.permits.pop(request, None):
				permit.set_result(allowed)
			else:
				asked = answered(tool_input, answers) if answers else tool_input
				await self.write(self.verdict(request, asked, allowed=allowed, reason=reason or refusal(tool_input, REFUSED)))
			if reason not in (UNANSWERED, STOPPED_REASON):
				await self.report(to_hub.Answered(request=request))

	async def refuse_all(self) -> None:
		""" Refuses the permission requests that wait, as a turn stops. """
		for request in list(self.asked):
			await self.answer(request, allowed=False, reason=STOPPED_REASON)

	def forget_requests(self) -> None:
		""" Drops the permission requests of an agent that stopped, none of which can be answered now. """
		for expiry in self.expiries.values():
			expiry.cancel()
		self.expiries.clear()
		self.asked.clear()
		while self.permits:
			self.permits.popitem()[1].set_result(False)

	def parse(self, line: str) -> list[Message]:
		""" What a line of the agent tells. """
		raise NotImplementedError

	async def on_message(self, message: Message) -> None:
		raise NotImplementedError

	async def launch(self, argv: Sequence[str], variables: dict[str, str], *, errors: bool) -> None:
		""" Starts the agent in its own process group, its errors logged when `errors`, and reads what it writes. """
		HOME.mkdir(parents=True, exist_ok=True)
		self.started_at = time.time()
		self.process = process = await asyncio.create_subprocess_exec(
			*argv, cwd=self.cwd, env=variables, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
			stderr=subprocess.PIPE if errors else subprocess.DEVNULL,
			limit=LINE_LIMIT, creationflags=PROBE_FLAGS if self.idle else AGENT_FLAGS, start_new_session=sys.platform != "win32",
		)
		readers = [asyncio.create_task(self.read(process))]
		if errors:
			readers.append(asyncio.create_task(self.log_errors(process)))
		self.readers = tuple(readers)

	async def write(self, line: str) -> None:
		if self.process is None or self.process.stdin is None:
			raise ConnectionError(f"{self.name} no longer runs")
		self.process.stdin.write(line.encode())
		await self.process.stdin.drain()

	async def read(self, process: asyncio.subprocess.Process) -> None:
		""" Hands the agent's messages on, until it stops, then tells the listener that it died unless it was closed. """
		assert process.stdout
		async for line in process.stdout:
			if self.closed:
				return
			try:
				messages = self.parse(line.decode("utf-8", errors="replace"))
			except Exception:  # noqa: BLE001 # a line of another program, whatever its parser raises on it
				LOG.warning("Unreadable line from %s: %s", self.name, line[:300])
				continue
			for message in messages:
				await self.on_message(message)
		if process is self.process:
			self.process = None
			self.unread.waiting.clear()
			self.forget_requests()
			await self.report(to_hub.Died())

	def on_piece(self, words: str) -> None:
		""" Adds words to the text being written, or begins another text when there are none. """
		self.text = self.text + words if words else ""
		if words and (self.telling is None or self.telling.done()):
			self.telling = asyncio.create_task(self.tell_text())

	async def tell_text(self) -> None:
		""" Tells the text being written, with what came of it until `WRITING_S` passed since the last time. """
		await asyncio.sleep(self.text_told_at + WRITING_S - time.monotonic())
		self.text_told_at = time.monotonic()
		if text := self.text.strip():
			await self.report(to_hub.Writing(text=text))

	async def report(self, told: Told) -> None:
		""" Tells the listener what happened in the conversation. """
		if isinstance(told, to_hub.Said | to_hub.Reply | to_hub.Failed | to_hub.Died):
			self.text = ""
		if isinstance(told, to_hub.Reply) and "![" in told.text:
			images = await asyncio.to_thread(in_reply, told.text, self.cwd)
			told = to_hub.Reply(text=told.text, images=images)
		if not self.closed:
			await self.listener(self, told)

	async def log_errors(self, process: asyncio.subprocess.Process) -> None:
		assert process.stderr
		async for line in process.stderr:
			if line.strip():
				LOG.warning("%s (%s): %s", self.name, self.conversation[:8], line.decode(errors="replace").rstrip())

	async def close(self) -> None:
		""" Stops the agent and what it started, such as the commands it runs. """
		self.closed = True
		process, self.process = self.process, None
		self.forget_requests()
		if process is None or process.returncode is not None:
			return
		if sys.platform == "win32":
			await asyncio.to_thread(stp.kill_process_tree, process.pid)
		else:
			os.killpg(process.pid, signal.SIGTERM)
			try:
				await asyncio.wait_for(process.wait(), STOP_WAIT_S)
			except TimeoutError:
				os.killpg(process.pid, signal.SIGKILL)
		await process.wait()

