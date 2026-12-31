""" The meetings page in a headless Chrome on a real hub: a phone that records one, then its report, its voices and its sound. """
# Imports
import json
from pathlib import Path

import numpy as np
import pytest
import stouputils as stp
from fastapi import FastAPI
from hub_clients import ears
from pwa_pages import Devtools
from stouputils.typing import JsonDict
from test_hub_meetings import Seconds
from test_pwa_dictation import CountingEars, on_hub
from test_pwa_gestures import Gestures
from waiting import eventually

from clairechan.hub.ears import BYTES_S, Samples
from clairechan.hub.meetings.closing import shrink
from clairechan.hub.server import Hub, create_app
from clairechan.hub.store import Store
from clairechan.hub.store.meetings import Line, Meeting
from clairechan.voice.diarization import Turn

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser
OPENING: Meeting = Meeting(
	id="m1", started=1_790_000_000, source="phone", title="Opening of the shop", stage="done", length=100,
	lines=[
		Line(0, 4, "Person 1", "We open on Monday."), Line(5, 9, "Person 1", "The site must be ready."),
		Line(10, 14, "Person 2", "I take care of the texts."), Line(70, 74, "Person 1", "Then all is said."),
	],
	report="## Summary\n\nThe shop opens on Monday.\n\n## To do\n\n- **Person 2** writes the texts",
)
""" A meeting that is over, its second voice to be named. """
SHOWN: str = """({
	title: document.getElementById("meetings-title").textContent, path: location.pathname, errors: window.__errors,
	state: document.getElementById("meeting-state").textContent, clock: document.getElementById("meeting-clock").textContent,
	report: document.getElementById("meeting-report").checkVisibility() ? document.getElementById("meeting-report").innerText : "",
	turns: [...document.querySelectorAll("#meeting-turns .meeting-turn")].filter((turn) => turn.checkVisibility()).map((turn) => (
		[".meeting-who", ".meeting-at", "p"].map((part) => turn.querySelector(part)?.textContent ?? "")
	)),
	buttons: [...document.querySelectorAll("#meetings button")].filter((each) => each.checkVisibility() && each.textContent.trim())
		.map((each) => each.textContent.trim()),
	recording: document.getElementById("menu").classList.contains("recording"),
	wide: [...document.querySelectorAll("#meetings, #meetings *")].filter((each) => each.checkVisibility()
		&& each.getBoundingClientRect().right > innerWidth + 1).map((each) => each.id || each.className),
})"""
""" What the page shows of a meeting, `wide` being what goes past the edge of the screen. """


# Classes
class CountedWords(CountingEars):
	""" Hears a word more in each sentence than in the one before. """

	def __init__(self) -> None:
		self.words = 0

	def __call__(self, samples: Samples) -> str:
		assert samples.dtype == np.float32
		self.words += 1
		return f"Sentence {self.words}."


# Functions
def shown(page: Gestures) -> JsonDict:
	seen = page.run(SHOWN)
	assert stp.is_generic_instance(seen, dict[str, object])
	assert (seen["errors"], seen["wide"]) == ([], [])
	return seen


def click(page: Gestures, text: str) -> None:
	""" Presses the button of the page, or of the dialog over it, that reads `text`. """
	script = f"""(() => {{
		const buttons = [...document.querySelectorAll("dialog[open] button, #meetings button")];
		const found = buttons.find((each) => each.checkVisibility() && each.textContent.trim() === {json.dumps(text)});
		found?.scrollIntoView({{ block: "center" }});
		return found;
	}})()"""
	eventually(lambda: page.run(f"Boolean({script})"), f"the button {text}")
	page.press(script)


def reload_cut(page: Gestures) -> None:
	""" Loads the page again while it records, which cuts the recording. """
	page.run("location.reload()")
	eventually(lambda: page.run("window.__socket?.readyState === 1") and "Go on recording" in str(shown(page)["buttons"]), "the cut")


@pytest.fixture
def app(store: Store, tmp_path: Path) -> FastAPI:
	""" A hub whose meetings are cut by the second, told apart and reported by fakes, with one that is over and its sound. """
	app = create_app(store, ["127.0.0.0/8"], CountedWords(), machines=tmp_path / "machines.toml")
	hub: Hub = app.state.hub
	hub.meetings.cutter = Seconds
	hub.meetings.voices = lambda _wav: [Turn(0.0, 1.0, 0), Turn(1.0, 99.0, 1)]
	hub.meetings.reporter = lambda _transcription: "# A test\n\nPersonne 2 speaks the most."
	store.save_meeting(OPENING)
	hub.meetings.folder.mkdir()
	hub.meetings.sound("m1").write_bytes(bytes(100 * BYTES_S))
	shrink(hub.meetings.sound("m1"))
	return app


