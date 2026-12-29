""" The tokens of every machine on the consumption page, in a headless Chrome. """
# Imports
import json
import time

import pytest
from pwa_pages import Devtools
from stouputils.typing import JsonDict
from test_pwa_interface import hub_page
from waiting import eventually

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser
SPENT: JsonDict = {"answers": 12, "input": 100, "output": 2000, "cache_read": 900, "cache_write": 0}
NOTHING: JsonDict = {"total": {"turns": 0, "agents": 0}, "days": [], "conversations": [], "models": []}


# Functions
def test_the_consumption_page_shows_every_machine_even_when_claire_ran_nothing(chrome: Devtools) -> None:
	usage = NOTHING | {"agents": NOTHING, "days_shown": 30, "heavy_context": 200_000, "tokens": {
		"total": SPENT, "days": [{"day": time.strftime("%Y-%m-%d"), **SPENT}],
		"machines": [{"runner": "laptop", **SPENT}], "models": [{"engine": "codex", "model": "gpt-6.3-astra", **SPENT}],
	}}
	with hub_page(chrome, {"/api/usage": usage}, touch=False) as page:
		page.run("document.getElementById('open-consumption').click()")
		eventually(lambda: page.run("document.querySelectorAll('#consumption-body .card').length") == 4, "the cards")
		rows = json.loads(str(page.run(
			"JSON.stringify([...document.querySelectorAll('#consumption-body td')].map((cell) => cell.textContent))",
		)))
		shown = [row.replace("\xa0", " ").upper() for row in rows]
		assert shown == ["LAPTOP", "12", "1 K", "90 %", "2 K", "GPT-6.3-ASTRA", "12", "1 K", "90 %", "2 K"]

