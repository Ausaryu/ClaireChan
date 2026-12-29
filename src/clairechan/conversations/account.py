""" An account her conversations run on, and the folder it is logged in from. """
# Imports
import base64
import json
import logging
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from clairechan.claude_code import CONFIG

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
SHARED: tuple[str, ...] = ("rules", "skills", "memory", "hooks", "agents", "plugins")
""" The folders of `CONFIG` that each Claude account of its own folder links to, so all run with the same tools and memory. """


# Classes
@dataclass(frozen=True)
class Account:
	name: str
	config: Path | None = None
	""" The folder Claude Code keeps this account's login and transcripts in, None for `CONFIG`. """
	token: Path | None = None
	""" The file of its `claude setup-token` login, which outlasts the one of `config`: needed on a server nobody signs in to. """
	engine: str = "claude"
	""" What runs its conversations: `claude` (Claude Code) or `codex` (Codex, whose `config` is its `CODEX_HOME`). """
	reviewer: str = ""
	effort: str = ""

	@property
	def codex_models(self) -> list[str]:
		cache = (self.config or Path.home() / ".codex") / "models_cache.json"
		try:
			models: list[dict[str, str]] = json.loads(cache.read_text(encoding="utf-8")).get("models", [])
			return [model["slug"] for model in models if model.get("visibility") == "list" and model.get("slug")]
		except (OSError, ValueError, AttributeError, TypeError):
			return []

	def sister_model(self, requested: str) -> str:
		if requested != "astra":
			return requested

		versions = {
			tuple(map(int, match[1].split("."))): model for model in self.codex_models
			if (match := re.fullmatch(r"gpt-(\d+(?:\.\d+)*)-astra", model))
		}
		if not versions:
			raise ValueError("No Astra model in this account's Codex catalog. Specify an exact model ID.")
		return versions[max(versions)]

	@property
	def projects(self) -> Path:
		return (self.config or CONFIG) / "projects"

	@property
	def plan_label(self) -> str:
		if self.token:
			return ""

		try:
			if self.engine == "codex":
				path = (self.config or Path.home() / ".codex") / "auth.json"
				payload = json.loads(path.read_bytes())["tokens"]["id_token"].split(".")[1]
				claims = json.loads(base64.urlsafe_b64decode(payload + "==="))
				plan = claims["https://api.openai.com/auth"]["chatgpt_plan_type"]
				provider = "ChatGPT"
			else:
				path = (self.config or CONFIG) / ".credentials.json"
				plan = json.loads(path.read_bytes())["claudeAiOauth"]["subscriptionType"]
				provider = "Claude"
		except (OSError, ValueError, KeyError, IndexError, AttributeError, TypeError):
			return ""

		if not isinstance(plan, str) or not re.fullmatch(r"[a-zA-Z0-9 _-]{1,40}", plan):
			return ""
		return f"{provider} {plan.replace('_', ' ').title()}"

	def share_config(self) -> None:
		""" Gives a Claude account of its own folder the user's rules, skills, memory, hooks, agents and plugins as links, their
		CLAUDE.md as an import and a copy of their settings, refreshed at each start. Its login and transcripts stay its own. """
		if not self.config or self.engine != "claude" or self.config.resolve() == CONFIG.resolve():
			return
		self.config.mkdir(parents=True, exist_ok=True)
		for name in SHARED:
			link, target = self.config / name, CONFIG / name
			if not target.is_dir() or link.exists():
				continue
			# A symbolic link to a folder needs the developer mode on Windows, a junction does not
			if sys.platform != "win32":
				link.symlink_to(target, target_is_directory=True)
			elif subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, check=False).returncode:
				LOG.warning("Cannot link %s to %s: the account %s runs without it", link, target, self.name)

		if not (instructions := self.config / "CLAUDE.md").exists():
			instructions.write_text(f"@{(CONFIG / 'CLAUDE.md').as_posix()}\n", encoding="utf-8")
		if (settings := CONFIG / "settings.json").exists():
			shutil.copyfile(settings, self.config / "settings.json")

