""" The interactive `claude` the app runs in a hidden pseudo-terminal, for the remote control mode and to write to a child session:
what the app types into it, and what it recognises on the screen it draws back. """
# Imports
import re
from contextlib import suppress
from itertools import pairwise, takewhile

import psutil
import pyte

from clairechan.claude_code import panels

# Constants
UTF8: tuple[str, ...] = ("cmd.exe", "/c", "chcp", "65001", ">nul", "&&")
""" Put before the command: without it the pseudo console feeds Claude Code accented letters in cp850. """
RULE: str = chr(0x2500)
""" Draws the line over the prompt box. """
PROMPT: str = chr(0x276F)
""" Starts the line the user types on, and the chosen option of a dialog. In the app's hidden terminal it is a plain `>`. """
SCROLLED: re.Pattern[str] = re.compile(r" \d+ more ")
""" In the rule over the prompt box, once it only shows the last rows of what it holds: 20 on a screen of 50. """
SESSION_URL: re.Pattern[str] = re.compile(r"https://claude\.ai/code/session_\w+")
RESUME_DIALOG: str = "Resume full session as-is"
""" Option of the dialog Claude Code shows when it resumes a large session after a long pause. """
ACCOUNT_DIALOG: re.Pattern[str] = re.compile(
	r"^ *(?:This session belongs to another account|Copy this session to \S+\?) *\n(?:.*\n)*?"
	rf" *[{PROMPT}>] (Exit Claude Code|Change login|Copy to|Go Back|Continue)\b",
	re.MULTILINE,
)
""" The dialog Claude Code answers a prompt with when another account wrote the session, then its confirmation, each up to its
chosen option. """
UP, DOWN, ENTER = "\x1b[A", "\x1b[B", "\r"
ACCOUNT_KEYS: dict[str, str] = {
	"Exit Claude Code": DOWN, "Change login": DOWN, "Copy to": ENTER, "Go Back": UP, "Continue": ENTER,
}
""" The key that leads from each option of those dialogs to the copy of the session to this account. """
FLAGS: tuple[str, ...] = (
	"--remote-control", "--permission-mode", "--model", "--mcp-config", "--allowedTools", "--settings",
	"--append-system-prompt", "--resume", "--session-id", "--add-dir", "--effort", "--autocompact",
)
""" The options `claude` is started with in this mode, which its `--help` must still list. """
BULLET: str = chr(0x2022)
""" Starts the notice over the prompt box, unlike the bullet of a reply, which may quote it. """
BLOCKED: re.Pattern[str] = re.compile(
	rf"^{BULLET} Blocked by auto mode: (.+)\n((?:  .*\n)+?)  .*ctrl\+x o to allow once", re.MULTILINE
)
""" The notice Claude Code ends a turn with over a call auto mode blocked: why, the call, then the keys that answer it. """
ALLOW_ONCE: str = "\x18o"
""" The keys that have Claude retry that call once, adding no permission rule. No key refuses it. """
ESCAPE: str = "\x1b"
""" Interrupts the running turn without its Stop hook. What the prompt box holds stays there. """
BACKGROUND: str = "\x02"
""" Ctrl+B: the commands and agents the turn waits for go on in the background. Without any, it moves the cursor of the prompt box. """
COUNTED: re.Pattern[str] = re.compile(r"^\S \S.* \((?:.* )?[\u2191\u2193] (\d\S*) tokens\b.*\) *$", re.MULTILINE)
""" The line over the prompt box during a turn, once its first token came. """
COMMAND_ROWS: int = 40
""" The most rows of the screen told of a command. """
UNKNOWN: re.Pattern[str] = re.compile(r"Unknown command: (/[\w:-]+)")
NAME: str = "ClaireChan"
""" Her sessions' name in the Code list of Claude's apps, followed by the conversation's title when it has one. """


