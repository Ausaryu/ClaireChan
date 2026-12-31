# Imports
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from hub_clients import ears, receive_until, runner, send
from starlette.testclient import WebSocketTestSession
from starlette.websockets import WebSocketDisconnect
from stouputils.typing import JsonDict
from waiting import eventually

from clairechan.hub.ears import BYTES_S, RATE, Samples
from clairechan.hub.meetings import OVER, course
from clairechan.hub.meetings.recording import Speech
from clairechan.hub.server import Hub, create_app
from clairechan.hub.store import Store
from clairechan.hub_protocol import transcriptions
from clairechan.voice.diarization import DiarizationError, Turn

# Constants
STARTED: float = 1766437320.0


# Classes
class Seconds:
	""" Stands in for the voice detector: each second of the sound is a sentence, a silent one included. """

	def __init__(self) -> None:
		self.start, self.rest = 0, np.zeros(0, np.float32)

	def __call__(self, samples: Samples, *, last: bool) -> list[Speech]:
		sound = np.concatenate((self.rest, samples))
		whole = len(sound) if last else len(sound) // RATE * RATE
		found = [Speech(self.start + at, sound[at:min(at + RATE, whole)]) for at in range(0, whole, RATE)]
		self.start, self.rest = self.start + whole, sound[whole:]
		return found


class Meetings:
	""" A hub whose meetings are cut, told apart and reported by fakes, with a phone and the PC paired. """

	def __init__(self, store: Store, client: TestClient) -> None:
		assert isinstance(client.app, FastAPI)
		self.store, self.client = store, client
		self.hub: Hub = client.app.state.hub
		self.phone, self.pc = store.pair("phone", "client"), store.pair("pc", "runner")
		self.answer = "# Le site\n\n## Résumé\n\nPerson 1 le met en ligne."
		self.read: list[str] = []
		self.hub.meetings.cutter, self.hub.meetings.voices = Seconds, self.voices
		self.hub.meetings.reporter = self.report

	def voices(self, wav: Path) -> list[Turn]:
		assert wav.stat().st_size > BYTES_S
		return [Turn(0.0, 1.0, 0), Turn(1.0, 9.0, 1)]

	def report(self, transcription: str) -> str:
		self.read.append(transcription)
		return self.answer

	def ask(self, method: str, path: str = "", body: JsonDict | None = None, status: int = 200) -> JsonDict:
		answer = self.client.request(method, f"/api/meetings{path}", json=body, headers={"Authorization": f"Bearer {self.phone}"})
		assert answer.status_code == status, answer.text
		told: JsonDict = answer.json() if answer.content else {}
		return told

	def listed(self) -> list[JsonDict]:
		listed: list[JsonDict] = self.client.get("/api/meetings", headers={"Authorization": f"Bearer {self.phone}"}).json()
		return listed

	def recording(self, meeting: str) -> WebSocketTestSession:
		return self.client.websocket_connect(f"/ws/meeting/{meeting}?token={self.phone}")

	def recorded(self, *sentences: str) -> str:
		""" A meeting a phone recorded whole, once it is over. """
		meeting: str = self.ask("POST", body={"source": "phone"})["id"]
		with self.recording(meeting) as phone:
			assert phone.receive_json() == {"have": 0}
			for sentence in sentences:
				phone.send_bytes(said(sentence))
			phone.send_text("end")
			self.over(meeting)
		return meeting

	def over(self, meeting: str) -> None:
		eventually(lambda: self.store.meeting(meeting).stage == "done" and not self.hub.meetings.closings, "the end of the meeting")

	def lines(self, meeting: str) -> list[tuple[float, str, str]]:
		return [(line.at, line.who, line.text) for line in self.store.meeting(meeting).lines]


# Fixtures
@pytest.fixture
def meetings(store: Store, client: TestClient) -> Meetings:
	return Meetings(store, client)


# Functions
def said(sentence: str) -> bytes:
	""" A second of sound the ears hear as the sentence. """
	return sentence.encode().ljust(BYTES_S, b"\0")


def transcript(file: str, changed: float, *sentences: transcriptions.Sentence) -> transcriptions.Transcript:
	return transcriptions.Transcript(meeting="m1", started=STARTED, file=file, changed=changed, sentences=list(sentences))


