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
	usage = NOTHING | {"agents": NOTHING, "days_shown": 30, "heavy_context": 200_000, "machines": ["laptop"], "tokens": {
		"total": SPENT, "days": [{"day": time.strftime("%Y-%m-%d"), **SPENT}],
		"machines": [{"runner": "laptop", **SPENT}], "models": [{"engine": "codex", "model": "gpt-6.3-astra", **SPENT}],
	}}
	with hub_page(chrome, {"/api/usage": usage}, touch=False) as page:
		page.run("document.getElementById('open-consumption').click()")
		eventually(lambda: page.run("document.querySelectorAll('#consumption-body .card').length") == 3, "the cards")
		rows = json.loads(str(page.run(
			"JSON.stringify([...document.querySelectorAll('#consumption-body td')].map((cell) => cell.textContent))",
		)))
		shown = [row.replace("\xa0", " ").upper() for row in rows]
		assert shown == ["GPT-6.3-ASTRA", "12", "1 K", "90 %", "2 K"]


def test_a_machine_picked_narrows_the_page_to_it_and_stays_among_the_choices(chrome: Devtools) -> None:
	spent = {name: SPENT | {"answers": answers} for name, answers in (("laptop", 30), ("server", 12))}
	usage = NOTHING | {"agents": NOTHING, "days_shown": 30, "heavy_context": 200_000, "machines": list(spent), "tokens": {
		"total": SPENT | {"answers": 42}, "days": [{"day": time.strftime("%Y-%m-%d"), **SPENT}],
		"machines": [{"runner": name, **each} for name, each in spent.items()],
		"models": [{"engine": "codex", "model": "gpt", **SPENT}],
	}}
	alone = usage | {"machines": ["laptop"], "tokens": usage["tokens"] | {
		"total": spent["server"], "machines": [{"runner": "server", **spent["server"]}],
	}}
	with hub_page(chrome, {"/api/usage": usage}, touch=False) as page:
		page.run(f"""(() => {{
			const real = window.fetch;
			window.__usage = [];
			window.fetch = (path, init) => {{
				if (String(path).startsWith("/api/usage")) window.__usage.push(String(path));
				if (!String(path).includes("machine=server")) return real(path, init);
				return Promise.resolve(new Response(JSON.stringify({json.dumps(alone)})));
			}};
		}})()""")
		page.run("document.getElementById('open-consumption').click()")
		first = "document.querySelector('#consumption-body .tile strong')?.textContent"
		eventually(lambda: page.run(first) == "42", "the whole")
		assert page.run("document.querySelectorAll('#consumption-body .data-table').length") == 2, "by model and by machine"
		page.run("""(() => {
			const menu = document.getElementById("usage-machine");
			menu.value = "server";
			menu.dispatchEvent(new Event("change"));
		})()""")
		eventually(lambda: page.run(first) == "12", "the machine alone")
		assert page.run("document.querySelectorAll('#consumption-body .data-table').length") == 1
		assert page.run("[...document.getElementById('usage-machine').options].map((each) => each.value).join()") == ",laptop,server"
		assert page.run("document.getElementById('usage-machine').value") == "server"
		assert page.run("window.__usage.at(-1)") == "/api/usage?days=30&machine=server"