# Classes
class Screen(pyte.Screen):
	""" What a hidden terminal shows, rebuilt from its output, as Claude Code only draws again the characters that change.

	>>> screen = Screen(4, 1)
	>>> pyte.Stream(screen).feed("中\\x1b[1;1Ha")
	>>> screen.text().rstrip()
	'a'
	"""
	def __init__(self, columns: int, lines: int) -> None:
		super().__init__(columns, lines)
		self.shown = [""] * lines
		""" The text of each line, as last read. """

	def text(self) -> str:
		""" Its lines, of which only those drawn since the last call are read again, from their cells:
		`display` raises on what is left of a wide character written over. """
		# A combining accent drawn at the start of a line changes the end of the line above, which pyte does not mark
		for y in self.dirty | {y - 1 for y in self.dirty if y}:
			self.shown[y] = "".join(self.buffer[y][x].data for x in range(self.columns))
		self.dirty.clear()
		return "\n".join(self.shown)


# Functions
def session_name(title: str) -> str:
	""" The session's name in Claude's apps: `NAME`, then the title, without the characters cmd.exe would read as its own syntax.

	>>> session_name(""), session_name("Météo & 100% (demain)")
	('ClaireChan', 'ClaireChan - Météo 100 demain')
	"""
	cleaned = re.sub(r"\s+", " ", re.sub(r"[^\w '.,-]", "", title)).strip()
	return f"{NAME} - {cleaned}" if cleaned else NAME


def lower_priority(pid: int) -> None:
	""" Puts a terminal just started below the user's programs, as the tests and builds its `claude` runs inherit it. """
	with suppress(psutil.Error):
		psutil.Process(pid).nice(getattr(psutil, "BELOW_NORMAL_PRIORITY_CLASS", 10))


def session_url(screen: str) -> str | None:
	""" The address Remote Control prints once the session is ready for prompts.

	>>> session_url("Remote Control active https://claude.ai/code/session_01AbC · /exit")
	'https://claude.ai/code/session_01AbC'
	>>> session_url("Starting") is None
	True
	"""
	return match.group() if (match := SESSION_URL.search(screen)) else None


def bottom(screen: str, count: int = 12) -> str:
	""" The last lines the screen shows, where Claude Code draws a dialog that waits for an answer.

	>>> bottom("a\\n   \\nb  \\nc", count=2)
	'b\\nc'
	"""
	return "\n".join([line.rstrip() for line in screen.splitlines() if line.strip()][-count:])


def outcome(screen: str) -> str:
	""" What the screen shows of the command just run: what came over the prompt box since the last thing typed,
	or the dialog it opened in place of the box.

	>>> outcome(f"{PROMPT} Bonjour\\nSalut\\n{PROMPT} /rename Essai\\n  Renamed\\n\\n{RULE * 3}\\n{PROMPT} \\n{RULE * 3}\\n auto mode")
	'  Renamed'
	>>> outcome("Select model\\n 1. Opus")
	'Select model\\n 1. Opus'
	"""
	if not takes_input(screen):
		return bottom(screen, COMMAND_ROWS)
	lines = screen.splitlines()
	*_, top, _under = (number for number, line in enumerate(lines) if line.startswith(RULE))
	typed = max((number for number, line in enumerate(lines[:top]) if line.startswith((PROMPT, ">"))), default=-1)
	return bottom("\n".join(lines[typed + 1:top]), COMMAND_ROWS)


def refuses(screen: str, text: str) -> bool:
	""" Whether the screen tells that the command a text starts with does not exist, in which case Claude Code dropped that text.

	>>> [refuses("  Unknown command: /site\\n  Args from unknown skill: is down", text) for text in ("/site is down", "/si")]
	[True, False]
	"""
	return text.split()[0] in UNKNOWN.findall(screen)


def takes_input(screen: str) -> bool:
	""" Whether the screen shows the prompt box, right under its rule, which the chosen option of a dialog is not.

	>>> takes_input(f"{RULE * 3} name {RULE}\\n{PROMPT} "), takes_input(f"{RULE * 3}\\n> ")
	(True, True)
	>>> takes_input(f"Do you want to proceed?\\n{PROMPT} 1. Yes")
	False
	"""
	return prompt_box(screen) is not None


