""" The plugins of the hub: a package installed beside it gives the page a tab, the hub its routes, and the sessions tools.

A package declares, in the `clairechan.hub` group of its entry points, a subclass of `HubPlugin`:

.. code-block:: toml

	[project.entry-points."clairechan.hub"]
	example = "my_package.hub:Example"

Its tab is the ES module `tab.js` of its `static` folder, whose `mount(root, claire)` fills the page, with `tab.css` beside it.
Its `beside(root, claire)` fills the panel beside each conversation `HubPlugin.beside` names, and gives the `show(conversation)`
the page calls each time the plugin has news.
Its routes are under `/api/plugins/<name>/`, which only a paired client reaches. Its tools are offered to every session,
next to those of the mind maps. One whose name starts with `confirm_` runs only once the user said so, by voice or by hand.
`Host` is what it may do with the hub.
"""
# Imports
import asyncio
import contextlib
import logging
import re
from collections.abc import AsyncGenerator, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import msgspec
import stouputils as stp
from fastapi import APIRouter, Depends, FastAPI
from fastapi.responses import JSONResponse
from starlette.requests import HTTPConnection

from clairechan import modules
from clairechan.claude_code import Choice
from clairechan.hub import clients, deliveries, from_client, to_client
from clairechan.hub.maps import client_of
from clairechan.hub.push import notification
from clairechan.hub.round_table import course, seats
from clairechan.hub.store import Device
from clairechan.hub_protocol import to_hub, to_runner

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.hub")
GROUP: str = "clairechan.hub"
ORIGIN: str = "plugin"
""" Who writes the prompts of a plugin, as the history of a conversation tells it. """
TOOL: re.Pattern[str] = re.compile(r"(?:__|\.)maps(?:__|\.)(\w+)$")
""" A tool of the hub as Claude Code, then Codex, name it. """
CONFIRMED: str = "confirm_"
""" The start of the name of a tool that runs only once the user said so. """
TURN_POLL_S: float = 1.0


# Classes
class Waiting(msgspec.Struct, frozen=True):
	""" Something of a plugin that waits for the user, listed with what else does, and opening `path` of the page. """
	title: str
	detail: str = ""
	path: str = ""


@dataclass(frozen=True)
class Ending:
	""" How a turn ended: its reply, or why it has none. """
	replied: bool
	text: str


@stp.inheritable
class HubPlugin:
	""" A plugin of the hub. Its class attributes say what it offers, its methods answer for it. """
	name: str
	""" In its addresses and its entry point: lowercase letters and dashes. """
	title: str
	""" On its tab. """
	icon: str = "M4 4h16v16H4z"
	""" The `d` of the SVG path of its tab, on a 24 by 24 box, stroked. """
	static: Path | None = None
	""" The folder of its tab, None without one. """
	tools: dict[str, type[msgspec.Struct]] = {}  # noqa: RUF012 # read only, each subclass giving its own
	""" The tools it offers to the sessions, each as the struct of its arguments, whose docstrings describe it. """

	def __init__(self, host: Host) -> None:
		self.host = host

	@stp.hook
	def routes(self, router: APIRouter) -> None:
		""" Adds its routes, which a paired client alone reaches. """

	@stp.hook
	async def run(self) -> None:
		""" What it does as long as the hub serves, cancelled as it stops. """

	@stp.hook
	async def waiting(self) -> list[Waiting]:
		""" What waits for the user. """
		return []

	@stp.hook
	def beside(self) -> list[str]:
		""" The conversations its panel stands beside. """
		return []

	@stp.hook
	async def called(self, name: str, arguments: dict[str, object], conversation: str) -> None:
		""" A conversation called one of its `tools`, which `call` answers without knowing whose it is, before or after this.
		The long values of the arguments come cut. """

	@stp.hook
	async def call(self, name: str, arguments: msgspec.Struct, machine: str) -> str:
		""" What one of its `tools` answers to a session of `machine`. A `ValueError` tells the session it failed. """
		raise ValueError(f"{self.name} has no tool {name}")


