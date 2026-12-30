""" A `claude` that acts on this PC for its user, who asked from elsewhere: in auto mode, whose own checks stay on.

No one can answer a permission request there, so Claude Code refuses what auto mode does not let through.
It loads none of the user's settings, memory, `CLAUDE.md`, hooks, skills nor MCP servers, as its answer is read by others.
The rules by which the user's settings refuse or ask are given again, and what asks is refused.

Auto mode takes what a prompt says for the user's will: the prompt holds the words of the user alone.
What others wrote waits in a file, which the session reads as it would any other.
"""
# Imports
import asyncio
import json
import tempfile
from collections.abc import Callable
from pathlib import Path

import msgspec

from clairechan.claude_code import CONFIG, environment, isolated, stream

# Constants
TOOLS: tuple[str, ...] = ("Bash", "PowerShell", "Read", "Edit", "Write", "Glob", "Grep", isolated.SEARCH)
""" No agent, no message to another session and no `WebFetch`. """
OPTIONS: tuple[str, ...] = ("--permission-mode", "auto", "--strict-mcp-config", "--disable-slash-commands")
OTHERS: str = "post.json"
""" The file that holds what others wrote. """
SECRETS: tuple[str, ...] = tuple(f"Read(//**/{name})" for name in (
	".env", ".env.*", "*.pem", "*.key", "*.pfx", "*.p12", "*.ppk", "*.kdbx", "*.ovpn", "id_rsa*", "id_ed25519*", ".netrc", ".npmrc",
	".pypirc", ".git-credentials", ".credentials.json", ".ssh/**", ".gnupg/**", ".aws/**", ".azure/**", ".kube/**",
))
SESSIONS: tuple[str, ...] = tuple(f"{shell}({name} *)" for shell in ("Bash", "PowerShell") for name in ("claude", "codex"))
""" Another session would act without its calls being told. """
TURN_S: float = 900.0


# Classes
class Rules(msgspec.Struct, frozen=True):
	deny: tuple[str, ...] = ()
	ask: tuple[str, ...] = ()


class Settings(msgspec.Struct, frozen=True):
	""" What is read of the user's settings: never their `allow` rules. """
	permissions: Rules = Rules()


# Functions
async def answer(
	system_prompt: str, asked: str, others: str, used: Callable[[stream.Used], None], *,
	model: str, effort: str, config: Path | None = None, token: Path | None = None,
) -> str:
	""" What the model answers once it did what the user asked.

	Args:
		asked:  The words of the user, and nothing of anyone else.
		others: What the file `OTHERS` of its folder holds.
		used:   Told each tool call, as the model makes it, but for the reading of that file.
		config: The folder of the account, as `environment` takes it.
		token:  The file of its token.

	Raises:
		NotIsolatedError: It has another tool than `TOOLS`, or an MCP server.
		OSError:          It did not start, ended without an answer, was refused one by Claude, or took more than `TURN_S`.
		ValueError:       The user's settings cannot be read, so nothing tells what they refuse.
	"""
	with tempfile.TemporaryDirectory(prefix="claire-forum-", ignore_cleanup_errors=True) as folder:
		file = Path(folder) / OTHERS
		file.write_text(others, encoding="utf-8")

		def told(call: stream.Used) -> None:
			if call.tool != "Read" or Path(folder, str(call.input.get("file_path"))) != file:
				used(call)

		return await isolated.turn(
			[*stream.helper(system_prompt, model, effort, ",".join(TOOLS)), *OPTIONS, "--settings", refusals(config)], asked,
			lambda output: read(output, told), folder=folder, env=environment(config, token) | isolated.VARIABLES, limit_s=TURN_S,
		)


def refusals(config: Path | None) -> str:
	""" The settings of the session: what those of the user refuse or ask about, the files of secrets and other sessions. """
	file = (config or CONFIG) / "settings.json"
	rules = msgspec.json.decode(file.read_bytes(), type=Settings).permissions if file.exists() else Rules()
	return json.dumps({"permissions": {"deny": [*rules.deny, *SECRETS, *SESSIONS], "ask": rules.ask}})


async def read(output: asyncio.StreamReader, used: Callable[[stream.Used], None]) -> str:
	checked = False
	while line := await output.readline():
		for event in stream.read(line.decode()):
			match event:
				case stream.Started(tools=tools, servers=servers):
					if set(tools) - set(TOOLS) or servers:
						raise isolated.NotIsolatedError(f"{len(tools)} tools and {len(servers)} MCP servers")
					checked = True
				case stream.Used():
					used(event)
				case stream.Finished(failed=False, text=text) if checked:
					return text
				case stream.Finished(text=text):
					raise ConnectionError(text)
				case _:
					pass
	raise ConnectionError("claude stopped")