def test_a_phone_records_a_meeting_through_a_lost_connection_up_to_its_report(chrome: Devtools, store: Store, app: FastAPI) -> None:
	with on_hub(chrome, app, store, touch=True, path="meetings") as page:
		eventually(lambda: page.run("document.querySelectorAll('#meetings-cards .table-card').length"), "the list")
		click(page, "Record with this device")
		eventually(lambda: shown(page)["turns"], "the first sentence")
		during = shown(page)

		# What is said while the hub is away reaches it later, the recording going on with another page over it
		page.run("window.__dictations.at(-1).close()")
		eventually(lambda: "out of reach" in str(shown(page)["state"]), "the page to tell that the hub is away")
		page.press("document.getElementById('close-meetings')")
		page.press("document.getElementById('close-meetings')")
		assert shown(page)["recording"]
		eventually(lambda: page.run("window.__dictations.length > 1 && window.__dictations.at(-1).readyState"), "a new connection")
		page.run("document.getElementById('open-meetings').click()")
		click(page, "Show the recording")
		said = str(eventually(lambda: shown(page)["clock"], "the clock"))

		click(page, "End")
		eventually(lambda: "speaks the most" in str(shown(page)["report"]), "the report")
		after = shown(page)
		click(page, "Transcription")
		turns = shown(page)["turns"]
	assert (during["state"], during["recording"], during["title"].startswith("Meeting, ")) == ("Recording", True, True)
	assert (after["title"], after["report"], after["recording"]) == ("A test", "Person 2 speaks the most.", False)
	assert stp.is_generic_instance(turns, list[list[object]])
	assert [turn[:2] for turn in turns] == [["Person 1", "00:00"], ["Person 2", "00:01"]]

	meeting = store.meetings()[0]
	minutes, seconds = map(int, said.split(":"))
	assert 60 * minutes + seconds <= meeting.length < 60 * minutes + seconds + 3, "no hole where the connection was lost"
	assert [line.text for line in meeting.lines] == [f"Sentence {number}." for number in range(1, len(meeting.lines) + 1)]


def test_a_recording_whose_page_was_closed_goes_on_or_ends_from_it(chrome: Devtools, store: Store, app: FastAPI) -> None:
	with on_hub(chrome, app, store, touch=False, path="meetings") as page:
		eventually(lambda: page.run("document.querySelectorAll('#meetings-cards .table-card').length"), "the list")
		page.run("window.__refuse = true")
		click(page, "Record with this device")
		eventually(lambda: "microphone is refused" in str(page.run("document.getElementById('meetings-refused').textContent")), "why")
		assert len(store.meetings()) == 1

		page.run("window.__refuse = false")
		click(page, "Record with this device")
		eventually(lambda: shown(page)["turns"], "the first sentence")
		reload_cut(page)
		length = store.meetings()[0].length
		click(page, "Go on recording")
		eventually(lambda: shown(page)["state"] == "Recording" and store.meetings()[0].length > length + 1, "more of the meeting")
		reload_cut(page)
		click(page, "End")
		eventually(lambda: shown(page)["report"], "the report")
		assert not shown(page)["recording"]


@pytest.mark.parametrize("screen", ["phone", "pc"])
def test_a_meeting_shows_its_report_and_its_voices_which_are_named_and_heard(
	chrome: Devtools, store: Store, app: FastAPI, screen: str,
) -> None:
	with on_hub(chrome, app, store, touch=screen == "phone", path="meetings/m1") as page:
		eventually(lambda: shown(page)["report"], "the report")
		assert "Person 2 writes the texts" in str(shown(page)["report"])
		click(page, "Person 2")
		page.type("Ana")
		click(page, "OK")
		eventually(lambda: "Ana writes the texts" in str(shown(page)["report"]), "the name of the voice")
		click(page, "Transcription")
		assert shown(page)["turns"] == [
			["Person 1", "00:00", "We open on Monday. The site must be ready."], ["Ana", "00:10", "I take care of the texts."],
			["Person 1", "01:10", "Then all is said."],
		]
		page.press("document.querySelector('#meeting-turns .meeting-who')")
		page.type("Bob")
		click(page, "OK")
		eventually(lambda: str(shown(page)["turns"]).count("Bob") == 2, "the name of the other")
		assert not page.run("document.getElementById('meeting-to-name').checkVisibility()")

		click(page, "01:10")
		player = "document.getElementById('meeting-sound')"
		eventually(lambda: page.run(f"{player}.currentTime > 70 && {player}.currentTime < 75 && !{player}.paused"), "the passage")
		heard = "[...document.querySelectorAll('.meeting-turn')].map((turn) => turn.classList.contains('playing'))"
		eventually(lambda: page.run(heard) == [False, False, True], "the passage to be marked")

		page.press("document.getElementById('meeting-delete')")
		click(page, "Yes")
		eventually(lambda: page.run("location.pathname") == "/meetings", "the list")
		assert page.run("document.getElementById('meetings-none').checkVisibility()")
	assert store.meetings() == []


def test_the_page_offers_to_transcribe_on_the_pc_only_while_it_is_there(chrome: Devtools, store: Store, tmp_path: Path) -> None:
	app = create_app(store, ["127.0.0.0/8"], ears, machines=tmp_path / "machines.toml")
	store.save_meeting(Meeting(id="2026-12-29-10-00", started=1_790_000_000, source="pc", lines=[Line(3, 3, "Moi", "Bonjour.")]))
	with on_hub(chrome, app, store, touch=False, path="meetings") as page:
		eventually(lambda: page.run("document.querySelectorAll('#meetings-cards .table-card').length"), "the list")
		button = "(({ textContent, disabled }) => [textContent, disabled])(document.getElementById('meeting-pc'))"
		assert page.run(button) == ["Stop on the PC", True]
		page.run("""window.__socket.onmessage({ data: JSON.stringify({ kind: "runners", runners: ["pc"] }) })""")
		assert page.run(button) == ["Stop on the PC", False]

