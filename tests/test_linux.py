""" What the PC app does of Linux: its keys, its files, the programs it starts and the terminal her sessions are typed into. """
# Imports
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from unittest.mock import Mock

import pytest

if sys.platform == "win32":
	pytest.skip("the desktop of Linux", allow_module_level=True)

from clairechan import config, launcher
from clairechan.app.hub_link import explorer
from clairechan.claude_code.pty import spawn
from clairechan.face.actions.desktop import accessibility, approval, consent
from clairechan.face.tray import startup
from clairechan.hub_protocol.to_runner import Dropped
from clairechan.linux import files, keys, mouse, muting, programs, shortcuts, typing, x11
from clairechan.voice import dictation, mixer, push_to_talk, reading


# Functions
def test_a_file_dropped_into_the_page_is_found_by_its_name_size_and_date_wherever_it_lies(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	deep = tmp_path / "Projets" / "site" / "photo.png"
	deep.parent.mkdir(parents=True)
	deep.write_bytes(b"12345")
	(tmp_path / "photo.png").write_bytes(b"another one")
	monkeypatch.setattr(files, "recent", list)
	monkeypatch.setattr(files, "shown", list)
	monkeypatch.setattr(files, "roots", lambda: [tmp_path])
	dropped = Dropped(name="photo.png", size=5, modified=int(deep.stat().st_mtime * 1000))
	absent = Dropped(name="photo.png", size=6, modified=0)
	assert explorer.locate_shown([dropped, absent]) == [str(deep), ""]


def test_a_shortcut_is_told_to_the_desktop_and_shown_with_the_same_keys() -> None:
	ctrl, alt, space = 0x11, 0x12, 0x20
	assert keys.trigger((ctrl, alt, space)) == "CTRL+ALT+space"
	assert not keys.trigger((ctrl, alt))


def test_a_side_button_of_the_mouse_is_a_shortcut_and_ctrl_asks_for_dictation(monkeypatch: pytest.MonkeyPatch) -> None:
	down: set[int] = set()

	def held(_mice: mouse.Mice) -> frozenset[int]:
		return frozenset(down)

	monkeypatch.setattr(mouse.Mice, "down", held)
	monkeypatch.setattr(shortcuts, "shortcuts", shortcuts.Shortcuts)
	assert not push_to_talk.held((0x05,), push_to_talk.PUSH_TO_TALK_SLOT)
	down |= {0x113}
	assert push_to_talk.held((0x05,), push_to_talk.PUSH_TO_TALK_SLOT)
	assert not push_to_talk.held((0x05, 0x06), push_to_talk.PUSH_TO_TALK_SLOT)
	assert not push_to_talk.held((), push_to_talk.CLOSE_KEY_SLOT)
	assert push_to_talk.shortcut_name((0x05,)) in ("Button 4", "Bouton 4")
	assert not push_to_talk.ctrl_down()
	down |= {29}
	assert push_to_talk.ctrl_down()


def test_a_call_does_not_hear_what_the_user_tells_her(monkeypatch: pytest.MonkeyPatch) -> None:
	calls: list[tuple[str, ...]] = []

	def pactl(*arguments: str) -> str:
		calls.append(arguments)
		return json.dumps([
			{"index": index, "mute": mute, "properties": {"application.process.binary": program}}
			for index, mute, program in ((1, False, "Discord"), (2, True, "Discord"), (3, False, "firefox"))
		])

	monkeypatch.setattr(muting, "pactl", pactl)
	monkeypatch.setattr(muting, "ENDED", threading.Event())
	muting.mute(())
	assert calls == []
	muting.mute(("discord",))
	muting.unmute()
	assert calls[1:] == [("set-source-output-mute", "1", "1"), ("set-source-output-mute", "1", "0")]

	# The app quits while the keys are held
	muting.mute(("discord",))
	muting.end()
	assert calls[-1] == ("set-source-output-mute", "1", "0") and not muting.MUTED
	muting.mute(("discord",))
	assert calls[-1][:2] == ("-f", "json")


def test_a_call_muted_in_part_gets_all_its_microphones_back(monkeypatch: pytest.MonkeyPatch) -> None:
	calls: list[tuple[str, ...]] = []

	def pactl(*arguments: str) -> str:
		calls.append(arguments)
		if arguments[1:] == ("2", "1"):
			raise subprocess.TimeoutExpired("pactl", 3)
		return json.dumps([{"index": index, "mute": False, "properties": {"application.name": "Discord"}} for index in (1, 2)])

	monkeypatch.setattr(muting, "pactl", pactl)
	muting.mute(("discord",))
	muting.unmute()
	assert sorted(calls[-2:]) == [("set-source-output-mute", "1", "0"), ("set-source-output-mute", "2", "0")]


def test_a_microphone_that_was_not_given_back_is_tried_again(monkeypatch: pytest.MonkeyPatch) -> None:
	answers: list[Exception | None] = [
		subprocess.TimeoutExpired("pactl", 3), subprocess.TimeoutExpired("pactl", 3), None, subprocess.CalledProcessError(1, "pactl"),
	]

	def pactl(*_arguments: str) -> str:
		if error := answers.pop(0):
			raise error
		return ""

	monkeypatch.setattr(muting, "pactl", pactl)
	muting.MUTED.append(1)
	muting.unmute()
	assert muting.MUTED == [1]
	muting.unmute()
	assert not muting.MUTED
	# Its call ended
	muting.MUTED.append(2)
	muting.unmute()
	assert not muting.MUTED and not answers


def test_the_keys_are_let_go_as_soon_as_the_desktop_is_lost(monkeypatch: pytest.MonkeyPatch) -> None:
	held = shortcuts.Shortcuts()

	def lost() -> None:
		held.active = {"talk-32"}
		raise OSError("the bus closed")

	def sleep(_seconds: float) -> None:
		assert not held.active
		raise InterruptedError

	monkeypatch.setattr(shortcuts, "session_bus", lost)
	monkeypatch.setattr(shortcuts.time, "sleep", sleep)
	with pytest.raises(InterruptedError):
		held.follow()


def test_without_a_display_nothing_is_typed(monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(x11, "display", lambda: None)
	assert not typing.write("Bonjour") and not typing.press(0x11, 0x43)
	assert x11.group() == 0


def test_a_folder_is_not_looked_for_by_its_name_alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	(tmp_path / "work" / "photos").mkdir(parents=True)
	monkeypatch.setattr(files, "roots", lambda: [tmp_path])
	assert not explorer.searched(Dropped(name="photos", folder=True, size=0, modified=0))


def test_a_dictation_is_typed_once_its_keys_are_let_go(monkeypatch: pytest.MonkeyPatch) -> None:
	down, written = [True, True, False], list[tuple[str, int]]()
	monkeypatch.setattr(dictation, "ctrl_down", lambda: down.pop(0))

	def write(text: str) -> None:
		written.append((text, len(down)))

	monkeypatch.setattr(typing, "write", write)
	dictation.type_text("Bonjour, ça va ?")
	dictation.HANDS_OFF.submit(lambda: None).result(5)
	assert written == [("Bonjour, ça va ?", 0)]


def test_she_starts_with_the_session_until_told_not_to(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(programs, "AUTOSTART", tmp_path / "autostart" / "claire.desktop")
	assert not startup.starts_with_windows()
	startup.start_with_windows(enabled=True)
	assert startup.starts_with_windows()
	assert "Exec=" in programs.AUTOSTART.read_text(encoding="utf-8")
	startup.start_with_windows(enabled=False)
	assert not startup.starts_with_windows()


def test_her_sound_has_her_name_in_the_mixer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	for name in ("PIPEWIRE_PROPS", "PIPEWIRE_ALSA", "PULSE_PROP"):
		monkeypatch.setenv(name, "")
	mixer.name_session("Ana Maria", tmp_path / "ana.png")
	assert mixer.os.environ["PULSE_PROP"] == "application.name='Ana Maria'"
	assert '"application.name": "Ana Maria"' in mixer.os.environ["PIPEWIRE_PROPS"]


def test_a_program_in_a_hidden_terminal_reads_its_keys_and_ends_with_it(tmp_path: Path) -> None:
	script = 'tty; stty size; pwd; read line; echo "got $line"; sleep 60'
	terminal = spawn(["sh", "-c", script], {"PATH": "/usr/bin:/bin"}, 40, 100, str(tmp_path))
	shown = ""
	terminal.write("bonjour\n")
	deadline = time.monotonic() + 10
	while "got bonjour" not in shown and time.monotonic() < deadline:
		shown += terminal.read(4096)
	assert "/dev/pts/" in shown and "40 100" in shown and str(tmp_path) in shown and "got bonjour" in shown
	assert terminal.isalive()
	terminal.close(force=True)
	assert not terminal.isalive()
	terminal.close(force=True)


def test_the_app_started_by_the_desktop_finds_what_the_user_installed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
	monkeypatch.setenv("HOME", str(tmp_path))
	own = f"{tmp_path}/.local/bin"
	assert launcher.search_path("/usr/bin") == f"{own}:/usr/bin"
	assert launcher.search_path(f"/usr/bin:{own}") == f"/usr/bin:{own}"


def test_a_program_has_the_name_the_config_gives_it_on_windows() -> None:
	assert consent.executable(1 << 30) == ""
	assert consent.executable(mixer.os.getpid()).startswith("python")


def test_an_element_keeps_its_number_and_the_users_yes_lasts_for_the_task_that_asked(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	user_config = tmp_path / "config.toml"
	user_config.write_text('apps = { "gedit.exe" = "act" }\n', encoding="utf-8")
	monkeypatch.setattr(config, "USER_CONFIG", user_config)

	def on_screen(_connection: object, window: accessibility.Node) -> list[accessibility.Node]:
		return [(window[0], path) for path in shown]

	def describe(_connection: object, node: accessibility.Node) -> str:
		return shown[node[1]]

	monkeypatch.setattr(accessibility, "on_screen", on_screen)
	monkeypatch.setattr(accessibility, "describe", describe)
	monkeypatch.setattr(consent, "APPROVED", approved := set[tuple[str, str]]())
	monkeypatch.setattr(approval, "APPROVED", approved)
	approval.ELEMENTS.clear()

	def numbers() -> list[str]:
		return list(accessibility.number_elements(Mock(), (":1", "/window"), "gedit.exe"))

	def asked(element: str, task: str) -> bool:
		return approval.permission("mcp__clairechan__press", {"element": element}, task) is not None

	shown = {"/1": 'button "Follow"', "/2": 'button "Menu"'}
	follow, menu = numbers()
	shown = {"/3": 'button "New"', "/1": 'button "Follow"', "/2": 'button "Delete"'}
	added, same_follow, renamed = numbers()
	assert same_follow == follow and len({follow, menu, added, renamed}) == 4

	with pytest.raises(approval.RefusedError, match="did not let me act"):
		approval.allowed(follow, accessibility.Element)
	assert asked(follow, "t1")
	approval.allowed(follow, accessibility.Element)
	assert not asked(follow, "t1") and asked(follow, "t2") and asked(renamed, "t1")


@pytest.mark.skipif(reading.espeak() is None, reason="needs the espeak-ng library")
def test_a_japanese_voice_reads_french_as_it_is_written() -> None:
	said = reading.reading("Bonjour, **je suis** Claire !")
	assert said.startswith("ボンジュル、") and said.endswith("!")
	assert not reading.reading("")


def test_a_desktop_in_french_leaves_the_reset_of_a_limit_readable() -> None:
	""" Qt sets the language of the desktop as an application starts, so a process of its own starts one, as hers do. """
	probe = "\n".join((
		"from datetime import datetime",
		"from PySide6.QtCore import QCoreApplication",
		"from clairechan import i18n",
		"from clairechan.claude_code.panels import limit_reset",
		"app = QCoreApplication([])",
		"now, message = datetime(2026, 12, 31, 22), 'Your limit · resets 11pm (Europe/Paris)'",
		"before = limit_reset(message, now)",
		"i18n.read_english_dates()",
		"print(before, limit_reset(message, now) - int(now.timestamp()))",
	))
	french = os.environ | {"LC_ALL": "fr_FR.UTF-8"}
	run = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, check=True, env=french)
	assert run.stdout.split()[1] == "3600"



def test_the_end_of_the_session_quits_the_app_without_an_error() -> None:
	probe = "\n".join((
		"import os, signal, threading",
		"from PySide6.QtCore import QCoreApplication",
		"from clairechan.app.process import quit_when_told",
		"app = QCoreApplication([])",
		"quit_when_told(app)",
		"threading.Timer(0.2, os.kill, (os.getpid(), signal.SIGTERM)).start()",
		"raise SystemExit(app.exec())",
	))
	run = subprocess.run([sys.executable, "-c", probe, "probe"], capture_output=True, text=True, check=False, timeout=30)
	assert (run.returncode, run.stderr) == (0, "")