class Host:
	""" What a plugin may do with the hub. """

	def __init__(self, hub: Hub, plugin: str = "") -> None:
		self.hub, self.plugin = hub, plugin

	async def changed(self) -> None:
		""" Has the pages ask again what waits for the user, without waiting for their next look. """
		await self.hub.broadcast(self.hub.glance.told())

	def folder(self, name: str) -> Path:
		""" The folder where the plugin `name` keeps its files, beside the hub's database. """
		folder = self.hub.store.path.parent / "plugins" / name
		folder.mkdir(parents=True, exist_ok=True)
		return folder

	async def converse(
		self, title: str, prompt: str, *, conversation: str = "", cwd: str = "", runner: str = "server",
		model: str = "", effort: str = "", listed: bool = False,
	) -> str:
		""" Gives `prompt` to a conversation, a new one of `runner` when `conversation` is empty or was deleted, and gives its id.
		A new one stays on its machine, as its folder is there.
		Once `listed`, it is one of the user's own, in their list and waiting for them, instead of one the plugin keeps in its tab. """
		made = self.hub.store.conversation(conversation)
		if made is None:
			made = self.hub.store.create(title)
			choice = Choice.offered(model, effort)
			made.runner, made.cwd, made.pinned, made.plugin = runner, cwd, True, "" if listed else self.plugin
			made.model, made.effort = choice.model, choice.effort
			self.hub.store.save(made)
			await self.hub.broadcast(to_client.changed(made))
		await deliveries.keep(self.hub, made, prompt, origin=ORIGIN)
		await deliveries.advance(self.hub, made.id)
		return made.id

	async def tell(self, conversation: str, prompt: str, images: Sequence[to_runner.Picture] = ()) -> bool:
		""" Gives `prompt` and its `images` to a conversation, once its turn ends, and says whether it is still there. """
		if known := self.hub.store.conversation(conversation):
			await deliveries.keep(self.hub, known, prompt, images, origin=ORIGIN)
			await deliveries.advance(self.hub, known.id)
		return known is not None

	async def turn(self, conversation: str) -> Ending:
		""" Waits for the turn of a conversation to end, however long its prompt waits for its machine. """
		while self.hub.store.conversation(conversation):
			if end := course.ended(self.hub, conversation):
				return Ending(end.kind == "reply", end.text)
			await asyncio.sleep(TURN_POLL_S)
		return Ending(replied=False, text="The conversation was deleted.")

	async def stop(self, conversation: str) -> None:
		""" Stops the turn of a conversation and drops what waits for it. """
		await course.halt(self.hub, [conversation])

	async def delete(self, conversation: str) -> None:
		""" Deletes a conversation, as the user does from its header. """
		if known := self.hub.store.conversation(conversation):
			await clients.on_conversation(self.hub, known, from_client.Delete(conversation=conversation))

	def models(self, runner: str) -> list[str]:
		""" The models a conversation of a machine may run, those of Codex with Claude's. """
		return seats.models(self.hub, runner)

	async def notify(self, title: str, body: str, path: str = "") -> None:
		""" Sends a Web Push notification, which opens `path` of the page. """
		if self.hub.notifications:
			await self.hub.notifications.send(notification(title, body, "") | {"path": path})


# Functions
def load(hub: Hub) -> dict[str, HubPlugin]:
	""" The plugins of the packages installed, by name, one that does not load or clashes left out. """
	found: dict[str, HubPlugin] = {}
	for entry, cls in modules.loaded(GROUP):
		if not (isinstance(cls, type) and issubclass(cls, HubPlugin)):
			modules.problem(f"The plugin {entry.name} ({entry.value}) is no subclass of HubPlugin, so it is left out")
			continue
		try:
			plugin = cls(Host(hub, cls.name))
			# A tool a session cannot be told of would take every tool of the hub with it
			for arguments in plugin.tools.values():
				msgspec.json.schema(arguments)
		# A module of someone else, which may raise anything
		except Exception as error:  # noqa: BLE001
			modules.problem(f"The plugin {entry.name} does not start: {type(error).__name__}: {error}")
			continue
		found[plugin.name] = plugin
	return found


def tool_of(hub: Hub, name: str) -> HubPlugin | None:
	""" The plugin that offers the tool `name`. """
	return next((plugin for plugin in hub.plugins.values() if name in plugin.tools), None)


@contextlib.asynccontextmanager
async def running(hub: Hub) -> AsyncGenerator[None]:
	""" Runs each plugin while the hub serves. """
	tasks = [asyncio.create_task(plugin.run()) for plugin in hub.plugins.values()]
	for task, name in zip(tasks, hub.plugins, strict=True):
		task.add_done_callback(lambda done, name=name: _ended(name, done))
	try:
		yield
	finally:
		for task in tasks:
			task.cancel()


def _ended(name: str, task: asyncio.Task[None]) -> None:
	if not task.cancelled() and (error := task.exception()):
		LOG.error("The plugin %s stopped", name, exc_info=error)


async def waiting_of(plugin: HubPlugin) -> list[Waiting]:
	try:
		return await plugin.waiting()
	# One plugin that fails hides only its own
	except Exception:
		LOG.warning("The plugin %s did not say what waits", plugin.name, exc_info=True)
		return []


def add_plugins(app: FastAPI, authorize: Callable[[HTTPConnection, str], Device | None], hub: Hub) -> None:
	""" Lists the plugins for the page and gives each its routes. Its files are served by `appearance.add_pages`. """
	paired = client_of(authorize)

	@app.get("/api/plugins", dependencies=[Depends(paired)])
	async def listed() -> JSONResponse:
		return JSONResponse([
			{
				"name": plugin.name, "title": plugin.title, "icon": plugin.icon,
				"waiting": msgspec.to_builtins(await waiting_of(plugin)), "beside": plugin.beside(),
			}
			for plugin in hub.plugins.values() if plugin.static
		])

	for plugin in hub.plugins.values():
		router = APIRouter(prefix=f"/api/plugins/{plugin.name}", dependencies=[Depends(paired)])
		plugin.routes(router)
		app.include_router(router)


async def follow(hub: Hub, conversation: str, event: to_hub.Events) -> None:
	""" Tells a plugin which conversation called its tool, as a step of a machine names it. """
	if isinstance(event, to_hub.Tool) and (named := TOOL.search(event.tool)) and (plugin := tool_of(hub, named[1])):
		try:
			await plugin.called(named[1], event.input, conversation)
		# The history goes on without the plugin
		except Exception:
			LOG.warning("The plugin %s did not follow a call of its tool", plugin.name, exc_info=True)


async def call(hub: Hub, plugin: HubPlugin, name: str, raw: dict[str, object], machine: str) -> str:
	""" What a tool of a plugin answers, its arguments checked against their struct. """
	try:
		arguments = msgspec.convert(raw, plugin.tools[name])
	except msgspec.ValidationError as error:
		raise ValueError(str(error)) from error
	return await plugin.call(name, arguments, machine)

