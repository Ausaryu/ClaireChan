""" A `claude` that answers strangers: it may search the web, and one with another tool or an MCP server answers nothing.

A search runs at Anthropic and opens no page. `WebFetch` stays out: it opens from this PC the address the model writes.
That address could carry away what the model was told, and Claude Code checks a site by its name, never by where it leads.

`claude` reads the file an `@` names in a prompt by itself, without a tool: the account's files would go to whoever writes one.
Attachments are off for that reason, and no `@` reaches it.
It still tells the model the account's e-mail address and the instructions of its organization, which no option takes away.
"""
# Imports
import asyncio
import subprocess
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path

import stouputils as stp

from clairechan.claude_code import NO_WINDOW, environment, stream

# Constants
COMMAND: tuple[str, ...] = ("claude",)
SEARCH: str = "WebSearch"
""" The only tool it has. """
OPTIONS: tuple[str, ...] = ("--strict-mcp-config", "--safe-mode", "--disable-slash-commands", "--allowedTools", SEARCH)
""" Beside those of `stream.helper`: no MCP server, plugin, hook, skill nor `CLAUDE.md`. """
VARIABLES: dict[str, str] = {
	"CLAUDE_CODE_DISABLE_ATTACHMENTS": "1", "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1", "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
	"CLAUDE_CODE_MAX_WEB_SEARCHES_PER_SESSION": "5",
}
""" The last one bounds the searches of an answer, those after it failing. """
FOLDER: str = Path.home().anchor
""" Where it runs, which the model is told: a folder that does not name the user. """
LINE_BYTES: int = 2**24
TURN_S: float = 300.0


# Classes
class NotIsolatedError(Exception):
	""" It had something to act with, and was stopped before it answered. """


# Functions
async def answer(
	system_prompt: str, messages: str, *, model: str, effort: str, config: Path | None = None, token: Path | None = None,
) -> str:
	""" What the model answers, by a process of its own that keeps nothing.

	Args:
		messages: JSON, whose `@` are written as escapes.
		config:   The folder of the account, as `environment` takes it.
		token:    The file of its token.

	Raises:
		NotIsolatedError: It has another tool than the search, or an MCP server.
		OSError:          It did not start, ended without an answer, was refused one by Claude, or took more than `TURN_S`.
	"""
	return await turn(
		[*stream.helper(system_prompt, model, effort, SEARCH), *OPTIONS], messages, read,
		folder=FOLDER, env=environment(config, token) | VARIABLES, limit_s=TURN_S,
	)


async def turn(
	arguments: Sequence[str], messages: str, read: Callable[[asyncio.StreamReader], Awaitable[str]], *,
	folder: str, env: dict[str, str], limit_s: float,
) -> str:
	""" What `read` finds in the output of a `claude` given one prompt, stopped with all it started when it does not end by itself. """
	process = await asyncio.create_subprocess_exec(
		*COMMAND, *arguments[1:], cwd=folder, env=env,
		stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, limit=LINE_BYTES, creationflags=NO_WINDOW,
	)
	assert process.stdin
	assert process.stdout
	try:
		async with asyncio.timeout(limit_s):
			process.stdin.write(stream.prompt(messages.replace("@", "\\u0040")).encode())
			process.stdin.close()
			return await read(process.stdout)
	finally:
		if process.returncode is None:
			await asyncio.to_thread(stp.kill_process_tree, process.pid)
			await process.wait()


async def read(output: asyncio.StreamReader) -> str:
	checked = False
	while line := await output.readline():
		for event in stream.read(line.decode()):
			match event:
				case stream.Started(tools=tools, servers=servers):
					if set(tools) - {SEARCH} or servers:
						raise NotIsolatedError(f"{len(tools)} tools and {len(servers)} MCP servers")
					checked = True
				case stream.Used(tool=tool) | stream.Asked(tool=tool) if tool != SEARCH:
					raise NotIsolatedError(tool)
				case stream.Finished(failed=False, text=text) if checked:
					return text
				case stream.Finished(text=text):
					raise ConnectionError(text)
				case _:
					pass
	raise ConnectionError("claude stopped")

