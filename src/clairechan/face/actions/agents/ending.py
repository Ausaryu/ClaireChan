""" What the end of a sister session tells: its report read for the user, and what the conversation that started it learns. """
# Imports
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from clairechan.claude_code import transcripts
from clairechan.conversations import accounts
from clairechan.hub_protocol import session_messages
from clairechan.i18n import tr

# Constants
REPORT_PATH: re.Pattern[str] = re.compile(r"""(?:[A-Za-z]:[\\/]|/)[^\s"'`]*rapport\.md""")
STATUS_MARK: re.Pattern[str] = re.compile(r"^[🟢🟡🔴⚪]\s*")
ASKED_CHARS: int = 200


# Classes
@dataclass(frozen=True)
class Ending:
	""" A sister session that ended, with what its report tells the user. """
	name: str
	id: str
	asked: str
	""" The last thing the user typed into it, empty when its brief or another session had it work. """
	status: str
	""" The first line of the report, or of the last reply when it wrote no report since it was last asked something. """
	to_do: tuple[str, ...]
	""" The items of the report's `À toi`. """
	decisions: tuple[str, ...]
	""" The questions of the report's `Décisions`. """
	failed: bool
	quiet: bool
	""" Whether the user wrote to it themselves, so that it needs no announcing. """
	wake: bool
	""" Whether she asked to be woken for its end. """
	dream: bool = False
	""" Whether it is the dream of the shared memory. """
	parent: str = ""
	""" The id of the conversation that started it, the only one told its end, empty when none did. """
	report: str = ""
	""" The path of its report, empty when it wrote none since it was last asked something. """

	@property
	def shown(self) -> str:
		""" The bubble: the status, each item the user must act on, and the decisions that wait. """
		lines = [self.status, *(f"- {item}" for item in self.to_do)]
		if self.decisions:
			lines.append(tr("Decisions: ", "Décisions : ") + " / ".join(self.decisions))
		return f"{self.name}\n" + "\n".join(lines)

	@property
	def spoken(self) -> str:
		return STATUS_MARK.sub("", self.status)

	@property
	def source(self) -> str:
		""" Where the whole report is, for the conversation told the end to choose what it passes on. """
		return self.report and tr(
			f" (full report, from which you choose what to pass on: {self.report})",
			f" (rapport complet, d'où tu choisis ce que tu transmets : {self.report})",
		)

	@property
	def note(self) -> str:
		""" What the conversation that started it is told at its next turn, a line. """
		if self.quiet and self.asked:
			return tr(
				f'The user asked sister session {self.name} ({self.id}): "{self.asked}". It ended: {self.status}',
				f"L'utilisateur a demandé à la session sœur {self.name} ({self.id}) : « {self.asked} ». Elle a fini : {self.status}",
			) + self.source
		return tr(
			f"Sister session {self.name} ({self.id}) ended: {self.status}",
			f"La session sœur {self.name} ({self.id}) a fini : {self.status}",
		) + self.source

	@property
	def wake_prompt(self) -> str:
		""" What wakes the conversation that started it: the report is already read, and the user already told. """
		return tr(
			f"The sister session {self.name} ({self.id}) has finished and the user was told: {self.shown}",
			f"La session sœur {self.name} ({self.id}) a fini et l'utilisateur est prévenu : {self.shown}",
		) + self.source


# Functions
def read(name: str, child_id: str, session: str, *, failed: bool, quiet: bool, wake: bool, dream: bool = False) -> Ending:
	""" Reads the child's transcript and the report its brief names, if it wrote one. """
	paths = accounts.Pool.held(accounts.FILE).transcripts(session) if session else []
	turns = transcripts.exchanges(row for path in paths for row in transcripts.read_rows(path))
	brief = next((text for kind, text in turns if kind == "prompt"), "")
	reply = next((text for kind, text in reversed(turns) if kind == "reply"), "")
	asked_at, asked = last_prompt(paths)

	# A report older than the last prompt tells of an earlier turn, or of an earlier session for the dream, which writes the same file
	named = [Path(path) for path in REPORT_PATH.findall(brief)]
	report = next((
		path for path in named if path.is_file() and path.stat().st_mtime >= datetime.fromisoformat(asked_at).timestamp()
	), None)
	status, to_do, decisions = summary(report.read_text(encoding="utf-8")) if report else (reply.partition("\n")[0], (), ())

	return Ending(
		name=name, id=child_id, asked="" if asked == brief or session_messages.received(asked) else asked[:ASKED_CHARS],
		status=status or tr("Ended.", "Terminé."), to_do=to_do, decisions=decisions,
		failed=failed, quiet=quiet, wake=wake, dream=dream,
		parent=session_messages.starter_of(brief), report=str(report or ""),
	)


def last_prompt(paths: list[Path]) -> tuple[str, str]:
	""" When a session was last written to, by the user or by another session, and the prompt, both empty for one never read. """
	last = (
		next(((row["timestamp"], text) for row in transcripts.rows_from_end(path) if (text := transcripts.prompt_in(row))), None)
		for path in paths
	)
	return max(filter(None, last), default=("", ""))


def summary(report: str) -> tuple[str, tuple[str, ...], tuple[str, ...]]:
	""" The status line, the items of `À toi` and the questions of `Décisions` of a report in the format of `REPORTS`.

	>>> report = "# Sujet\\n\\n🟢 Ça marche.\\n\\n## À toi\\n\\n- 🔴 **Patch** : à appliquer.\\n\\n## Décisions\\n\\n1. **Garder ?**"
	>>> summary(report)
	('🟢 Ça marche.', ('🔴 Patch : à appliquer.',), ('Garder ?',))
	"""
	lines = report.splitlines()
	status = next((line for line in lines if line.strip() and not line.startswith("#")), "")
	section = ""
	to_do: list[str] = []
	decisions: list[str] = []
	for line in lines:
		if line.startswith("## "):
			section = line[3:].strip()
		elif section == "À toi" and line.startswith("- "):
			to_do.append(line[2:].replace("**", ""))
		elif section == "Décisions" and re.match(r"\d+\. ", line):
			decisions.append(line.partition(" ")[2].replace("**", ""))
	return status, tuple(to_do), tuple(decisions)

