""" The texts typed into the prompt box of an interactive `claude`, played by `FakeTerminal`: each one is sent whole, and once. """
# Imports
import pyte
import pytest
from fake_terminal import BOX, FakeTerminal
from waiting import eventually

from clairechan.claude_code import terminal
from clairechan.claude_code.typist import Typist

# Constants
LONG: str = "Range.\n" + "\n".join(f"{number}. Un élément de la liste" for number in range(80))


# Functions
def type_all(claude: FakeTerminal, *texts: str) -> None:
	""" Types the texts as a session does, until none waits. """
	typing, screen = Typist(texts), terminal.Screen(200, 50)
	output = pyte.Stream(screen)

	def none_waits() -> bool:
		while not claude.output.empty():
			output.feed(claude.read(4096))
		if keys := typing.step(screen.text()):
			claude.write(keys)
		return not typing.waiting

	eventually(none_waits, "the texts to be sent")


@pytest.mark.parametrize(("texts", "sent"), [
	(["Range.", "Et le lint ?"], ["Range.", "Et le lint ?"]),
	(["?", "!important"], [" ?", " !important"]),
	(["Range D:\\"], ["Range D:\\ "]),
	(["Merci 👍", "👍"], ["Merci 👍", "👍"]),
	(["a" * 2_000], ["a" * 2_000]),
	([LONG, "Et le lint ?"], [LONG, "Et le lint ?"]),
	([LONG * 6], [LONG * 6]),
	(["def a():\r\n\treturn 1"], ["def a():\n\treturn 1"]),
])
def test_every_text_is_sent_whole_and_once_by_a_box_that_misses_enters_and_holds_the_text_of_a_stopped_turn(
	texts: list[str], sent: list[str],
) -> None:
	claude = FakeTerminal(missed=2)
	claude.show_box(f"Compte jusqu'à 100\n{LONG}")
	type_all(claude, *texts)
	assert claude.sent == sent


def test_a_text_too_tall_for_the_screen_is_sent_by_a_box_that_grows_with_what_it_holds() -> None:
	class Growing(FakeTerminal):
		def show_box(self, held: str = "") -> None:
			self.box = held
			self.output.put(BOX.format("", ">", held.replace("\n", "\r\n")))

	claude = Growing()
	claude.show_box()
	type_all(claude, LONG, "Et le lint ?")
	assert claude.sent == [LONG, "Et le lint ?"]


def test_a_text_the_box_never_shows_as_it_was_typed_is_sent_all_the_same() -> None:
	class Odd(FakeTerminal):
		def show_box(self, held: str = "") -> None:
			super().show_box("..." if held else "")
			self.box = held

	claude = Odd()
	claude.show_box()
	type_all(claude, "Range.")
	assert claude.sent == ["Range."]

