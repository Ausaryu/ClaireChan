""" The terminals of a machine: what they print reaches the hub, and a command of the session runs as root there
once the user typed their password, which it is never told. """
# Imports
import os
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from waiting import eventually

from clairechan.hub_protocol import shell_asks, to_hub, to_runner
from clairechan.hub_protocol.shells import BUSY, CLOSED, REFUSED, Shells

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.skipif(sys.platform == "win32", reason="Windows has no sudo, and its shell is not sh")
FAKE_SUDO: str = """#!/bin/sh
[ "$1" = -k ] || exit 1
shift
printf 'Password: '
read -r typed
[ "$typed" = secret ] && exec "$@"
exit 1
"""


# Classes
class Machine:
	""" The shells of a machine and all they told the hub of the conversation c1. """

	def __init__(self, folder: Path) -> None:
		self.told: list[to_hub.Shell] = []
		self.shells, self.folder = Shells(self.told.append), folder

	def ask(self, asked: shell_asks.Asked | shell_asks.Sudo) -> None:
		self.shells.on_message(to_runner.Shell("c1", asked, str(self.folder)))

	def prints(self, text: str) -> None:
		eventually(lambda: text in "".join(each.text for each in self.told), f"{text} printed")

	@property
	def ran(self) -> list[shell_asks.Ran]:
		return [each.ran for each in self.told if each.ran]


# Functions
def shown(why: str, printed: str) -> str:
	return f"{why}\n\n```\n{printed}\n```"


@pytest.fixture
def machine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Machine]:
	(tmp_path / "sudo").write_text(FAKE_SUDO)
	(tmp_path / "sudo").chmod(0o755)
	monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
	monkeypatch.setenv("SHELL", "/bin/sh")
	machine = Machine(tmp_path)
	yield machine
	machine.ask(shell_asks.Closed())


def test_a_terminal_opened_again_shows_all_it_printed_and_a_closed_one_leaves_its_place(machine: Machine) -> None:
	machine.ask(shell_asks.Opened(24, 80))
	machine.ask(shell_asks.Typed("echo $((6*7))\r"))
	machine.prints("42")
	machine.ask(shell_asks.Opened(30, 100))
	assert machine.told[-1].reset and "42" in machine.told[-1].text

	machine.ask(shell_asks.Closed())
	assert machine.told[-1].ended
	machine.ask(shell_asks.Opened(24, 80))
	machine.ask(shell_asks.Typed("echo $((7*7))\r"))
	machine.prints("49")


def test_a_command_runs_as_root_once_the_password_is_typed_and_its_session_never_reads_it(machine: Machine) -> None:
	machine.ask(shell_asks.Sudo("echo $((6*7)); exit 3"))
	machine.prints("Password: ")
	assert not machine.ran
	machine.ask(shell_asks.Typed("secret\r"))
	eventually(lambda: machine.ran, "the end of the command")
	assert machine.ran == [shell_asks.Ran("echo $((6*7)); exit 3", 3, "42")]

	eventually(lambda: machine.told[-1].ended, "the terminal closed by itself")
	machine.ask(shell_asks.Sudo("echo $((7*7))"))
	eventually(lambda: "".join(each.text for each in machine.told).count("Password: ") == 2, "the password asked again")
	machine.ask(shell_asks.Typed("wrong\r"))
	eventually(lambda: len(machine.ran) == 2, "the refusal")
	assert machine.ran[1] == shell_asks.Ran("echo $((7*7))", None, shown(REFUSED, "echo $((7*7))\n\nPassword:"))


def test_a_command_neither_takes_a_terminal_in_use_nor_leaves_its_session_waiting_once_closed(machine: Machine) -> None:
	machine.ask(shell_asks.Opened(24, 80))
	machine.ask(shell_asks.Typed("echo rea''dy; cat\r"))
	machine.prints("ready")
	machine.ask(shell_asks.Sudo("true"))
	assert machine.ran == [shell_asks.Ran("true", None, BUSY)]

	machine.ask(shell_asks.Closed())
	machine.ask(shell_asks.Sudo("true"))
	machine.prints("Password: ")
	machine.ask(shell_asks.Closed())
	assert machine.ran[1] == shell_asks.Ran("true", None, shown(CLOSED, "true\n\nPassword:"))


def test_a_password_prompt_left_with_ctrl_c_tells_the_session(machine: Machine) -> None:
	machine.ask(shell_asks.Sudo("true"))
	machine.prints("Password: ")
	machine.ask(shell_asks.Typed("\x03"))
	eventually(lambda: machine.ran, "the refusal")
	assert machine.ran == [shell_asks.Ran("true", None, shown(REFUSED, "true\n\nPassword:"))]


def test_a_conversation_without_a_folder_has_its_terminal_in_the_users_own(
	machine: Machine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setenv("HOME", str(tmp_path))
	machine.shells.on_message(to_runner.Shell("c1", shell_asks.Opened(24, 200)))
	machine.ask(shell_asks.Typed("pwd\r"))
	machine.prints(str(tmp_path))


def test_a_session_reads_what_a_command_cut_short_printed_but_neither_the_password_nor_what_came_before(machine: Machine) -> None:
	machine.ask(shell_asks.Opened(24, 80))
	machine.ask(shell_asks.Typed("echo pri''vate\r"))
	machine.prints("private")
	eventually(lambda: "private" in machine.told[-1].text or machine.told[-1].text.endswith("$ "), "the prompt back")
	machine.ask(shell_asks.Sudo("echo step''s; cat"))
	machine.prints("Password: ")
	machine.ask(shell_asks.Typed("secret\r"))
	machine.prints("steps")
	machine.ask(shell_asks.Closed())
	assert machine.ran == [shell_asks.Ran("echo step''s; cat", None, shown(CLOSED, "steps"))]
	assert "secret" not in "".join(each.text for each in machine.told)