def test_a_phone_records_a_meeting_whose_voices_are_told_apart_and_whose_report_is_written(meetings: Meetings) -> None:
	with meetings.client.websocket_connect(f"/ws/client?token={meetings.phone}") as page:
		meeting = meetings.recorded("On ouvre lundi.", "", "Je prends les textes.")
		entries = [receive_until(page, "meeting")["entry"]]
		while entries[-1]["stage"] != "done":
			entries.append(receive_until(page, "meeting")["entry"])
	assert [stage for stage in ("recording", "voices", "report", "done") if stage in {entry["stage"] for entry in entries}] == [
		"recording", "voices", "report", "done",
	]

	shown = meetings.ask("GET", f"/{meeting}")
	assert (shown["meeting"]["title"], shown["meeting"]["report"]) == ("Le site", "## Résumé\n\nPerson 1 le met en ligne.")
	assert meetings.lines(meeting) == [(0.0, "Person 1", "On ouvre lundi."), (2.0, "Person 2", "Je prends les textes.")]
	assert meetings.read == ["<meeting>\n[00:00] Person 1: On ouvre lundi.\n[00:02] Person 2: Je prends les textes.\n</meeting>"]
	assert [(entry["id"], entry["length"], entry["lines"]) for entry in meetings.listed()] == [(meeting, 3.0, 2)]

	# A player asks for the ranges of the sound, which is erased 30 days later
	assert shown["sound_until"] > time.time() + course.SOUND_S - 60
	headers = {"Authorization": f"Bearer {meetings.phone}", "Range": "bytes=0-99"}
	sound = meetings.client.get(f"/api/meetings/{meeting}/sound", headers=headers)
	assert (sound.status_code, sound.headers["content-type"], len(sound.content)) == (206, "audio/mpeg", 100)
	assert [path.suffix for path in meetings.hub.meetings.folder.iterdir()] == [".mp3"]
	old = time.time() - course.SOUND_S - 1
	os.utime(meetings.hub.meetings.folder / f"{meeting}.mp3", (old, old))
	assert meetings.client.portal
	meetings.client.portal.call(meetings.hub.meetings.tend)
	assert meetings.ask("GET", f"/{meeting}")["sound_until"] == 0
	meetings.ask("GET", f"/{meeting}/sound", status=404)


def test_a_phone_that_lost_the_hub_or_whose_hub_restarted_sends_what_is_missing(meetings: Meetings, tmp_path: Path) -> None:
	meeting = meetings.ask("POST", body={"source": "phone"})["id"]
	with meetings.recording(meeting) as phone:
		phone.receive_json()
		phone.send_bytes(said("Un"))
		assert phone.receive_json() == {"have": BYTES_S}
		phone.send_bytes(said("Deux")[:100])
	with meetings.recording(meeting) as phone:
		assert phone.receive_json() == {"have": BYTES_S + 100}
		eventually(lambda: len(meetings.lines(meeting)) == 1, "the first sentence")
		# A page that follows the recording asks only for the lines it lacks
		assert [len(meetings.ask("GET", f"/{meeting}?after={known}")["meeting"].get("lines", [])) for known in (0, 1)] == [1, 0]

	# What a hub that starts again has not written yet is read again from the file
	app = create_app(meetings.store, ["127.0.0.0/8"], ears, machines=tmp_path / "machines.toml")
	with TestClient(app, client=("127.0.0.1", 50000)) as client:
		restarted = Meetings(meetings.store, client)
		with restarted.recording(meeting) as phone:
			assert phone.receive_json() == {"have": BYTES_S + 100}
			phone.send_bytes(said("Deux")[100:])
			phone.send_text("end")
			restarted.over(meeting)
		assert [text for _, _, text in restarted.lines(meeting)] == ["Un", "Deux"]

		# It takes no more sound
		with restarted.recording(meeting) as phone, pytest.raises(WebSocketDisconnect) as refused:
			phone.receive_json()
		assert refused.value.code == OVER


def test_a_step_that_fails_says_why_and_the_report_can_be_asked_again(meetings: Meetings) -> None:
	def broken(_wav: Path) -> list[Turn]:
		raise DiarizationError("no program")

	meetings.hub.meetings.voices, meetings.answer = broken, "You've hit your limit"
	meeting = meetings.recorded("On ouvre lundi.")
	kept = meetings.store.meeting(meeting)
	assert (kept.report, kept.failed) == (
		"", "The voices could not be told apart. The report could not be written: You've hit your limit",
	)
	assert meetings.lines(meeting) == [(0.0, "", "On ouvre lundi.")]

	meetings.ask("PATCH", f"/{meeting}", {"title": " Ouverture "}, status=204)
	meetings.answer = "# Le site\nLundi."
	meetings.ask("POST", f"/{meeting}/report", status=204)
	meetings.over(meeting)
	kept = meetings.store.meeting(meeting)
	assert (kept.title, kept.report, kept.failed) == ("Ouverture", "Lundi.", "")

	def late(_transcription: str) -> str:
		raise subprocess.TimeoutExpired("claude", 900)

	# A report that fails leaves the one before
	meetings.hub.meetings.reporter = late
	meetings.ask("POST", f"/{meeting}/report", status=204)
	meetings.over(meeting)
	kept = meetings.store.meeting(meeting)
	assert (kept.report, kept.failed) == ("Lundi.", "The report could not be written.")


