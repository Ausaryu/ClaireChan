""" Plays `codex app-server` for the tests: a thread, then turns answered "Codex: <prompt>", "push" asking to run a command,
"first" answered in a turn the next prompt joins, and "work" beginning a text then running until it is interrupted,
which drops the prompts that joined it, as Codex does.

Each line it reads is echoed to the file given as its first argument, so that a test sees what the runner sent.
"""
# Imports
import json
import sys
from pathlib import Path

import msgspec

# Constants
SEEN: Path = Path(sys.argv[1])
THREAD: str = "th1"


# Classes
class Text(msgspec.Struct):
	text: str


class TurnStart(msgspec.Struct):
	input: list[Text]
	name: str = msgspec.field(name="clientUserMessageId")


# Functions
def write(row: dict[str, object]) -> None:
	print(json.dumps(row), flush=True)


def read() -> dict[str, object] | None:
	line = sys.stdin.readline()
	if not line:
		return None
	with SEEN.open("a", encoding="utf-8") as seen:
		seen.write(line)
	return json.loads(line)


def message(text: str, phase: str) -> dict[str, object]:
	return {"type": "agentMessage", "id": "m", "text": text, "phase": phase}


def turn(number: object, start: TurnStart) -> None:
	text, about = start.input[0].text, {"threadId": THREAD, "turnId": "tu1"}
	begun: dict[str, object] = {"turn": {"id": "tu1", "status": "inProgress", "items": []}}
	write({"id": number, "result": begun})
	write({"method": "turn/started", "params": {"threadId": THREAD, **begun}})
	write({"method": "item/started", "params": {"item": {"type": "userMessage", "clientId": start.name}, **about}})
	if text == "work":
		write({"method": "item/started", "params": {"item": message("", "final_answer"), **about}})
		for words in ("I am wor", "king."):
			write({"method": "item/agentMessage/delta", "params": {"itemId": "m", "delta": words, **about}})
		while (row := read()) is not None and row.get("method") != "turn/interrupt":
			if row.get("method") == "turn/start":
				write({"id": row["id"], "result": begun})
		write({"id": row["id"] if row else 0, "result": {}})
		interrupted: dict[str, object] = {"id": "tu1", "status": "interrupted", "error": None, "items": []}
		write({"method": "turn/completed", "params": {"threadId": THREAD, "turn": interrupted}})
		return
	summary = ["**Reading the files**", "**Running the tests**"]
	write({"method": "item/completed", "params": {"item": {"type": "reasoning", "summary": [], "content": []}, **about}})
	write({"method": "item/completed", "params": {"item": {"type": "reasoning", "summary": summary, "content": []}, **about}})
	write({"method": "item/completed", "params": {"item": message("Je regarde.", "commentary"), "threadId": THREAD, "turnId": "tu1"}})
	text = joined(text, begun)

	if "push" in text:
		write({"id": 100, "method": "item/commandExecution/requestApproval", "params": {"command": "git push", "threadId": THREAD}})
		answer = read()
		decision = answer["result"]["decision"] if answer and isinstance(answer.get("result"), dict) else "?"  # type: ignore[index]
		text = f"{text} ({decision})"
	limits = {"primary": {"usedPercent": 30, "windowDurationMins": 300}, "secondary": {"usedPercent": 5, "windowDurationMins": 10080}}
	write({"method": "account/rateLimits/updated", "params": {"rateLimits": limits}})
	usage = {"last": {"totalTokens": 15985}, "total": {"totalTokens": 40210}, "modelContextWindow": 258400}
	write({"method": "thread/tokenUsage/updated", "params": {"threadId": THREAD, "turnId": "tu1", "tokenUsage": usage}})
	final = {"id": "tu1", "status": "completed", "error": None, "items": [message(f"Codex: {text}", "final_answer")]}
	write({"method": "turn/completed", "params": {"threadId": THREAD, "turn": final}})


def joined(text: str, begun: dict[str, object]) -> str:
	""" The prompt the turn ends on: after "first", which it answers, the one that joins it. """
	if text != "first" or not (row := read()):
		return text
	start = msgspec.convert(row["params"], TurnStart)
	answer = message("Codex: first\n<spoken-ja>はい</spoken-ja>", "final_answer")
	write({"method": "item/completed", "params": {"item": answer}})
	write({"id": row["id"], "result": begun})
	write({"method": "item/started", "params": {"item": {"type": "userMessage", "clientId": start.name}}})
	return start.input[0].text


def main() -> None:
	while (row := read()) is not None:
		method, number = row.get("method"), row.get("id")
		match method:
			case "initialize":
				write({"id": number, "result": {"userAgent": "fake"}})
			case "thread/inject_items":
				write({"id": number, "result": {}})
			case "thread/start":
				write({"id": number, "result": {"thread": {"id": THREAD}}})
				write({"method": "thread/started", "params": {"thread": {"id": THREAD}}})
			case "thread/resume":
				write({"id": number, "error": {"code": -32600, "message": "no rollout found"}})
			case "account/rateLimits/read":
				window = {"usedPercent": 37, "windowDurationMins": 300, "resetsAt": 1800000000}
				write({"id": number, "result": {"rateLimits": {"primary": window}}})
			case "thread/compact/start":
				write({"id": number, "result": {}})
				item = {"type": "contextCompaction", "id": "compact"}
				done = {"id": "tu2", "status": "completed", "items": [item]}
				write({"method": "turn/completed", "params": {"threadId": THREAD, "turn": done}})
			case "turn/start":
				turn(number, msgspec.convert(row.get("params"), TurnStart))
			case _:
				pass


if __name__ == "__main__":
	main()

