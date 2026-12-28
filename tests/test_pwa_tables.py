""" The round tables of the hub's page in a headless Chrome: preparing one, the voices around the table, what they lay and answer,
the user's word and decisions, on a PC and on a phone. """
# Imports
import json
from collections.abc import Generator
from contextlib import contextmanager

import msgspec
import pytest
import stouputils as stp
from pwa_pages import QUESTIONS_MOCK, Devtools, loaded, serve
from stouputils.typing import JsonDict
from test_pwa_gestures import Gestures, opened
from waiting import eventually

from clairechan.hub.round_table import Shown
from clairechan.hub.store.round_tables import (
	Answer,
	Conclusion,
	Disagreement,
	Point,
	Position,
	Remark,
	RoundTable,
	Seat,
	TableEntry,
)

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser
AT: float = 1_790_000_000
""" When the table is convened, each thing said a minute after the one before. """
FETCHES: str = """
window.__asked = [];
const fetched = window.fetch;
window.fetch = (url, options) => {
	if (!options?.method) return fetched(url, options);
	window.__asked.push([options.method, String(url), options.body ? JSON.parse(options.body) : null]);
	return Promise.resolve(new Response(JSON.stringify(url === "/api/tables" ? { conversation: "c1" } : {})));
};
"""
""" Keeps what the page asks of the hub in `__asked`, a table being prepared in the conversation `c1`. """
SCENE: str = """({
	seats: [...document.querySelectorAll("#table-seats .seat")].map((seat) => seat.querySelector(".seat-name").textContent),
	status: [...document.querySelectorAll("#table-seats .seat")].map((seat) => seat.dataset.status),
	papers: [...document.querySelectorAll("#table-laid .table-paper")].map((paper) => paper.textContent),
	objected: [...document.querySelectorAll("#table-laid .objected")].map((paper) => paper.textContent),
	lines: [...document.querySelectorAll("#table-lines path")].map((line) => line.dataset.verdict).sort(),
	center: document.querySelector("#table-center").innerText.split("\\n").filter(Boolean),
	stage: document.getElementById("table-stage").textContent,
	actions: [...document.querySelectorAll("#table-actions button")].map((each) => each.textContent),
})"""
OVERFLOWS: str = """[...document.querySelectorAll("#tables, #table-area, #table-scene, .table-side, #table-body, #tables .bar")]
	.filter((each) => each.scrollWidth > each.clientWidth + 1).map((each) => each.id || each.className)"""
""" The parts of the page wider than the room they have. """
COVERED: str = """[...document.querySelectorAll("#table-seats .seat, #table-center, #table-laid .table-paper")].filter((each) => {
	const disc = (each.querySelector(".seat-disc") || each).getBoundingClientRect();
	return !each.contains(document.elementFromPoint(disc.x + disc.width / 2, disc.y + disc.height / 2));
}).map((each) => each.textContent)"""
""" Those who sit and the points they laid that something else covers, which a finger could not press. """


# Functions
def voices(*, rounds: int = 0) -> list[Seat]:
	""" Three voices, with what they laid once the first of the `rounds` is over and what they answered after the second. """
	seats = [
		Seat("s1", "A", "Database maintainer", "Restored three shops.", "One place to back up.", "opus", "high", "va"),
		Seat("s2", "B", "Mobile developer", "Ships an app to slow phones.", "Pictures that load fast.", "sonnet", "medium", "vb"),
		Seat("s3", "C", "Hosting bill payer", "Read ten years of bills.", "A cost known in advance.", "haiku", "low", "vc"),
	]
	for seat in seats:
		seat.done = rounds
	if rounds:
		seats[0].points = [
			Point("A1", "The database stays the only thing to back up", "A picture lost is an order that cannot be proven.", AT + 60),
			Point("A2", "Rows of 4 MB slow every backup", "The nightly copy went from **2** to **40** minutes.", AT + 120),
		]
		seats[1].points = [Point("B1", "A phone waits 3 s for a picture the server resizes", "Measured on 3G.", AT + 180)]
		seats[2].points = [Point("C1", "Object storage costs 5 a month for 200 GB", "The price list of the host.", AT + 240)]
	if rounds > 1:
		first = seats[0].points[0]
		seats[0].points[0] = msgspec.structs.replace(first, fate="withdraws", revised="The storage keeps its own versions.")
		seats[1].answers = [Answer("A1", "objects", "The storage is copied each night too.", AT + 300)]
		seats[2].answers = [
			Answer("A2", "completes", "And the disk of the database is the dearest one.", AT + 360),
			Answer("U1", "concedes", "True, the old pictures must move too.", AT + 420),
		]
	return seats


