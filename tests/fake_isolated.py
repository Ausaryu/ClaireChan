""" Plays the `claude` that answers in a forum: it notes how it was started and what it was given, then answers as the test says.

Its first argument is a folder: `answers.json` holds what it answers at each start, `tools.json` the tools it says it has,
`uses.json` those it calls with their inputs, and `started.jsonl` what it notes.
"""
# Imports
import json
import os
import sys
import time
from pathlib import Path


# Functions
def main() -> None:
	folder = Path(sys.argv[1])
	started = folder / "started.jsonl"
	number = len(started.read_text(encoding="utf-8").splitlines()) if started.exists() else 0
	given = json.loads(sys.stdin.read())["message"]["content"]
	post = Path("post.json")
	others = post.read_text(encoding="utf-8") if post.exists() else ""
	with started.open("a", encoding="utf-8") as notes:
		notes.write(json.dumps({
			"arguments": sys.argv[2:], "environment": dict(os.environ), "folder": str(Path.cwd()), "given": given, "at": time.time(),
			"others": others,
		}) + "\n")
	tools = json.loads((folder / "tools.json").read_text(encoding="utf-8"))
	answers = json.loads((folder / "answers.json").read_text(encoding="utf-8"))
	print(json.dumps({"type": "system", "subtype": "init", "session_id": "s", "tools": tools, "mcp_servers": []}))
	uses = folder / "uses.json"
	called: list[tuple[str, dict[str, str]]] = json.loads(uses.read_text(encoding="utf-8")) if uses.exists() else []
	for tool, tool_input in called:
		block = {"type": "tool_use", "id": "t", "name": tool, "input": tool_input}
		print(json.dumps({"type": "assistant", "message": {"content": [block]}}))
	print(json.dumps({"type": "result", "is_error": False, "result": answers[number]}))


if __name__ == "__main__":
	main()

