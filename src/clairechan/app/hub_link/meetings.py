""" The meetings the PC transcribes, told to the hub as their files change, and started or stopped as its clients ask. """
# Imports
import asyncio
import json
import logging
import re
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from websockets.exceptions import WebSocketException

from clairechan import config
from clairechan.hub_protocol import to_hub, transcriptions

if TYPE_CHECKING:
	from clairechan.app.hub_link.link import HubLink
	from clairechan.hub_protocol.connection import Socket

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
POLL_S: float = 5.0
STARTED: re.Pattern[str] = re.compile(r"\d{4}-\d\d-\d\d[ _]\d\d-\d\d")
""" When a meeting started, in the name of each of its files. """
SENTENCE: re.Pattern[str] = re.compile(r"\[(\d\d):(\d\d):(\d\d)\] (?:([^:]{1,40}?) ?: )?(.*)")
FOLLOWING: set[asyncio.Task[None]] = set()
""" The tasks that follow the files, kept until the connection they tell is lost. """


# Functions
def follow_soon(link: HubLink, socket: Socket, kept: dict[str, float]) -> None:
	following = asyncio.create_task(follow(link, socket, dict(kept)))
	FOLLOWING.add(following)
	following.add_done_callback(FOLLOWING.discard)


async def follow(link: HubLink, socket: Socket, kept: dict[str, float]) -> None:
	""" While the connection lasts, sends the files the hub has not `kept` as they are, then which meeting the PC transcribes. """
	told: transcriptions.Recorded | None = None
	while link.socket is socket:
		try:
			# Read before the files, so that the last lines of a meeting reach the hub before its end does
			now = recorded()
			for transcript in await asyncio.to_thread(lambda: list(changed(config.TRANSCRIPTIONS, kept))):
				await socket.send(to_hub.ENCODER.encode(transcript).decode())
				kept[transcript.file] = transcript.changed
			if now != told:
				await socket.send(to_hub.ENCODER.encode(now).decode())
				told = now
		except WebSocketException:
			return
		except (OSError, ValueError) as error:
			LOG.warning("The transcriptions could not be read, tried again in %s s: %s", POLL_S, error)
		await asyncio.sleep(POLL_S)


def recorded() -> transcriptions.Recorded:
	""" The meeting being transcribed, which an app that starts again may have yet to go on with, or whose voices are told apart. """
	# Imported at run time, its audio libraries set COM's thread mode before `voice.mixer` can, and the app fails to start
	from clairechan.voice.meeting import MEETING, STATE

	if STATE.exists():
		path = Path(json.loads(STATE.read_text(encoding="utf-8"))["path"])
		return transcriptions.Recorded(*started(path.name))
	if MEETING.naming.is_alive():
		return transcriptions.Recorded(*started(MEETING.path.name), stage="voices")
	return transcriptions.Recorded()


def changed(folder: Path, kept: dict[str, float]) -> Iterator[transcriptions.Transcript]:
	""" The transcriptions of the folder that are not `kept` as they are, those of a meeting in the order they were written. """
	files = sorted((path.stat().st_mtime, path) for path in folder.glob("*.txt") if STARTED.search(path.name))
	for at, path in files:
		if kept.get(path.name) != at:
			meeting, start = started(path.name)
			sentences = list(sentences_of(path.read_text(encoding="utf-8", errors="replace"), datetime.fromtimestamp(start)))
			yield transcriptions.Transcript(meeting=meeting, started=start, file=path.name, changed=at, sentences=sentences)


def started(name: str) -> tuple[str, float]:
	""" The id of the meeting a file tells and when it started, both in its name.

	>>> started("Réunion_2026-12-22_21-02_interlocuteurs.txt")[0], started("Réunion 2026-10-13 21-43.txt")[0]
	('2026-12-22-21-02', '2026-10-13-21-43')
	"""
	found = STARTED.search(name)
	meeting = re.sub("[ _]", "-", found[0]) if found else ""
	return meeting, datetime.strptime(meeting, "%Y-%m-%d-%H-%M").timestamp()


def sentences_of(text: str, start: datetime) -> Iterator[transcriptions.Sentence]:
	""" The sentences of a transcription, a line without a time taking the one before.

	>>> lines = "[23:59:30] Moi : Bonsoir.\\n[00:00:10] Personne 1 : Salut : ça va ?\\nUne note\\n"
	>>> [(line.at, line.who, line.text) for line in sentences_of(lines, datetime(2026, 12, 22, 23, 59))]
	[(30.0, 'Moi', 'Bonsoir.'), (70.0, 'Personne 1', 'Salut : ça va ?'), (70.0, '', 'Une note')]
	"""
	at = 0.0
	for line in filter(None, map(str.strip, text.splitlines())):
		if not (found := SENTENCE.fullmatch(line)):
			yield transcriptions.Sentence(at=at, who="", text=line)
			continue
		hours, minutes, seconds, who, said = found.groups()
		clock = 3600 * int(hours) + 60 * int(minutes) + int(seconds)
		# A meeting may go past midnight
		at = float((clock - 3600 * start.hour - 60 * start.minute) % 86400)
		yield transcriptions.Sentence(at=at, who=who or "", text=said)


def answer(asked: transcriptions.Meet) -> transcriptions.Met:
	""" Starts or stops the transcription as a client asks, on the Qt thread as when she is asked aloud. """
	from clairechan.voice.meeting import MEETING

	said = MEETING.start_as_configured() if asked.on else MEETING.stop()
	return transcriptions.Met(request=asked.request, refused=said if asked.on and not MEETING.running.is_set() else "")

