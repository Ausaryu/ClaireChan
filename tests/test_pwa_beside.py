""" The panel a plugin shows beside the conversations it names. """
# Imports
import pytest
from pwa_pages import QUESTIONS_MOCK, Devtools
from test_pwa_interface import hub_page
from waiting import eventually

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser
SHOWN: str = "JSON.stringify(['shell-panel', 'plugin-panel', 'context'].filter((id) => !document.getElementById(id).hidden))"
PLUGIN: dict[str, object] = {"name": "example", "title": "Example", "icon": "M4 4h16", "waiting": [], "beside": ["c1"]}
BUTTON: str = "document.querySelector('#beside-buttons button')"


# Functions
@pytest.mark.parametrize("width", [1400, 390])
def test_the_panel_opens_by_itself_where_the_page_is_wide_and_takes_the_place_of_the_context(
	chrome: Devtools, width: int,
) -> None:
	opens = width > 1100
	with hub_page(chrome, {"/api/plugins": [PLUGIN]}, mock=QUESTIONS_MOCK, touch=not opens) as page:
		page.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": 800, "deviceScaleFactor": 1, "mobile": not opens})
		eventually(lambda: page.run(f"!!{BUTTON}"), "its button")
		eventually(lambda: page.run(SHOWN) == ('["plugin-panel"]' if opens else "[]"), "the panel where it fits")
		if not opens:
			page.run(f"{BUTTON}.click()")
			assert page.run(SHOWN) == '["plugin-panel"]'
		page.run("document.getElementById('shell').click()")
		assert page.run(SHOWN) == '["shell-panel"]'
		page.run(f"{BUTTON}.click()")
		assert page.run(SHOWN) == '["plugin-panel"]'
		page.run("document.getElementById('close-plugin-panel').click()")
		assert "plugin-panel" not in str(page.run(SHOWN))