def a_table(*, rounds: int = 0, **changes: object) -> RoundTable:
	made = RoundTable(
		id="t1", title="Where the pictures go", question="Where should the shop keep the pictures of its orders?",
		facts="- 200 GB of pictures, 4 MB each\n- One server", folder="", runner="pc", seats=voices(rounds=rounds), convener="c1",
		round=rounds, conversations=["va", "vb", "vc"], revision=1, created=AT, updated=AT,
	)
	for name, value in changes.items():
		setattr(made, name, value)
	return made


CONCLUDED: RoundTable = a_table(
	rounds=2, remarks=[Remark("U1", "Do not forget the old pictures.", AT + 270)],
	conclusion=Conclusion(
		agreed=["The database must not hold the pictures"], recommendation="Put them in object storage.", at=AT + 500,
		disagreements=[Disagreement("Who resizes the pictures?", [Position("The server", ["A", "C"]), Position("The phone", ["B"])])],
	),
)


def greeting(*tables: RoundTable) -> JsonDict:
	""" What the hub greets the page with, besides what `QUESTIONS_MOCK` does. """
	listed: list[JsonDict] = [
		{"id": each, "title": title, "runner": "pc", "account": "", "updated": 2, "cwd": "", "session": "", "child": ""}
		for each, title in (("c1", "Shop"), ("va", "Database maintainer"), ("vb", "Mobile developer"), ("vc", "Hosting bill payer"))
	]
	return {"conversations": listed, "tables": msgspec.to_builtins([TableEntry.of(table) for table in tables])}


@contextmanager
def tables_page(
	chrome: Devtools, *tables: RoundTable, touch: bool = False, still: bool = True, path: str = "tables/t1",
) -> Generator[Gestures]:
	""" The page of a hub that has `tables`, open at `path`. With `still`, what is said shows without flying. """
	api: dict[str, object] = {f"/api/tables/{table.id}": shown(table) for table in tables}
	mock = f"{QUESTIONS_MOCK}{FETCHES}\nObject.assign(hello, {json.dumps(greeting(*tables))});"
	server = serve({**api, "/api/conversations/": []}, mock)
	with opened(chrome, server, touch=touch) as page:
		if not touch:
			page.call("Emulation.setDeviceMetricsOverride", {"width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False})
		motion = "reduce" if still else "no-preference"
		page.call("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-reduced-motion", "value": motion}]})
		loaded(page, f"http://127.0.0.1:{server.server_port}/{path}")
		eventually(lambda: page.run("Boolean(window.__greeted)"), "the hub to greet the page")
		if tables and path.endswith("t1"):
			eventually(lambda: page.run("document.querySelectorAll('#table-seats .seat').length > 2"), "the voices to sit")
		page.frames()
		yield page


def shown(table: RoundTable, *asking: str) -> object:
	return msgspec.to_builtins(Shown(table=table, asking=list(asking), models=["opus", "sonnet", "haiku"]))


def scene(page: Gestures) -> JsonDict:
	state = page.run(SCENE)
	assert stp.is_generic_instance(state, dict[str, object])
	return state


def tell(page: Gestures, message: JsonDict) -> None:
	""" What the hub tells the page over its socket. """
	page.run(f"window.__socket.onmessage({{ data: JSON.stringify({json.dumps(message)}) }})")
	page.frames()


def change(page: Gestures, table: RoundTable) -> None:
	""" The hub has the table as `table` from now on, and tells the page so. """
	answer = json.dumps(shown(table))
	page.run(f"""(() => {{
		const before = window.fetch;
		window.fetch = (url, options) => (String(url).startsWith("/api/tables/t1") && !options?.method
			? Promise.resolve(new Response({json.dumps(answer)})) : before(url, options));
	}})()""")
	tell(page, {"kind": "tables", "tables": msgspec.to_builtins([TableEntry.of(table)])})


