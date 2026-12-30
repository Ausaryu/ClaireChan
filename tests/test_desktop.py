""" The windows of other applications, read and filled through UI Automation, on a Notepad opened behind the user's window. """
# Imports
import os
import re
import subprocess
from pathlib import Path

import pytest
import uiautomation as auto
from waiting import eventually

from clairechan import config
from clairechan.face.actions.desktop import service as desktop

# Constants
SW_SHOWNOACTIVATE: int = 4


# Functions
@pytest.mark.skipif(not os.environ.get("CLAIRECHAN_UI_TESTS"), reason="Opens a Notepad that takes the focus from the user's window")
def test_she_reads_and_fills_an_app_until_it_is_closed_to_her(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	user_config = tmp_path / "config.toml"
	user_config.write_text('apps = { "Notepad.exe" = "act" }\n', encoding="utf-8")
	monkeypatch.setattr(config, "USER_CONFIG", user_config)
	startup = subprocess.STARTUPINFO(dwFlags=subprocess.STARTF_USESHOWWINDOW, wShowWindow=SW_SHOWNOACTIVATE)
	notepad = subprocess.Popen(["notepad.exe"], startupinfo=startup)
	try:
		window = eventually(
			lambda: next(
				(line.split(":")[0] for line in desktop.list_windows().splitlines() if line.endswith("(notepad.exe)")), "",
			),
			"Notepad to be listed",
		)

		field = edit_number(desktop.read_window(window))
		assert desktop.permission("mcp__clairechan__fill", {"element": field}, "t1")
		desktop.fill(field, "Bonjour")
		assert '= "Bonjour"' in (listing := desktop.read_window(window))

		assert desktop.fill(field, "Au revoir") == "No element has this number: read the window again."
		user_config.write_text("apps = {}\n", encoding="utf-8")
		assert desktop.permission("mcp__clairechan__fill", {"element": edit_number(listing)}, "t1") is None
		assert desktop.fill(edit_number(listing), "Au revoir") == "The user did not let me act in notepad.exe."
	finally:
		notepad.kill()


def edit_number(listing: str) -> str:
	""" The number `read_window` gave Notepad's text field. """
	match = re.search(r"^\[(\d+)\] Edit ", listing, re.MULTILINE)
	assert match
	return match[1]


@pytest.fixture
def firefox(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	""" Leaves her Firefox, whose window lists a field and a button that sends. """
	user_config = tmp_path / "config.toml"
	user_config.write_text('apps = { "firefox.exe" = "read" }\n', encoding="utf-8")
	monkeypatch.setattr(config, "USER_CONFIG", user_config)
	elements = {
		"1": desktop.Element(auto.Control(), "firefox.exe", "Edit Search"),
		"2": desktop.Element(auto.Control(), "firefox.exe", "Button Envoyer"),
	}
	monkeypatch.setattr(desktop, "ELEMENTS", elements)
	monkeypatch.setattr(desktop, "JUDGED", {})
	desktop.APPROVED.clear()


@pytest.mark.usefixtures("firefox")
def test_the_users_yes_lasts_for_the_task_that_asked_except_for_a_sensitive_element() -> None:
	def asked(element: str, task: str) -> bool:
		return desktop.permission("mcp__clairechan__press", {"element": element}, task) is not None

	assert asked("1", "t1") and asked("1", "t1")
	desktop.allowed("1")
	assert not asked("1", "t1")
	assert asked("2", "t1")
	assert asked("1", "t2")

	assert asked("1", "")
	desktop.allowed("1")
	assert asked("1", "")


@pytest.mark.usefixtures("firefox")
def test_an_action_nobody_was_asked_about_is_refused() -> None:
	refusal = "The user did not let me act in firefox.exe."
	assert desktop.press("1") == refusal

	assert desktop.permission("mcp__clairechan__press", {"element": "2"}, "t1")
	desktop.allowed("2")
	assert desktop.press("2") == refusal


@pytest.mark.usefixtures("firefox")
def test_a_desktop_permission_starts_with_her_name() -> None:
	reason = desktop.permission("mcp__clairechan__press", {"element": "2"}, "t1", "Ana")
	assert reason
	assert reason.startswith("Ana acts on a sensitive element in firefox.exe")

