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
		assert phone.run(WRITTEN) == ["Another one."]


def test_a_text_told_whole_after_the_next_one_began_leaves_that_one_being_written(chrome: Devtools) -> None:
	with answering(chrome) as phone:
		write(phone, "I read the code.\n\nIt is")
		step(phone, 21, "said", "I read the code.", writing="It is")
		texts = "[...document.querySelectorAll('.msg.interim')].map((node) => node.querySelector('p').innerText)"
		assert phone.run(texts) == ["I read the code.", "It is"]
		write(phone, " fine.", more=True)
		assert phone.run(WRITTEN) == ["It is fine."]

