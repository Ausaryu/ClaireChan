""" What the model writes during a turn as the thread shows it, its texts and its reasoning, in a headless Chrome. """
# Imports
import json

import pytest
from pwa_pages import Devtools
from stouputils.typing import JsonDict
from test_pwa_gestures import driven, tell
from test_pwa_interface import box, command
from waiting import eventually

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser


# Functions
def test_a_note_right_before_the_reply_shows_and_the_reply_told_in_pieces_shows_once(chrome: Devtools) -> None:
	note: JsonDict = {"id": 14, "kind": "said", "text": "One file left to check.", "at": 14}
	pieces: JsonDict = {"id": 17, "kind": "said", "text": "All pass.\nThe tests ran.", "at": 17}
	replies = [{"id": number, "kind": "reply", "text": "The tests ran.\nAll pass.", "at": number} for number in (15, 18)]
	with driven(chrome, [command(13), note, replies[0], command(16), pieces, replies[1]], ".hers", touch=True) as phone:
		texts = "[...document.querySelectorAll('.interim')].map((node) => node.querySelector('p').textContent)"
		assert phone.run(texts) == ["One file left to check."]


def test_a_reply_shows_once_when_the_reasoning_before_it_is_told_between_its_text_and_itself(chrome: Devtools) -> None:
	def turn(first: int) -> list[JsonDict]:
		return [
			{"id": first, "kind": "said", "text": "All pass.", "at": first},
			{"id": first + 1, "kind": "thought", "text": "They pass.", "at": first + 1},
			{"id": first + 2, "kind": "reply", "text": "All pass.", "at": first + 2},
		]

	shown = "[...document.querySelectorAll('.interim, .hers')].map((node) => node.className)"
	with driven(chrome, [command(13), *turn(14)], ".hers", touch=True) as phone:
		assert phone.run(shown) == ["msg hers"]

		tell(phone, {"kind": "event", "conversation": "c1", "event": {"id": 17, "kind": "prompt", "text": "Again.", "at": 17}})
		for event, last in zip(turn(18), ("msg interim", "msg interim", "msg hers"), strict=True):
			tell(phone, {"kind": "event", "conversation": "c1", "event": event})
			eventually(lambda last=last: phone.run(shown) == ["msg hers", last], f"the {event['kind']}")


def test_the_reasoning_of_a_turn_is_folded_with_its_tool_calls_and_a_tap_shows_it(chrome: Devtools) -> None:
	thought: JsonDict = {"id": 13, "kind": "thought", "text": "The user wants **both** suites of `tests` run.", "at": 13}
	reply: JsonDict = {"id": 15, "kind": "reply", "text": "All pass.", "at": 15}
	with driven(chrome, [thought, command(14), reply], ".hers", touch=True) as phone:
		assert phone.run("document.querySelectorAll('.steps').length") == 1
		assert phone.run("document.querySelector('.steps summary .step-text').textContent") == "Thought, ran a command"
		assert "both" not in str(phone.run("document.getElementById('thread').innerText"))

		phone.run("document.querySelector('.steps summary').click()")
		eventually(lambda: phone.run("!!document.querySelector('.steps .thought')"), "the reasoning")
		assert phone.run("document.querySelector('.steps .thought').innerText") == "The user wants both suites of tests run."

		# Read in the transcript, the last reasoning of a turn may come after its reply
		tell(phone, {"kind": "event", "conversation": "c1", "event": {"id": 16, "kind": "thought", "text": "All done.", "at": 16}})
		eventually(lambda: phone.run("document.querySelectorAll('.steps').length") == 2, "the late reasoning")
		assert phone.run("!document.querySelector('.steps.live') && !document.querySelector('.typing')")

		tell(phone, {"kind": "event", "conversation": "c1", "event": {"id": 17, "kind": "prompt", "text": "Go on.", "at": 17}})
		tell(phone, {"kind": "event", "conversation": "c1", "event": {"id": 18, "kind": "thought", "text": "What is left?", "at": 18}})
		eventually(lambda: phone.run("!!document.querySelector('.steps.live')"), "the reasoning of the turn that runs")
		assert phone.run("document.querySelector('.steps.live .step-text').textContent") == "Thinking"
		assert json.loads(str(phone.run("JSON.stringify(window.__errors)"))) == []


def test_a_pipe_escaped_in_a_table_is_text_of_its_cell(chrome: Devtools) -> None:
	table = "| Type | Meaning |\n|---|---|\n| `str \\| None` | text \\| nothing |\n| a | b \\|"
	with driven(chrome, [{"id": 13, "kind": "reply", "text": table, "at": 13}], "table", touch=True) as phone:
		cells = phone.run("[...document.querySelectorAll('.msg tr')].map((row) => [...row.children].map((cell) => cell.textContent))")
		assert cells == [["Type", "Meaning"], ["str | None", "text | nothing"], ["a", "b |"]]


def test_what_the_app_tells_a_session_is_not_shown_as_a_sister_sessions_report(chrome: Devtools) -> None:
	report: JsonDict = {"id": 13, "kind": "prompt", "text": "The session is done.", "origin": "child", "at": 13}
	again: JsonDict = {"id": 14, "kind": "prompt", "text": "Go on with that turn.", "origin": "app", "at": 14}
	made: JsonDict = {"id": 15, "kind": "prompt", "text": "Go on with your work.", "origin": "made", "at": 15}
	with driven(chrome, [report, again, made], ".written", touch=True) as phone:
		labels = phone.run("[...document.querySelectorAll('.written .from span')].map((node) => node.textContent)")
		assert labels == ["Sister session", "Cut turn taken up again", "Now a conversation, it goes on"]


