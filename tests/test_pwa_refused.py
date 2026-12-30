""" What the page does of a 401: the hub alone may have it forget the device's token. """
# Imports
import json

import pytest
from pwa_pages import QUESTIONS_MOCK, Devtools
from test_pwa_beside import PLUGIN
from test_pwa_interface import hub_page
from waiting import eventually

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser
REFUSING: str = QUESTIONS_MOCK + """
const answered = window.fetch;
window.__refusal = %s;
window.fetch = async (path, init) => (window.__refusal !== null && path === "/api/plugins"
	? new Response(window.__refusal, { status: 401, headers: { "WWW-Authenticate": 'Basic realm="Home"' } }) : answered(path, init));
"""
""" A hub whose list of plugins, which the page asks for once greeted, is refused with a body until `__refusal` is null. """
RENEWING: str = QUESTIONS_MOCK + """
const answered = window.fetch;
window.__accepted = "token";
window.__refused = 0;
hello.renew = true;
const release = new Promise((resolve) => (window.__release = resolve));
window.fetch = async (path, init) => {
	if (path === "/api/token") {
		window.__accepted = "new";
		await release;
		return Response.json({ token: "new" });
	}
	if (path !== "/api/plugins" || init.headers.Authorization === `Bearer ${window.__accepted}`) return answered(path, init);
	window.__refused++;
	return Response.json({ detail: "unauthorized" }, { status: 401 });
};
"""
""" A hub that renews the token as it greets the page, its answer held until `__release`, and refuses the former one at once. """
KEPT: str = "JSON.stringify([document.getElementById('pairing').open, localStorage.getItem('claire.token')])"
LISTED: str = "!!document.querySelector('.plugin-view')"
PAIRING: str = "document.getElementById('pairing').open"
BANNER: str = "document.getElementById('offline')"


# Functions
@pytest.mark.parametrize("body", ["<html>401 Authorization Required</html>", '{"error": "Log in to go on."}'])
def test_a_401_from_elsewhere_than_the_hub_keeps_the_token_and_is_told_until_an_answer_comes(chrome: Devtools, body: str) -> None:
	with hub_page(chrome, {"/api/plugins": [PLUGIN]}, mock=REFUSING % json.dumps(body)) as page:
		eventually(lambda: page.run(f"{PAIRING} || !{BANNER}.hidden"), "the refusal")
		assert page.run(PAIRING) is False
		assert page.run("localStorage.getItem('claire.token')") == "token"
		assert 'Basic realm="Home"' in str(page.run(f"{BANNER}.textContent"))

		page.run("window.__refusal = null; import('/static/js/plugins.js').then(({ loadPlugins }) => loadPlugins())")
		eventually(lambda: page.run(f"{BANNER}.hidden"), "the banner to leave")


@pytest.mark.parametrize("body", ['{"error": "unauthorized"}', '{"detail": "unauthorized"}'])
def test_a_token_the_hub_refuses_is_forgotten(chrome: Devtools, body: str) -> None:
	with hub_page(chrome, {"/api/plugins": [PLUGIN]}, mock=REFUSING % "null") as page:
		page.run(f"window.__refusal = {json.dumps(body)}; import('/static/js/plugins.js').then(({{ loadPlugins }}) => loadPlugins())")
		eventually(lambda: page.run(PAIRING), "the pairing dialog")
		assert page.run("localStorage.getItem('claire.token')") is None


def test_a_call_refused_while_the_token_is_renewed_is_made_again_with_the_new_one(chrome: Devtools) -> None:
	with hub_page(chrome, {"/api/plugins": [PLUGIN]}, mock=RENEWING) as page:
		eventually(lambda: page.run("window.__accepted === 'new'"), "the renewal")
		page.run("import('/static/js/plugins.js').then(({ loadPlugins }) => loadPlugins()).then(() => { window.__asked = true; }); 0")
		eventually(lambda: page.run("window.__refused"), "the former token to be refused")
		page.run("window.__release()")
		eventually(lambda: page.run("window.__asked"), "the plugins, asked again")
		assert page.run(KEPT) == '[false,"new"]'


def test_a_page_whose_token_another_tab_renewed_takes_the_new_one(chrome: Devtools) -> None:
	with hub_page(chrome, {"/api/plugins": [PLUGIN]}, mock=RENEWING.replace("hello.renew = true", "hello.renew = false")) as page:
		eventually(lambda: page.run(LISTED), "the plugins")
		page.run("window.__accepted = 'new'; localStorage.setItem('claire.token', 'new')")
		page.run("import('/static/js/plugins.js').then(({ loadPlugins }) => loadPlugins()).then(() => { window.__asked = true; }); 0")
		eventually(lambda: page.run("window.__asked"), "the plugins, asked again")
		assert page.run("window.__refused") == 1
		assert page.run(KEPT) == '[false,"new"]'


def test_a_socket_refused_while_another_tab_renews_the_token_connects_with_the_new_one(chrome: Devtools) -> None:
	with hub_page(chrome, {"/api/plugins": [PLUGIN]}, mock=RENEWING.replace("hello.renew = true", "hello.renew = false")) as page:
		page.run("""
			window.__first = window.__socket;
			navigator.locks.request("claire.token", () => new Promise((resolve) => (window.__renewed = resolve)));
			setTimeout(() => { window.__first.onclose({ code: 4401 }); window.__closed = true; }); 0
		""")
		eventually(lambda: page.run("window.__closed"), "the refusal")
		page.run("window.__accepted = 'new'; localStorage.setItem('claire.token', 'new'); window.__renewed()")
		eventually(lambda: page.run("window.__socket !== window.__first"), "another socket")
		assert page.run(KEPT) == '[false,"new"]'

