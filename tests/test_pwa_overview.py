""" What waits for the user, the sessions of the terminals, the alerts and what is left of the accounts, in a headless Chrome. """
# Imports
import json
import time

import pytest
from pwa_pages import EVENTS, Devtools
from stouputils.typing import JsonDict
from test_pwa_gestures import Gestures, driven, tell
from test_pwa_interface import C1
from waiting import eventually

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser
NOW: float = time.time()
SESSIONS: list[JsonDict] = [
	{"id": "t1", "title": "Refaire le menu", "state": "waiting", "since": NOW - 60, "cwd": "/work"},
	{"id": "t2", "title": "Les tests", "state": "busy", "since": NOW - 30, "cwd": "/work"},
	{"id": "t3", "title": "Le plan", "state": "ended", "since": NOW - 5000, "cwd": "/work", "engine": "codex"},
]
OVERVIEW: JsonDict = {
	"kind": "overview", "sessions": {"pc": SESSIONS},
	"awaiting": {"c1": {"why": "asked", "since": NOW - 600}}, "choices": {"resume": True},
}
STEPS: JsonDict = {
	"request": "r", "account": "pro", "cut": True, "session": SESSIONS[0],
	"events": [
		{"kind": "prompt", "text": "Refais le menu.", "at": NOW - 90},
		{"kind": "tool", "tool": "Bash", "use": "u1", "input": {"command": "ls"}},
		{"kind": "said", "text": "C'est **fait**.", "at": NOW - 61}, {"kind": "reply", "text": "C'est **fait**.", "at": NOW - 60},
	],
}
LIMITS: JsonDict = {
	"Claude Pro": {"used": {"five_hour": 0.5, "seven_day": 0.2}, "resets": {"five_hour": NOW + 3600, "seven_day": NOW + 200_000}},
	"Claude Max 5x": {"used": {"five_hour": 0.0, "seven_day": 0.2}, "resets": {"seven_day": NOW + 90_000}},
}


# Functions
def texts(page: Gestures, selector: str) -> list[str]:
	found = f"[...document.querySelectorAll({json.dumps(selector)})]"
	return json.loads(str(page.run(f"JSON.stringify({found}.map((each) => each.textContent))")))


def sent(page: Gestures, kind: str) -> list[JsonDict]:
	return json.loads(str(page.run(f"JSON.stringify((window.__sent || []).filter((each) => each.kind === {json.dumps(kind)}))")))


def test_what_waits_comes_first_with_the_longest_waiting_on_top_and_the_terminals_under_the_conversations(chrome: Devtools) -> None:
	with driven(chrome, EVENTS[C1], ".hers", touch=False) as page:
		tell(page, OVERVIEW)
		assert texts(page, "#awaiting .label") == ["Missions", "Refaire le menu"]
		assert texts(page, "#awaiting .why") == ["asks", "waits for you"]
		assert texts(page, "#children .terminal .label") == ["Les tests", "Refaire le menu"]
		page.run("document.querySelector('#children .section-head').click()")
		assert texts(page, "#children .terminal .label") == ["Les tests", "Refaire le menu", "Le plan"]
		assert sent(page, "seen") == [], "what it asks is not answered by being read"

		# The open conversation is read as its reply comes
		tell(page, OVERVIEW | {"awaiting": {"c1": {"why": "reply", "since": NOW}}, "sessions": {}})
		assert [each["conversation"] for each in sent(page, "seen")] == ["c1"]
		tell(page, {"kind": "overview"})
		assert page.run("document.getElementById('awaiting').hidden && !document.querySelector('#children .terminal')")


def test_the_terminals_are_sorted_by_machine_each_with_its_color(chrome: Devtools) -> None:
	with driven(chrome, EVENTS[C1], ".hers", touch=False) as page:
		tell(page, OVERVIEW | {"sessions": {"server": [SESSIONS[1] | {"id": "s1", "title": "Le serveur"}], "pc": SESSIONS}})
		listed = texts(page, "#children .terminal-machine, #children .terminal .label")
		assert listed == ["PC", "Les tests", "Refaire le menu", "server", "Le serveur"]
		color = "getComputedStyle(each, '::before').backgroundColor"
		colors = f"[...document.querySelectorAll('#children .terminal')].map((each) => {color})"
		first, second, other = json.loads(str(page.run(f"JSON.stringify({colors})")))
		assert first == second != other
def test_a_conversation_of_a_plugin_is_listed_in_its_tab_only(chrome: Devtools) -> None:
	with driven(chrome, EVENTS[C1], ".hers", touch=False) as page:
		tell(page, {"kind": "conversation", "id": "p1", "title": "Cockpit", "plugin": "cockpit", "updated": NOW})
		assert "Cockpit" not in texts(page, "#list .label")
		page.run("import('/static/js/plugins.js').then((module) => { module.showPlugin('cockpit'); })")
		eventually(lambda: texts(page, "#plugin-talks .label") == ["Cockpit"], "its conversations above the tab")


