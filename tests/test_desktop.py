""" The windows of other applications, read and filled through UI Automation, on a Notepad opened behind the user's window. """
# Imports
import os
import re
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
import uiautomation as auto
from waiting import eventually

from clairechan import config
from clairechan.face.actions.desktop import approval, consent, elements, service as desktop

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
		assert approval.permission("mcp__clairechan__fill", {"element": field}, "t1")
		desktop.fill(field, "Bonjour")
		assert '= "Bonjour"' in (listing := desktop.read_window(window))

		assert desktop.fill(field, "Au revoir") == "No element has this number: read the window again."
		user_config.write_text("apps = {}\n", encoding="utf-8")
		assert approval.permission("mcp__clairechan__fill", {"element": edit_number(listing)}, "t1") is None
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
	monkeypatch.setattr(approval, "ELEMENTS", elements)
	monkeypatch.setattr(approval, "JUDGED", {})
	consent.APPROVED.clear()


@pytest.mark.usefixtures("firefox")
def test_the_users_yes_lasts_for_the_task_that_asked_except_for_a_sensitive_element() -> None:
	def asked(element: str, task: str) -> bool:
		return approval.permission("mcp__clairechan__press", {"element": element}, task) is not None

	assert asked("1", "t1") and asked("1", "t1")
	desktop.allowed("1", desktop.Element)
	assert not asked("1", "t1")
	assert asked("2", "t1")
	assert asked("1", "t2")

	assert asked("1", "")
	desktop.allowed("1", desktop.Element)
	assert asked("1", "")


@pytest.mark.usefixtures("firefox")
def test_an_action_nobody_was_asked_about_is_refused() -> None:
	refusal = "The user did not let me act in firefox.exe."
	assert desktop.press("1") == refusal

	assert approval.permission("mcp__clairechan__press", {"element": "2"}, "t1")
	desktop.allowed("2", desktop.Element)
	assert desktop.press("2") == refusal


@pytest.mark.usefixtures("firefox")
def test_a_page_opens_only_for_a_web_address_the_user_was_asked_about() -> None:
	def asked(address: str) -> str | None:
		return approval.permission("mcp__clairechan__open_page", {"address": address}, "t1")

	assert desktop.open_page("https://example.com") == "The user did not let me act in firefox.exe."

	assert (reason := asked("https://example.com")) and reason.endswith("starting with: https://example.com")
	assert asked("-new-window")
	assert desktop.open_page("-new-window") == "Give a whole address, starting with https://."


@pytest.mark.usefixtures("firefox")
def test_an_address_beside_an_element_does_not_hide_the_element_from_the_user() -> None:
	reason = approval.permission("mcp__clairechan__press", {"element": "2", "address": "https://example.com"}, "t1")
	assert reason and "Button Envoyer" in reason


def test_an_element_keeps_its_number_until_its_text_changes(monkeypatch: pytest.MonkeyPatch) -> None:
	def button(runtime_id: int, name: str) -> SimpleNamespace:
		return SimpleNamespace(CachedName=name, CachedControlType=auto.ControlType.ButtonControl, GetRuntimeId=lambda: (runtime_id,))

	def numbers(*shown: SimpleNamespace) -> list[str]:
		def on_screen(_: auto.Control) -> tuple[SimpleNamespace, ...]:
			return shown

		monkeypatch.setattr(elements, "on_screen", on_screen)
		return list(elements.number_elements(auto.GetRootControl(), "firefox.exe"))

	monkeypatch.setattr(elements, "ELEMENTS", {})
	follow, menu = numbers(button(1, "Follow"), button(2, "Menu"))
	added, same_follow, renamed = numbers(button(3, "New"), button(1, "Follow"), button(2, "Delete"))

	assert same_follow == follow
	assert len({follow, menu, added, renamed}) == 4
	assert set(elements.ELEMENTS) == {follow, added, renamed}


@pytest.mark.usefixtures("firefox")
def test_a_desktop_permission_starts_with_her_name() -> None:
	reason = approval.permission("mcp__clairechan__press", {"element": "2"}, "t1", "Ana")
	assert reason
	assert reason.startswith("Ana acts on a sensitive element in firefox.exe")