def test_a_meeting_is_renamed_its_voices_named_and_it_is_deleted_with_its_sound(meetings: Meetings) -> None:
	meeting = meetings.recorded("Un", "Deux")
	meetings.ask("PATCH", f"/{meeting}", {"names": {"Person 1": " Alex ", "Person 2": " "}}, status=204)
	assert meetings.ask("GET", f"/{meeting}")["meeting"]["names"] == {"Person 1": "Alex"}
	meetings.ask("DELETE", f"/{meeting}", status=204)
	assert (meetings.listed(), list(meetings.hub.meetings.folder.iterdir())) == ([], [])
	meetings.ask("GET", f"/{meeting}", status=404)

	live = meetings.ask("POST", body={"source": "phone"})["id"]
	assert meetings.ask("DELETE", f"/{live}", status=409) == {"error": "This meeting is not over."}


def test_a_meeting_whose_phone_never_came_back_ends_by_itself(meetings: Meetings, monkeypatch: pytest.MonkeyPatch) -> None:
	meeting = meetings.ask("POST", body={"source": "phone"})["id"]
	with meetings.recording(meeting) as phone:
		phone.receive_json()
		phone.send_bytes(said("Un"))
		phone.receive_json()
	assert meetings.client.portal
	meetings.client.portal.call(meetings.hub.meetings.tend)
	assert meetings.store.meeting(meeting).stage == "recording"
	assert meetings.client.portal.call(meetings.hub.working, "server")

	monkeypatch.setattr(course, "AWAY_S", -1)
	meetings.client.portal.call(meetings.hub.meetings.tend)
	meetings.over(meeting)
	assert (meetings.lines(meeting), meetings.store.meeting(meeting).title) == ([(0.0, "Person 1", "Un")], "Le site")
	assert not meetings.client.portal.call(meetings.hub.working, "server")


def test_the_sentences_of_a_phone_are_written_by_the_pc_while_it_is_on(meetings: Meetings) -> None:
	with runner(meetings.client, meetings.pc) as pc:
		meeting = meetings.ask("POST", body={"source": "phone"})["id"]
		with meetings.recording(meeting) as phone:
			phone.receive_json()
			phone.send_bytes(said("Le cite") + said(""))
			asked = receive_until(pc, "transcribe")
			pc.send_json({"kind": "transcribed", "request": asked["request"], "text": "Le site"})
			phone.send_text("end")
			meetings.over(meeting)
	assert [text for _, _, text in meetings.lines(meeting)] == ["Le site"]


def test_the_transcriptions_of_the_pc_are_copied_and_the_one_it_ends_gets_its_report(meetings: Meetings) -> None:
	first, named, second = (
		transcriptions.Sentence(at=at, who=who, text=text)
		for at, who, text in ((2.0, "PC", "Bonjour."), (2.0, "Personne 1", "Bonjour."), (65.0, "Moi", "Salut."))
	)
	with runner(meetings.client, meetings.pc) as pc:
		assert receive_until(pc, "transcripts") == {"kind": "transcripts", "kept": {}}
		send(pc, transcriptions.Recorded(meeting="m1", started=STARTED))
		send(pc, transcript("Réunion.txt", 1.5, first, second))
		eventually(lambda: [entry["lines"] for entry in meetings.listed()] == [2], "the meeting of the PC")
		assert [(entry["source"], entry["stage"], entry["started"], entry["length"]) for entry in meetings.listed()] == [
			("pc", "recording", STARTED, 65.0),
		]
		# The copy that names the voices is shown, whenever the first file reaches the hub
		send(pc, transcript("Réunion_interlocuteurs.txt", 3.5, named, second))
		send(pc, transcript("Réunion.txt", 2.5, first, second))
		send(pc, transcriptions.Recorded())
		eventually(lambda: meetings.read, "the report")
		meetings.over("m1")
		assert meetings.read == ["<meeting>\n[00:02] Personne 1: Bonjour.\n[01:05] Moi: Salut.\n</meeting>"]

		# A deleted one stays so, though the PC has its files
		meetings.ask("DELETE", "/m1", status=204)
		send(pc, transcript("Réunion.txt", 9.5, first))
		eventually(lambda: meetings.store.meeting("m1").files["Réunion.txt"] == 9.5, "the changed file")
		assert meetings.listed() == []
	with runner(meetings.client, meetings.pc) as pc:
		assert receive_until(pc, "transcripts")["kept"] == {"Réunion.txt": 9.5, "Réunion_interlocuteurs.txt": 3.5}


def test_a_page_has_the_pc_transcribe_and_is_told_why_it_does_not(meetings: Meetings) -> None:
	assert meetings.ask("POST", body={"source": "pc"}, status=409) == {"error": "The PC is not connected."}
	with runner(meetings.client, meetings.pc) as pc, ThreadPoolExecutor(1) as page:
		for on, refused, status in ((True, "", 200), (True, "No microphone.", 409), (False, "", 200)):
			asking = page.submit(meetings.ask, "POST", body={"source": "pc", "on": on}, status=status)
			asked = receive_until(pc, "meet")
			assert asked["on"] is on
			send(pc, transcriptions.Met(request=asked["request"], refused=refused))
			assert asking.result(10) == ({"error": refused} if refused else {"id": ""})