def click(page: Gestures, inside: str, text: str) -> None:
	""" Presses the button of `inside` that reads `text`. """
	page.press(f"""(() => {{
		const buttons = [...document.querySelectorAll({json.dumps(inside + " button")})];
		const found = buttons.find((each) => each.textContent === {json.dumps(text)});
		found.scrollIntoView({{ block: "nearest" }});
		return found;
	}})()""")


def asked(page: Gestures) -> list[object]:
	""" The last thing the page asked of the hub: its method, its address and its body. """
	last = eventually(lambda: page.run("window.__asked.at(-1)"), "the page to ask the hub")
	assert stp.is_generic_instance(last, list[object])
	return last


def test_the_drawer_prepares_a_table_beside_a_new_conversation(chrome: Devtools) -> None:
	with tables_page(chrome, path="") as page:
		tops = page.run("""["new", "new-table"].map((id) => {
			const button = document.getElementById(id);
			const text = button.querySelector("span");
			return [button.getBoundingClientRect().top, text.scrollWidth <= text.clientWidth + 1];
		})""")
		assert stp.is_generic_instance(tops, list[list[object]])
		assert tops[0] == tops[1], "both on one line, their text whole"
		assert tops[0][1]

		page.press("document.getElementById('new-table')")
		assert page.run("[location.pathname, document.activeElement.id]") == ["/tables", "table-subject"]
		page.type("Where do the pictures go?")
		page.enter()
		assert asked(page) == ["POST", "/api/tables", {"subject": "Where do the pictures go?", "runner": "pc"}]
		eventually(lambda: page.run("!document.getElementById('table-preparing').hidden"), "the page to say it is being prepared")

		# The table opens by itself once proposed, and asks for the user's word
		change(page, a_table())
		eventually(lambda: page.run("document.querySelectorAll('.seat').length === 6"), "the table to open")
		assert page.run("location.pathname") == "/tables/t1"
		assert scene(page)["actions"] == ["Launch the debate"]


def test_the_proposed_voices_are_changed_then_the_debate_launched(chrome: Devtools) -> None:
	with tables_page(chrome, a_table()) as page:
		state = scene(page)
		assert state["seats"] == ["You", "Database maintainer", "Mobile developer", "Hosting bill payer", "Invite a voice", "Claire"]
		assert state["center"] == ["The question", "Where should the shop keep the pictures of its orders?"]

		page.press("document.querySelector('.seat[data-letter=\"+\"]')")
		page.run("document.querySelector('#table-body input').focus()")
		page.type("Lawyer")
		page.run("""for (const [index, text] of ["Knows the law on personal data.", "The right to be forgotten."].entries()) {
			document.querySelectorAll("#table-body textarea")[index].value = text;
		}""")
		click(page, "#table-body", "Seat it")
		body = asked(page)[2]
		assert stp.is_generic_instance(body, dict[str, dict[str, object]])
		assert body["do"]["kind"] == "add"
		assert stp.is_generic_instance(voice := body["do"]["voice"], dict[str, str])
		assert (voice["name"], voice["defends"]) == ("Lawyer", "The right to be forgotten.")

		click(page, "#table-actions", "Launch the debate")
		assert asked(page) == ["POST", "/api/tables/t1", {"do": {"kind": "start"}}]


def test_what_the_voices_lay_and_answer_shows_on_the_table_as_it_comes(chrome: Devtools) -> None:
	writing = a_table(rounds=1, revision=1)
	for seat in writing.seats:
		seat.done, seat.running, seat.points = 0, 1, []
	with tables_page(chrome, writing, still=False) as page:
		state = scene(page)
		assert (state["stage"], state["actions"]) == ("First round, blind", ["Stop"])
		assert (state["status"], state["papers"]) == (["", "writing", "writing", "writing", "", ""], [])

		tell(page, {"kind": "event", "conversation": "va", "event": {
			"id": 5, "kind": "tool", "at": AT, "tool": "Read", "input": {"file_path": "shop/orders.sql"},
		}})
		step = "document.querySelector('.seat[data-letter=A] .seat-doing').textContent"
		eventually(lambda: "orders.sql" in str(page.run(step)), "its step to show")

		change(page, msgspec.structs.replace(CONCLUDED, revision=2, conclusion=None))
		# The first word flies to the table before it lies on it
		eventually(lambda: page.run("Boolean(document.querySelector('#table-flights .table-note'))"), "a point to fly")
		eventually(lambda: scene(page)["papers"] == ["A1", "A2", "B1", "C1"], "every point to lie on the table", 30)
		eventually(lambda: scene(page)["lines"] == ["completes", "concedes", "objects"], "each answer to draw its line", 30)
		assert scene(page)["objected"] == [], "A1 was withdrawn, so that the objection to it no longer stands"

		# A paper opens its point, with what the others said of it
		page.press("document.querySelector('#table-laid .table-paper')")
		opened_point = "document.querySelector('#table-body [data-point=A1]')"
		assert page.run(f"{opened_point}.open")
		text = str(page.run(f"{opened_point}.innerText"))
		assert "Withdraws this point" in text
		assert "The storage is copied each night too." in text


