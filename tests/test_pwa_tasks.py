""" The background commands of a conversation in the page: their list, and the output of the one that is unfolded. """
# Imports
import json
import time

import pytest
from pwa_pages import Devtools, loaded, serve
from stouputils.typing import JsonDict
from test_pwa_gestures import opened, tell
from test_pwa_page import MOCK
from waiting import eventually

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser
ROWS: str = "[...document.querySelectorAll('.tasks details')].map((row) => row.querySelector('summary').innerText).join('|')"
OUTPUT: str = "[...document.querySelectorAll('.task-output pre')].map((block) => block.textContent).join('|')"
SECTION: str = "[...document.getElementById('commands').children].map((row) => row.innerText.replaceAll('\\n', ' '))"
""" The head of the drawer's section, then its rows. """
ASKED: str = "performance.getEntriesByType('resource').filter((entry) => entry.name.endsWith('/tasks')).length"
""" How many times the page asked a machine for its commands. """


# Functions
def task(name: str, command: str, **fields: object) -> JsonDict:
	running = {"description": "", "started": time.time() - 125, "ended": 0, "status": "running", "code": None}
	return {"id": name, "command": command} | running | fields


def test_the_background_commands_show_with_their_time_status_and_output_as_a_terminal_prints_it(chrome: Devtools) -> None:
	now = time.time()
	told = {
		"kind": "tasks", "request": "r1",
		"tasks": [task("b1", "make test", ended=now - 119.5, status="failed", code=2), task("b2", "npm run dev > dev.log")],
		"files": [
			{"path": "C:/tmp/b2.output", "text": "\x1b[32mready\x1b[0m\r\n10%\r50%\r100%\n", "skipped": 0},
			{"path": "D:/site/dev.log", "text": "GET /", "skipped": 1_800_000},
		],
	}
	server = serve({"/api/conversations/c1/tasks": told, "/api/conversations/c1/events": []}, MOCK)
	with opened(chrome, server, touch=True) as page:
		loaded(page, f"http://127.0.0.1:{server.server_port}/?perf#conversation=c1")
		eventually(lambda: page.run("import('/static/js/state.js').then(({ state }) => state.conversations.size)"), "the hello")
		page.run("document.getElementById('tasks').click()")
		eventually(lambda: page.run("document.querySelectorAll('.tasks details').length === 2"), "both commands")
		newest, oldest = str(page.run(ROWS)).split("|")
		assert newest.startswith("npm run dev > dev.log\nRunning \u00b7 2m ")
		assert oldest.startswith("make test\nFailed (2) \u00b7 5s \u00b7 ")

		page.run("document.querySelector('.tasks summary').click()")
		eventually(lambda: page.run(OUTPUT), "the output of the one unfolded")
		assert page.run(OUTPUT) == "ready\n100%\n|GET /"
		assert page.run("document.querySelectorAll('.task-output p')[1].textContent") == (
			"Only the end is shown: the first 1800 kB are left out."
		)
		width = "document.querySelector('.tasks-dialog').scrollWidth <= document.querySelector('.tasks-dialog').clientWidth"
		assert page.run(width)
		page.run("document.querySelector('.tasks-dialog > button').click()")
		eventually(lambda: page.run("!document.querySelector('.tasks-dialog')"), "the dialog to close")


def test_the_drawer_lists_the_commands_of_every_conversation_and_opens_the_panel_on_the_one_pressed(chrome: Devtools) -> None:
	now = time.time()
	built = {
		"kind": "tasks", "request": "r1", "files": [{"path": "C:/tmp/b1.output", "text": "compiled", "skipped": 0}],
		"tasks": [task("b0", "make lint", ended=now - 60, status="failed", code=2), task("b1", "make all", description="Build all")],
	}
	served = {"kind": "tasks", "request": "r2", "files": [], "tasks": [task("b2", "npm run dev", started=now - 5)]}
	server = serve({
		"/api/conversations/c1/tasks": built, "/api/conversations/c2/tasks": served, "/api/conversations/c1/events": [],
	}, MOCK + "hello.live = { c1: { tokens: 1, tasks: 1 }, c2: { tokens: 1, tasks: 1 }, 'child-1': { tokens: 1, tasks: 0 } };")
	with opened(chrome, server, touch=True) as page:
		loaded(page, f"http://127.0.0.1:{server.server_port}/?perf#conversation=c1")
		eventually(lambda: page.run(f"{SECTION}.length === 1"), "the head of the section")
		assert page.run(ASKED) == 0, "a phone asks nothing while its drawer is closed"

		page.run("document.getElementById('menu').click()")
		eventually(lambda: page.run(f"{SECTION}.length === 3"), "the running commands")
		head, newest, oldest = json.loads(str(page.run(f"JSON.stringify({SECTION})")))
		assert "2 running" in head
		assert newest.startswith("npm run dev ") and newest.endswith(" Reports")
		assert oldest.startswith("Build all ") and oldest.endswith(" Missions")
		assert page.run(ASKED) == 2, "a conversation that runs no command is not asked"

		page.run("document.querySelector('#commands .section-head').click()")
		eventually(lambda: page.run(f"{SECTION}[3]?.startsWith('make lint ')"), "the ended command, unfolded")

		page.run("document.querySelectorAll('#commands .item')[1].click()")
		eventually(lambda: page.run(OUTPUT), "the output of the command pressed")
		assert page.run("document.querySelector('.tasks details[open] code').textContent") == "make all"
		assert page.run(OUTPUT) == "compiled"
		assert page.run("window.__errors.length") == 0


def test_the_drawer_asks_for_the_commands_again_only_once_their_number_changes(chrome: Devtools) -> None:
	told = {"kind": "tasks", "request": "r1", "files": [], "tasks": [task("b1", "make all")]}
	server = serve({"/api/conversations/c1/tasks": told, "/api/conversations/c1/events": []},
		MOCK + "hello.live = { c1: { tokens: 1, tasks: 1 } };")
	with opened(chrome, server) as page:
		loaded(page, f"http://127.0.0.1:{server.server_port}/?perf#conversation=c1")
		eventually(lambda: page.run(f"{SECTION}.length === 1"), "the head of the section")
		page.run("document.getElementById('menu').click()")
		eventually(lambda: page.run(f"{SECTION}.length === 2"), "the running command")

		tell(page, {"kind": "event", "conversation": "c1", "event": {"kind": "live", "tokens": 9, "tasks": 1}})
		page.frames()
		assert page.run(ASKED) == 1

		told["tasks"] = [task("b1", "make all", ended=time.time(), status="completed", code=0)]
		tell(page, {"kind": "event", "conversation": "c1", "event": {"kind": "live", "tokens": 9, "tasks": 0}})
		eventually(lambda: page.run(f"{SECTION}.join() === 'BACKGROUND COMMANDS'"), "the command that ended to fold")
		assert page.run(ASKED) == 2


def test_the_dialog_says_why_it_lists_nothing_when_the_hub_cannot_tell(chrome: Devtools) -> None:
	server = serve({"/api/conversations/c1/events": []}, MOCK)
	with opened(chrome, server) as page:
		loaded(page, f"http://127.0.0.1:{server.server_port}/?perf#conversation=c1")
		eventually(lambda: page.run("import('/static/js/state.js').then(({ state }) => state.conversations.size)"), "the hello")
		page.run("document.getElementById('tasks').click()")
		eventually(lambda: page.run("document.querySelector('.tasks-dialog p').textContent === '404'"), "the failure told")

