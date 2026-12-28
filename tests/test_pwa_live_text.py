""" The text the model is writing as the thread shows it, growing until the step that tells it whole, in a headless Chrome. """
# Imports
from collections.abc import Generator
from contextlib import contextmanager

import pytest
from pwa_pages import Devtools
from test_pwa_gestures import Gestures, driven, tell
from test_pwa_interface import AT_END, LONG
from waiting import eventually

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser
TEXT: str = (
	"# The menu\n\nIt holds **three** parts, read by `menu.py`:\n\n- the rows\n- the [tray](https://example.org/tray)\n\n"
	"```py\nrows = load()\n\nprint(rows)\n```\n\n| Part | File |\n|---|---|\n| Rows | `rows.py` |\n\nThat is all."
)
WRITTEN: str = "[...document.querySelectorAll('.msg.writing')].map((node) => node.innerText)"
OPACITIES: str = "[...document.querySelectorAll('.writing .fresh')].map((node) => Number(getComputedStyle(node).opacity))"
""" How much each step of the text that still fades in shows. """
TOP: str = "document.getElementById('thread').scrollTop"
PIECES: list[tuple[str, str, str]] = [
	("It holds **three par", "strong", "three par"),
	("It holds **three*", "strong", "three"),
	("Run `make te", "code", "make te"),
	("The rows:\n- one\n- ", "ul", "one"),
	("Then:\n```py\nrows = 1", "pre", "rows = 1"),
	("Parts:\n| Part | Fi", "th:last-of-type", "Fi"),
	("Parts:\n| Part | File |\n|--", "table", "Part\tFile"),
	("Parts:\n| Part | File |\n|---|---|\n| Rows", "td", "Rows"),
	("Read [the docs](https://exam", "p", "Read the docs"),
	("Here: ![Screen](shots/scr", "p", "Here: Screen"),
]
""" A text cut anywhere, with what an element of it shows meanwhile. """


# Functions
@contextmanager
def answering(chrome: Devtools) -> Generator[Gestures]:
	""" A phone that shows a long conversation, whose last prompt is being answered. """
	with driven(chrome, LONG, ".hers", touch=True) as phone:
		step(phone, 20, "prompt", "Explain the menu.")
		yield phone


def write(page: Gestures, text: str, *, more: bool = False) -> None:
	tell(page, {"kind": "writing", "conversation": "c1", "text": text, "more": more})


def step(page: Gestures, number: int, kind: str, text: str, **fields: object) -> None:
	tell(page, {"kind": "event", "conversation": "c1", "event": {"id": number, "kind": kind, "text": text, "at": number, **fields}})


def blocks(page: Gestures, message: str) -> object:
	""" The blocks of the last message of the class, with where its first one stands in the thread. """
	return page.run(f"""(() => {{
		const shown = [...[...document.querySelectorAll(".{message}")].at(-1).querySelectorAll("h1, h2, h3, h4, p, ul, pre, table")];
		const {{ left, top, width }} = shown[0].getBoundingClientRect();
		return [left, Math.round(top + {TOP}), width, ...shown.map((node) => node.outerHTML)];
	}})()""")


def test_a_text_grows_as_it_is_written_and_looks_the_same_once_the_reply_tells_it_whole(chrome: Devtools) -> None:
	with answering(chrome) as phone:
		write(phone, TEXT[:60])
		phone.run("window.__first = document.querySelector('.writing').firstElementChild")
		for start in range(60, len(TEXT), 7):
			write(phone, TEXT[start:start + 7], more=True)
		eventually(lambda: "That is all." in str(phone.run(WRITTEN)) and phone.run(OPACITIES) == [], "the text to unroll")
		assert phone.run("window.__first.isConnected"), "a block already written was drawn again"
		assert "Writing" in str(phone.run("document.querySelector('.typing').innerText"))
		written = blocks(phone, "writing")

		step(phone, 21, "reply", TEXT, writing="")
		assert phone.run(WRITTEN) == []
		assert blocks(phone, "hers") == written
		assert phone.run("window.__errors") == []


@pytest.mark.parametrize(("text", "element", "shown"), PIECES)
def test_a_text_cut_in_the_middle_of_its_markdown_shows_no_mark(chrome: Devtools, text: str, element: str, shown: str) -> None:
	with answering(chrome) as phone:
		write(phone, text)
		assert str(phone.run(f"document.querySelector('.writing {element}').innerText")).strip() == shown
		whole = str(phone.run("document.querySelector('.writing').innerText"))
		assert not set("*`[]|-") & set(whole)