def test_the_user_speaks_to_the_table_and_settles_what_is_left(chrome: Devtools) -> None:
	with tables_page(chrome, CONCLUDED) as page:
		state = scene(page)
		assert (state["stage"], state["center"]) == ("Yours to decide", ["Claire recommends", "Put them in object storage."])
		assert page.run("document.querySelector('#table-tabs [aria-pressed=true]').dataset.tab") == "synthesis"

		page.press("document.querySelectorAll('.table-option')[1]")
		click(page, "#table-body", "Decide")
		assert asked(page)[2] == {"do": {"kind": "decide", "decided": ["The phone"], "word": ""}}

		page.press("document.getElementById('table-text')")
		page.type("And the old ones?")
		page.enter()
		assert page.run("window.__asked.at(-1)[2]") == {"do": {"kind": "say", "text": "And the old ones?", "to": ""}}


def test_a_finished_table_is_put_in_the_bin_from_the_list_and_restored(chrome: Devtools) -> None:
	assert CONCLUDED.conclusion
	settled = msgspec.structs.replace(CONCLUDED, conclusion=msgspec.structs.replace(CONCLUDED.conclusion, settled=True))
	cards = "[...document.querySelectorAll('#tables-cards .table-card')].map((card) => card.querySelector('.table-stage').textContent)"
	with tables_page(chrome, settled, path="tables") as page:
		assert page.run(f"[{cards}, document.getElementById('tables-bin').hidden]") == [["Finished"], True]
		page.press("document.querySelector('.table-card .icon')")
		page.press("document.querySelector('dialog[open] button[type=submit]')")
		assert asked(page) == ["DELETE", "/api/tables/t1", None]

		change(page, msgspec.structs.replace(settled, revision=2, deleted=AT))
		assert page.run(f"[{cards}, document.querySelector('#tables-bin strong').textContent]") == [[], "Where the pictures go"]
		page.press("document.querySelector('#tables-bin .icon')")
		assert asked(page) == ["POST", "/api/tables/t1/restore", None]


def test_the_voices_stay_out_of_the_list_and_their_table_is_one_press_away(chrome: Devtools) -> None:
	with tables_page(chrome, CONCLUDED, path="c/c1") as page:
		assert page.run("document.querySelectorAll('#list .item').length") == 1
		page.press("document.querySelector('#where [title=\"Where the pictures go\"]')")
		assert page.run("location.pathname") == "/tables/t1"


@pytest.mark.parametrize("letters", ["AB", "ABC", "ABCDEFG"])
@pytest.mark.parametrize("touch", [False, True])
def test_the_whole_table_is_reached_on_a_pc_and_on_a_phone(chrome: Devtools, letters: str, *, touch: bool) -> None:
	full = msgspec.structs.replace(CONCLUDED, seats=[
		Seat(
			f"s{letter}", letter, f"Guest of the table {letter}", "Knows.", "Defends.", "opus", "high", f"v{letter}", done=2,
			points=[Point(f"{letter}{number}", "It costs too much", "Measured.", AT) for number in range(1, 6)],
		)
		for letter in letters
	])
	with tables_page(chrome, full, touch=touch) as page:
		assert page.run(OVERFLOWS) == []
		assert page.run(COVERED) == []
		page.press("document.querySelector('.seat[data-letter=B]')")
		assert page.run("document.querySelector('#table-body h2').textContent") == "Guest of the table B"
		assert page.run(OVERFLOWS) == []