@pytest.mark.parametrize("touch", [True, False])
def test_what_a_command_run_as_root_printed_is_folded_then_scrolls_in_a_small_box_from_its_end(chrome: Devtools, touch: bool) -> None:  # noqa: FBT001
	lines = "\n".join(f"Get:{number} http://archive.example.org/ubuntu resolute/main amd64 Packages" for number in range(40))
	ran: JsonDict = {"id": 13, "kind": "prompt", "text": f"It ended.\n\n```\n{lines}\n```", "origin": "terminal", "at": 13}
	with driven(chrome, [ran], ".written pre", touch=touch) as page:
		box = "document.querySelector('.written pre')"
		assert "It ended." in str(page.run("document.querySelector('.written').innerText"))
		assert not page.run(f"{box}.checkVisibility({{ contentVisibilityAuto: true }})")
		page.run("document.querySelector('.written summary').click()")
		assert page.run(f"{box}.clientHeight < 200 && {box}.scrollHeight > 500")
		inside = f"""(at) => {{
			const [outer, range] = [{box}.getBoundingClientRect(), document.createRange()];
			range.setStart({box}.firstChild, at); range.setEnd({box}.firstChild, at + 1);
			const letter = range.getBoundingClientRect();
			return letter.top >= outer.top && letter.bottom <= outer.bottom;
		}}"""
		assert page.run(f"[0, {len(lines) - 1}].map({inside})") == [False, True]
		page.run(f"{box}.scrollTop = -{box}.scrollHeight")
		assert page.run(f"[0, {len(lines) - 1}].map({inside})") == [True, False]


def test_what_a_command_printed_grows_by_its_grip_and_no_further_than_its_text(chrome: Devtools) -> None:
	def ran(number: int, lines: int) -> JsonDict:
		text = "It ended.\n\n```\n" + "\n".join(f"line {line}" for line in range(lines)) + "\n```"
		return {"id": number, "kind": "prompt", "text": text, "origin": "terminal", "at": number}

	with driven(chrome, [ran(13, 2), ran(14, 15)], ".written pre", touch=False) as page:
		page.run("document.querySelectorAll('.written summary').forEach((summary) => summary.click())")
		grips = "[...document.querySelectorAll('.printed-grip')].map((grip) => grip.checkVisibility())"
		eventually(lambda: page.run(grips) == [False, True], "a grip where there is more to read")

		pre, grip = "[...document.querySelectorAll('.written pre')].at(-1)", "[...document.querySelectorAll('.printed-grip')].at(-1)"
		page.run(f"{pre}.scrollIntoView()")
		height = f"{pre}.offsetHeight"
		first = int(str(page.run(height)))

		def drag(by: int) -> None:
			at = box(page, grip)
			x, y = (at["left"] + at["right"]) / 2, at["bottom"] - 10
			for kind, to in (("mousePressed", y), ("mouseMoved", y + by), ("mouseReleased", y + by)):
				page.call("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": to, "button": "left", "buttons": 1, "clickCount": 1})

		drag(60)
		assert first + 40 < int(str(page.run(height))) < first + 80
		tell(page, {"kind": "event", "conversation": "c1", "event": {"id": 15, "kind": "reply", "text": "Done.", "at": 15}})
		eventually(lambda: page.run("!!document.querySelector('.hers')"), "the reply")
		assert int(str(page.run(height))) > first + 40, "a render keeps what the user gave it"
		page.run(f"{pre}.scrollIntoView()")
		drag(900)
		assert page.run(f"{pre}.scrollHeight - {pre}.clientHeight") == 0
		assert int(str(page.run(height))) < 450


def test_a_message_of_another_session_looks_like_the_app_s_own_and_folds_and_a_background_task_does_not_stand_out(
	chrome: Devtools,
) -> None:
	texts = (
		'<cross-session-message from="uds:1" from-name="Perks">\nI commit in **ten** minutes.\n</cross-session-message>',
		"<task-notification>\n<summary>Tests passed</summary>\n</task-notification>",
	)
	history: list[JsonDict] = [{"id": at, "kind": "prompt", "text": text, "at": at} for at, text in enumerate(texts, start=14)]
	again: JsonDict = {"id": 13, "kind": "prompt", "text": "Go on with that turn.", "origin": "app", "at": 13}
	with driven(chrome, [again, *history], ".written", touch=True) as phone:
		look = """[...document.querySelectorAll('#thread .msg')].map((node) => {
			const [card, title] = [getComputedStyle(node), getComputedStyle(node.firstChild)];
			return [card.backgroundColor, card.color, card.borderLeft, card.borderRadius, title.color, title.fontSize].join();
		})"""
		app, session, task = phone.run(look)  # type: ignore[misc]
		assert session == app != task
		assert phone.run("document.querySelector('.from-session summary').textContent") == "From the session Perks"

		shown = "document.querySelector('.from-session p').checkVisibility({ contentVisibilityAuto: true })"
		assert phone.run(shown)
		phone.run("document.querySelector('.from-session summary').click()")
		eventually(lambda: not phone.run(shown), "the card to fold")