def test_a_session_of_a_terminal_is_read_in_a_dialog_that_goes_on_with_it(chrome: Devtools) -> None:
	with driven(chrome, EVENTS[C1], ".hers", touch=False) as page:
		page.run(f"""(() => {{
			window.__asked = [];
			const real = window.fetch;
			window.fetch = (path, init) => {{
				if (!String(path).startsWith("/api/sessions/")) return real(path, init);
				window.__asked.push([init?.method || "GET", path]);
				const body = init?.method === "POST" ? {{ conversation: "c1" }} : {json.dumps(STEPS)};
				return Promise.resolve(new Response(JSON.stringify(body)));
			}};
		}})()""")
		tell(page, OVERVIEW)
		page.run("document.querySelector('#children .terminal:last-of-type').click()")
		eventually(lambda: texts(page, ".session-dialog .hers"), "the steps of the session")
		assert [text.split("\n")[0] for text in texts(page, ".session-dialog h1")] == ["Refaire le menu"]
		assert page.run("document.querySelectorAll('.session-dialog .steps').length") == 1
		assert page.run("document.querySelectorAll('.session-dialog .interim').length") == 0, "the last text comes again as the reply"
		assert "still open" in texts(page, ".session-dialog .card-note")[-1]
		page.run("document.querySelector('.session-dialog .primary').click()")
		eventually(lambda: page.run("!document.querySelector('.session-dialog')"), "the dialog to close on the conversation")
		assert json.loads(str(page.run("JSON.stringify(window.__asked)")))[-1] == ["POST", "/api/sessions/pc/t1"]


def test_the_choices_go_to_the_hub_and_an_alert_is_worded_with_the_plans(chrome: Devtools) -> None:
	with driven(chrome, EVENTS[C1], ".hers", touch=False) as page:
		tell(page, OVERVIEW)
		page.run("document.getElementById('open-settings').click()")
		assert page.run("document.querySelectorAll('#choices input:checked').length") == 3
		page.run("document.querySelectorAll('#choices input')[1].click()")
		assert [each["choices"] for each in sent(page, "choose")] == [{"tell_account": False, "tell_quota": True, "resume": True}]

		tell(page, {"kind": "accounts", "names": ["a", "b"], "preferred": "a", "labels": {"a": "Claude Pro", "b": "Claude Max 5x"}})
		tell(page, {"kind": "alert", "what": "account", "account": "b", "left": "a", "machine": "PC"})
		assert texts(page, ".toast") == ["PC goes from Claude Pro to Claude Max 5x"]


def test_the_room_left_counts_each_plan_for_its_size_and_the_resets_come_in_order(chrome: Devtools) -> None:
	with driven(chrome, EVENTS[C1], ".hers", touch=False) as page:
		names = list(LIMITS)
		page.run("""(() => {
			const real = window.fetch;
			const empty = { days_shown: 30, tokens: null, total: { turns: 0 }, agents: { total: { agents: 0 } } };
			const usage = (path) => String(path).startsWith("/api/usage");
			window.fetch = (path, init) => (usage(path) ? Promise.resolve(new Response(JSON.stringify(empty))) : real(path, init));
		})()""")
		labels = {name: name for name in names}
		tell(page, {"kind": "accounts", "names": names, "preferred": names[0], "labels": labels, "by_runner": {"pc": names}})
		for name, limits in LIMITS.items():
			tell(page, {"kind": "event", "conversation": "", "event": {"kind": "limits", "account": name, "allowed": True} | limits})
		page.run("document.getElementById('open-consumption').click()")
		eventually(lambda: texts(page, ".quota-card .figure strong"), "what is left")
		shown = texts(page, ".quota-card .figure strong")
		# (0.5 + 5 x 1) / 6, and 0.8 of both weeks
		assert shown[:2] == ["92 %", "80 %"]
		assert [text.rsplit("(", 1)[1] for text in shown[2:]] == ["50 % used)", "20 % used)", "20 % used)"]
		calendar = [text.split(" ·")[0] for text in texts(page, ".quota-card .figure span")[2:]]
		assert calendar == ["Claude Pro", "Claude Max 5x", "Claude Pro"]

		# Another reading changes them where they are
		tell(page, {"kind": "event", "conversation": "", "event": {
			"kind": "limits", "account": names[1], "allowed": True, "used": {"seven_day": 1.0}, "resets": {"seven_day": NOW + 90_000},
		}})
		assert texts(page, ".quota-card .figure strong")[:2] == ["8 %", "13 %"], "a week used up leaves nothing of the 5 hours"

