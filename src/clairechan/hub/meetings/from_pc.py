""" The meetings the PC transcribes, whose files the hub copies so that they are read while the PC is off. """
# Imports
import asyncio
import uuid
from typing import TYPE_CHECKING, assert_never

from clairechan.hub.store.meetings import Line, Meeting
from clairechan.hub_protocol import transcriptions

if TYPE_CHECKING:
	from clairechan.hub.meetings.course import Meetings

# Constants
ANSWER_S: float = 15.0


# Functions
async def ask(meetings: Meetings, *, on: bool) -> str:
	""" Has the PC transcribe a meeting, or stop, and says why it does not, empty when it does. """
	request = uuid.uuid4().hex
	answer = meetings.asked[request] = asyncio.get_running_loop().create_future()
	try:
		if not await meetings.hub.send_runner("pc", transcriptions.Meet(request=request, on=on)):
			return "The PC is not connected."
		return await asyncio.wait_for(answer, ANSWER_S)
	except TimeoutError:
		return "The PC did not answer."
	finally:
		del meetings.asked[request]


async def connected(meetings: Meetings, runner: str) -> None:
	""" Tells the PC, as it connects, the files the hub has, which it sends the others of. """
	if runner == "pc":
		kept = {file: changed for meeting in meetings.hub.store.meetings() for file, changed in meeting.files.items()}
		await meetings.hub.send_runner(runner, transcriptions.KeptTranscripts(kept=kept))


async def on_message(meetings: Meetings, runner: str, message: transcriptions.FromPc) -> None:
	if runner != "pc":
		return
	match message:
		case transcriptions.Met(request=request, refused=refused):
			if (answer := meetings.asked.get(request)) and not answer.done():
				answer.set_result(refused)
		case transcriptions.Transcript():
			await on_transcript(meetings, message)
		case transcriptions.Recorded():
			await on_recorded(meetings, message)
		case _:
			assert_never(message)


async def on_transcript(meetings: Meetings, told: transcriptions.Transcript) -> None:
	""" Copies a file. Of the several a meeting may have, the last changed is shown. """
	meeting = meeting_of(meetings, told)
	if told.changed >= max(meeting.files.values(), default=0) and not meeting.deleted:
		meeting.lines = [Line(at=line.at, until=line.at, who=line.who, text=line.text) for line in told.sentences]
		meeting.length = max((line.at for line in meeting.lines), default=0)
	meeting.files[told.file] = told.changed
	await meetings.keep(meeting)


async def on_recorded(meetings: Meetings, now: transcriptions.Recorded) -> None:
	""" Follows what the PC transcribes: a meeting it is done with gets its report, unless nothing was said in it. """
	for meeting in [meetings.hub.store.meeting(meeting_id) for meeting_id in meetings.live - meetings.closings.keys()]:
		if meeting.source == "phone" or meeting.id == now.meeting:
			continue
		if meeting.lines:
			meetings.close(meeting.id)
		else:
			await meetings.forget(meeting)

	if now.meeting and now.meeting not in meetings.closings:
		meeting = meeting_of(meetings, now)
		if not meeting.deleted and meeting.stage != now.stage:
			meeting.stage = now.stage
			await meetings.keep(meeting)


def meeting_of(meetings: Meetings, told: transcriptions.Transcript | transcriptions.Recorded) -> Meeting:
	try:
		return meetings.hub.store.meeting(told.meeting)
	except KeyError:
		return Meeting(id=told.meeting, started=told.started, source="pc", stage="done")

