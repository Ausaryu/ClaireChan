""" The files that hold keys and passwords, which a session others write to never opens, whatever the user is asked. """
# Imports
import re
from collections.abc import Mapping

# Constants
NAMES: tuple[str, ...] = (
	".env", ".env.*", "*.pem", "*.key", "*.pfx", "*.p12", "*.ppk", "*.kdbx", "*.ovpn", "*.token", "id_rsa*", "id_ed25519*", ".netrc",
	".npmrc", ".pypirc", ".git-credentials", ".credentials.json", ".ssh/**", ".gnupg/**", ".aws/**", ".azure/**", ".kube/**",
)
""" As the rules of Claude Code name them, a folder with all it holds. """
RULES: tuple[str, ...] = tuple(f"Read(//**/{name})" for name in NAMES)
""" What `permissions.deny` takes. Claude Code follows it for its own reading tools and for the shell commands it knows. """
NAMED: re.Pattern[str] = re.compile(
	r"(?<![\w.-])(?:" + "|".join(re.escape(name.removesuffix("/**")).replace(r"\*", r"[\w.*-]*") for name in NAMES) + r")(?![\w-])",
	re.IGNORECASE,
)
""" One of them in a path or in a command, wherever the shell would find it. """
PLACES: tuple[str, ...] = ("file_path", "notebook_path", "path", "glob", "command", "attachments")
""" The arguments of a tool that say which files it works on. """


# Functions
def opens(tool: str, tool_input: Mapping[str, object]) -> bool:
	""" Whether a call names a file that may hold a secret, as far as its arguments show it.

	>>> opens("Read", {"file_path": "C:/shop/.env"}), opens("Bash", {"command": "cat ~/.ssh/config"})
	(True, True)
	>>> opens("Bash", {"command": "type server.KEY"}), opens("Glob", {"pattern": "**/*.pem"})
	(True, True)
	>>> opens("Read", {"file_path": "C:/shop/environment.md"}), opens("Grep", {"pattern": ".env", "path": "docs"})
	(False, False)
	"""
	places = (*PLACES, "pattern") if tool == "Glob" else PLACES
	return any(NAMED.search(str(tool_input[place])) for place in places if place in tool_input)

