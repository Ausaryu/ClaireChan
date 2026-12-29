""" The changes of account in the settings and the account in use among the usage bars, in a headless Chrome. """
# Imports
import json

import pytest
from pwa_pages import EVENTS, Devtools
from test_pwa_account_menu import ACCOUNTS
from test_pwa_gestures import driven, tell
from test_pwa_interface import C1

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser
SENT: str = "JSON.stringify((window.__sent || []).filter((each) => each.kind === 'rotate').map((each) => each.rotation))"
SHOWN: str = """(() => {
	const [on, at] = document.querySelectorAll("#rotation input");
	return JSON.stringify([on.checked, at.value, at.disabled, document.querySelector("#rotation select").value]);
})()"""
PICK: str = """(() => {{
	const field = document.querySelector("#rotation {field}");
	field.{key} = {value};
	field.dispatchEvent(new Event("change"));
}})()"""
IN_USE: str = "[...document.querySelectorAll('#usage .preferred .account-name')].map((name) => name.textContent).join()"


# Functions
def test_the_settings_say_when_and_where_the_turns_go_next_and_the_bars_color_the_account_in_use(chrome: Devtools) -> None:
	with driven(chrome, EVENTS[C1], ".hers", touch=False) as page:
		def shown() -> list[object]:
			return json.loads(str(page.run(SHOWN)))

		def sent() -> list[object]:
			return json.loads(str(page.run(SENT)))

		tell(page, ACCOUNTS | {"preferred": "default", "in_use": {"pc": "Fabien"}})
		page.run("document.getElementById('open-settings').click()")
		assert shown() == [True, "90", False, "room"]
		assert page.run(IN_USE) == "Claude Max"

		page.run(PICK.format(field="input[type=number]", key="value", value="20"))
		page.run(PICK.format(field="select", key="value", value="'weekly'"))
		kept = {"on": True, "terminals": False}
		assert sent() == [kept | {"at": 40, "next": "room"}, kept | {"at": 90, "next": "weekly"}]

		tell(page, ACCOUNTS | {"preferred": "default", "rotation": {"on": False, "at": 75, "next": "weekly"}})
		assert shown() == [False, "75", True, "weekly"]
		assert page.run(IN_USE) == "Claude Pro"

