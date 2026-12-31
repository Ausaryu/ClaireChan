""" The transcriptions of the PC, which reach the hub as their files change, and the ones its clients start and stop. """
# Imports
import asyncio
import json
import os
from pathlib import Path

import pytest
import recording as recording_module
from hub_clients import decoded
from PySide6.QtWidgets import QApplication
from stouputils.typing import JsonDict
from test_meeting import recording
from waiting import eventually_async

from clairechan import config
from clairechan.app.hub_link import meetings
from clairechan.app.hub_link.link import HubLink
from clairechan.hub_protocol import to_hub
from clairechan.voice import meeting

# Constants
FIXTURES: tuple[object, ...] = (recording,)
""" The fixture of another module that a test here asks for by its name. """


# Classes
class Socket:
	def __init__(self) -> None:
		self.sent: list[JsonDict] = []

	async def send(self, message: str) -> None:
		recording_module.RECORDER.wire(recording_module.RUNNER_TO_HUB, message)
		self.sent.append(json.loads(message))


# Functions
def written(path: Path, text: str, at: float) -> None:
	path.write_text(text, encoding="utf-8")
	os.utime(path, (at, at))


def test_the_hub_gets_the_transcriptions_it_lacks_then_each_change_and_the_end(
	app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	state = tmp_path / "meeting.json"
	monkeypatch.setattr(config, "TRANSCRIPTIONS", tmp_path)
	monkeypatch.setattr(meeting, "STATE", state)
	monkeypatch.setattr(meetings, "POLL_S", 0.01)
	known, live = tmp_path / "Réunion_2026-12-01_10-00.txt", tmp_path / "Réunion_2026-12-22_21-02.txt"
	written(known, "[10:00:05] Moi : Déjà là.\n", 100.0)
	written(live, "[21:02:05] PC : Bonjour.\n", 200.0)
	state.write_text(json.dumps({"path": str(live)}), encoding="utf-8")
	link, socket = HubLink("token", "wss://hub.test/ws/runner", local=tmp_path), Socket()
	link.socket = socket

	def sent(kind: str) -> list[JsonDict]:
		return [message for message in socket.sent if message["kind"] == kind]

	async def follow() -> None:
		await link.handle(decoded({"kind": "transcripts", "kept": {known.name: 100.0}}))
		await eventually_async(lambda: len(sent("recorded")) == 1, "the meeting being transcribed")
		written(live, "[21:02:05] PC : Bonjour.\n[21:03:10] Moi : Salut.\n", 300.0)
		await eventually_async(lambda: len(sent("transcript")) == 2, "its new line")
		state.unlink()
		await eventually_async(lambda: len(sent("recorded")) == 2, "its end")
		link.socket = None
		await eventually_async(lambda: not meetings.FOLLOWING, "the files to be left alone once the hub is away")

	asyncio.run(follow())
	assert [(each["meeting"], each["file"], each["changed"]) for each in sent("transcript")] == [
		("2026-12-22-21-02", live.name, 200.0), ("2026-12-22-21-02", live.name, 300.0),
	]
	assert sent("transcript")[1]["sentences"] == [
		{"at": 5.0, "who": "PC", "text": "Bonjour."}, {"at": 70.0, "who": "Moi", "text": "Salut."},
	]
	assert [each["meeting"] for each in sent("recorded")] == ["2026-12-22-21-02", ""]


def test_a_client_of_the_hub_has_the_pc_transcribe_and_is_told_why_it_does_not(
	app: QApplication, recording: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	sent: list[to_hub.Frame] = []

	def send(_link: HubLink, message: to_hub.Frame) -> None:
		sent.append(message)

	monkeypatch.setattr(HubLink, "send", send)
	link = HubLink("token", "wss://hub.test/ws/runner", local=tmp_path)

	def asked(request: str, *, on: bool) -> JsonDict:
		asyncio.run(link.handle(decoded({"kind": "meet", "request": request, "on": on})))
		answer: JsonDict = json.loads(to_hub.ENCODER.encode(sent[-1]))
		assert answer["request"] == request
		return answer

	assert asked("1", on=True)["refused"] == ""
	assert meeting.MEETING.running.is_set()
	assert asked("2", on=False)["refused"] == ""
	assert not meeting.MEETING.running.is_set()
	config.USER_CONFIG.parent.mkdir(exist_ok=True)
	config.USER_CONFIG.write_text('meeting_microphones = ["Blue Yeti"]\n', encoding="utf-8")
	assert "Microphone (RODE NT-USB)" in asked("3", on=True)["refused"]