def prompt_box(screen: str) -> str | None:
	""" What the prompt box holds, down to the rule under it, None when the screen shows no box.

	>>> [row.strip() for row in prompt_box(f"{RULE * 3} \\u2191 9 more {RULE * 3}\\n  Range\\n  le projet\\n{RULE * 9}").split("\\n")]
	['Range', 'le projet']
	"""
	lines = screen.splitlines()
	for number, (above, line) in enumerate(pairwise(lines), start=1):
		if above.startswith(RULE) and (line.startswith((PROMPT, ">")) or SCROLLED.search(above)):
			return "\n".join([line[1:], *takewhile(lambda each: not each.startswith(RULE), lines[number + 1:])])
	return None


def counted(screen: str) -> int:
	""" The tokens of the running turn the screen counts, which grow while the model reasons, 0 until its first one.

	>>> counted("* Forging... (38s \\u00b7 \\u2193 5.3k tokens \\u00b7 thinking with max effort)   "), counted("* Forging... (35s)")
	(5300, 0)
	"""
	return int(panels.tokens(shown[-1])) if (shown := COUNTED.findall(screen)) else 0


def asks(screen: str) -> bool:
	""" Whether the screen shows a dialog about a tool call, a permission or a question, which `ESCAPE` refuses. """
	return "esc to cancel" in bottom(screen, 3).lower()


def offers_yes(screen: str) -> bool:
	""" Whether the dialog shown allows a single call with its first option, the one chosen.

	>>> offers_yes(f" Do you want to proceed?\\n {PROMPT} 1. Yes\\n   2. No\\n tab to amend, esc to cancel")
	True
	>>> offers_yes(f" Would you like to proceed?\\n {PROMPT} 1. Yes, and use auto mode\\n   2. No\\n esc to cancel")
	False
	"""
	return asks(screen) and re.search(rf"^ *[{PROMPT}>] 1\. Yes *$", screen, re.MULTILINE) is not None


def ready_url(screen: str, account_choice: str | None) -> str | None:
	""" Remote Control's address once the session takes prompts, None before.
	It is empty for a session just copied from another account, which shows none.

	Args:
		account_choice: The last option chosen in the dialogs of `ACCOUNT_KEYS`, None when none was shown.

	>>> box = f"{RULE * 3}\\n{PROMPT} "
	>>> ready_url(box, "Continue"), ready_url(box, None) is None
	('', True)
	"""
	return session_url(screen) or ("" if account_choice == "Continue" and takes_input(screen) else None)


def blocked_call(screen: str) -> tuple[str, str] | None:
	""" Why auto mode blocked the call the screen offers to allow, and that call, None when it offers nothing.

	>>> blocked_call(f"{BULLET} Blocked by auto mode: Destructive  \\n  bash probe.sh  \\n  ctrl+x o to allow once")
	('Destructive', 'bash probe.sh')
	>>> blocked_call(f"  {BULLET} Blocked by auto mode: quoted\\n  ls\\n  ctrl+x o to allow once") is None
	True
	"""
	if not (match := BLOCKED.search(screen)):
		return None
	return match[1].strip(), "\n".join(line.strip() for line in match[2].splitlines())


def asks_to_resume(screen: str) -> bool:
	""" Whether the screen shows the dialog that Enter answers with its first option, "Resume from summary". """
	return RESUME_DIALOG in screen


def account_choice(screen: str) -> str | None:
	""" The option chosen in the dialogs about a session of another account, a key of `ACCOUNT_KEYS`, None when none is shown.

	>>> dialog = "  This session belongs to another account\\n  {} Exit Claude Code\\n  {} Copy to a@b.c and continue"
	>>> account_choice(dialog.format(PROMPT, " ")), account_choice(dialog.format(" ", PROMPT))
	('Exit Claude Code', 'Copy to')
	>>> account_choice(f"{PROMPT} Copy to a@b.c and continue") is None
	True
	"""
	return match[1] if (match := ACCOUNT_DIALOG.search(screen)) else None

