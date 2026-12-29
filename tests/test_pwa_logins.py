""" The accounts to sign in to on each machine and what its terminals run on, in a headless Chrome. """
# Imports
import json

import pytest
from pwa_pages import EVENTS, Devtools
from test_pwa_account_menu import ACCOUNTS
from test_pwa_gestures import driven, tell
from test_pwa_interface import C1

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser


# Functions
def test_a_machine_lists_the_accounts_of_the_others_and_signs_in_to_one_under_its_name(chrome: Devtools) -> None:
	with driven(chrome, EVENTS[C1], ".hers", touch=False) as page:
		def text(selector: str) -> list[str]:
			found = f"[...document.querySelectorAll('{selector}')].map((each) => each.textContent)"
			return json.loads(str(page.run(f"JSON.stringify({found})")))

		tell(page, ACCOUNTS | {
			"logins": {"pc": {"default": "pro@x.org", "Fabien": "max@x.org"}}, "terminals": {"pc": {"pro@x.org": True}},
			"missing": {"pc": [{"engine": "claude", "name": "Work", "email": "work@x.org"}]},
		})
		page.run("document.getElementById('open-settings').click()")
		assert text(".missing-accounts li > span") == ["Claude \u00b7 work@x.org"]
		notes = " ".join(text(".machine-summary .card-note"))
		assert "pro@x.org" in notes
		assert "max@x.org" in notes  # Which claude-swap lacks
		page.run("document.querySelector('.missing-accounts button').click()")
		assert text("#login-steps .providers button") == ["Claude"]
		page.run("document.querySelector('#login-steps .providers button').click()")
		sent = json.loads(str(page.run("JSON.stringify(window.__sent.find((each) => each.kind === 'sign_in'))")))
		assert sent == {"kind": "sign_in", "engine": "claude", "runner": "pc", "name": "Work", "email": "work@x.org"}