def test_a_reader_who_went_up_stays_there_and_one_at_the_end_follows_it(chrome: Devtools) -> None:
	line = "Another line of the reply.\n\n"
	with answering(chrome) as phone:
		write(phone, line)
		for _ in range(12):
			write(phone, line, more=True)
		eventually(lambda: phone.run(AT_END), "the thread to follow the text")

		phone.run(f"{TOP} -= 60")
		phone.frames()
		read = phone.run(TOP)
		for _ in range(12):
			write(phone, line, more=True)
		step(phone, 21, "reply", line * 25, writing="")
		assert phone.run(TOP) == read


def test_the_page_asks_for_the_texts_of_the_conversation_it_shows_and_for_none_while_hidden(chrome: Devtools) -> None:
	asked = "window.__sent.filter((item) => item.kind === 'follow').map((item) => item.conversation)"
	with answering(chrome) as phone:
		assert set(phone.run(asked)) == {"c1"}  # type: ignore[arg-type]
		write(phone, "Half of a tex")
		phone.run("""window.__sent.length = 0;
			Object.defineProperty(document, "hidden", { configurable: true, get: () => window.__away });
			for (window.__away of [true, false]) document.dispatchEvent(new Event("visibilitychange"));""")
		assert phone.run(asked) == ["", "c1"]
		# The text ended while nobody looked: the hub answers with none
		write(phone, "")
		assert phone.run(WRITTEN) == []
		# A text of the conversation shown before may still come
		write(phone, "Another")
		tell(phone, {"kind": "writing", "conversation": "c2", "text": "Elsewhere", "more": False})
		write(phone, " one.", more=True)
		eventually(lambda: phone.run(WRITTEN) == ["Another one."], "the text to unroll")


def test_a_piece_unrolls_little_by_little_even_once_the_reply_told_it_whole(chrome: Devtools) -> None:
	text = " ".join(f"word{number}" for number in range(120))
	shown = "(document.querySelector('.msg.writing')?.innerText || '').length"
	replied = "[...document.querySelectorAll('.msg.hers')].at(-1).textContent.includes('word119')"
	with answering(chrome) as phone:
		# The machines of the CI ask for less motion
		phone.call("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-reduced-motion", "value": "no-preference"}]})
		write(phone, "")
		phone.run(f"window.__seen = []; window.__watch = setInterval(() => window.__seen.push({shown}), 40)")
		write(phone, text)
		step(phone, 21, "reply", text, writing="")
		assert not phone.run(replied), "the reply shows whole before its text unrolled"
		eventually(lambda: phone.run(replied), "the reply to take the place of the text")

		seen: list[int] = phone.run("clearInterval(window.__watch), window.__seen.filter(Boolean)")  # type: ignore[assignment]
		assert len(set(seen)) > 8
		assert seen == sorted(seen)
		assert phone.run(WRITTEN) == []
		assert phone.run("[...document.querySelectorAll('.msg.hers')].at(-1).querySelector('p').innerText") == text


@pytest.mark.parametrize("written", [True, False], ids=["written", "told whole"])
def test_a_text_fades_in_and_goes_on_doing_so_once_a_tool_follows_it(chrome: Devtools, *, written: bool) -> None:
	text = "I read **how** the project publishes, " + " ".join(f"word{number}" for number in range(60))
	said = "[...document.querySelectorAll('.msg.interim')].map((node) => node.querySelector('p').innerText)"
	with answering(chrome) as phone:
		phone.call("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-reduced-motion", "value": "no-preference"}]})
		write(phone, "")
		if written:
			write(phone, text)
		step(phone, 21, "said", text, writing="")
		step(phone, 22, "tool", "", tool="Read", use="u1")
		eventually(lambda: len(phone.run(OPACITIES)) > 4, "the text to unroll")  # type: ignore[arg-type]
		fading: list[float] = phone.run(OPACITIES)  # type: ignore[assignment]
		assert "*" not in str(phone.run(WRITTEN))
		assert fading == sorted(fading, reverse=True)
		assert fading[-1] < 0.5 < fading[0]
		assert phone.run("document.querySelector('.writing').nextElementSibling.matches('.steps')"), "the text stays above the tool"

		eventually(lambda: phone.run(WRITTEN) == [], "the text to end")
		assert phone.run(said) == [text.replace("*", "")]
		assert phone.run("document.querySelectorAll('.steps').length") == 1
		assert phone.run("window.__errors") == []


def test_a_text_told_whole_after_the_next_one_began_leaves_that_one_being_written(chrome: Devtools) -> None:
	with answering(chrome) as phone:
		write(phone, "I read the code.\n\nIt is")
		step(phone, 21, "said", "I read the code.", writing="It is")
		texts = "[...document.querySelectorAll('.msg.interim')].map((node) => node.querySelector('p').innerText)"
		assert phone.run(texts) == ["I read the code.", "It is"]
		write(phone, " fine.", more=True)
		eventually(lambda: phone.run(WRITTEN) == ["It is fine."], "the text to unroll")

