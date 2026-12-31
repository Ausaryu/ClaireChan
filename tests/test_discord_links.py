""" The links of a Discord post are opened on the public web alone, against a server of the loopback the test lets through. """
# Imports
import asyncio
import socket
from collections.abc import Awaitable, Callable

import pytest
from aiohttp import web

from clairechan.face.actions.discord.forum import links

# Constants
LET_THROUGH: str = "127.0.0.1"
INSIDE: str = "127.0.0.2"
""" An address of this PC too, which the test does not let through. """


# Classes
class Site:
	""" What a test reads of its server: `asked` holds the host and the path of each request that reached it. """
	def __init__(self) -> None:
		self.asked: list[tuple[str, str]] = []
		self.headers: dict[str, str] = {}
		self.over = asyncio.Event()

	async def answer(self, request: web.Request) -> web.StreamResponse:
		self.asked.append((request.host.partition(":")[0], request.path))
		self.headers = dict(request.headers)
		port = request.host.partition(":")[2]
		match request.path:
			case "/page":
				return web.Response(text="<title>Hi</title><script>no</script><p>There", content_type="text/html")
			case "/long":
				return web.Response(text="a" * (links.PAGE_BYTES * 2))
			case "/picture":
				return web.Response(body=b"\x89PNG", content_type="image/png")
			case "/slow":
				await self.over.wait()
			case "/loop":
				raise web.HTTPFound("/loop")
			case "/inside":
				raise web.HTTPFound(f"http://{INSIDE}:{port}/page")
			case "/name":
				raise web.HTTPFound(f"http://inside.example:{port}/page")
			case "/file":
				raise web.HTTPFound("file:///C:/Windows/win.ini")
			case _:
				pass
		raise web.HTTPNotFound


# Functions
@pytest.fixture
def site(monkeypatch: pytest.MonkeyPatch) -> Site:
	""" The name `inside.example` leads inside, as a stranger may have theirs do. """
	real = socket.getaddrinfo

	def resolved(host: str, *arguments: object, **more: object) -> object:
		return real(INSIDE if host == "inside.example" else host, *arguments, **more)  # pyright: ignore[reportArgumentType, reportCallIssue]

	monkeypatch.setattr(socket, "getaddrinfo", resolved)
	monkeypatch.setattr(links, "is_public", LET_THROUGH.__eq__)
	return Site()


def visit(site: Site, monkeypatch: pytest.MonkeyPatch, job: Callable[[str], Awaitable[list[dict[str, str]]]]) -> list[dict[str, str]]:
	""" Runs a job on the port of a server that listens on every address of the loopback. """
	async def run() -> list[dict[str, str]]:
		app = web.Application()
		app.router.add_route("*", "/{path:.*}", site.answer)
		runner = web.AppRunner(app, shutdown_timeout=0)
		await runner.setup()
		await web.TCPSite(runner, "0.0.0.0", 0).start()
		port = int(runner.addresses[0][1])
		monkeypatch.setattr(links, "PORTS", (port,))
		try:
			return await job(str(port))
		finally:
			site.over.set()
			await runner.cleanup()
	return asyncio.run(run())


def test_a_page_is_given_as_its_text_without_anything_of_this_pc(site: Site, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
	page, = visit(site, monkeypatch, lambda port: links.opened([f"http://{LET_THROUGH}:{port}/page"]))
	assert page["text"] == "Hi\nThere"
	assert not {"Cookie", "Authorization", "Referer"} & set(site.headers)


@pytest.mark.parametrize(("host", "path"), [
	(INSIDE, "page"), ("inside.example", "page"), ("[::1]", "page"),
	(LET_THROUGH, "inside"), (LET_THROUGH, "name"), (LET_THROUGH, "file"),
])
def test_no_address_inside_is_reached_by_its_number_its_name_or_a_redirect(
	site: Site, monkeypatch: pytest.MonkeyPatch, host: str, path: str,
) -> None:
	page, = visit(site, monkeypatch, lambda port: links.opened([f"http://{host}:{port}/{path}"]))
	assert page["error"] == "could not be read"
	assert all(asked == (LET_THROUGH, f"/{path}") for asked in site.asked)


def test_a_port_that_is_not_of_the_web_is_refused(site: Site, monkeypatch: pytest.MonkeyPatch) -> None:
	def job(port: str) -> Awaitable[list[dict[str, str]]]:
		monkeypatch.setattr(links, "PORTS", (80, 443))
		return links.opened([f"http://{LET_THROUGH}:{port}/page"])

	assert "error" in visit(site, monkeypatch, job)[0]
	assert site.asked == []


def test_what_a_page_takes_is_bounded(site: Site, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(links, "PAGE_S", 1.0)
	paths = ("long", "picture", "slow", "loop")
	long, picture, slow, loop = visit(
		site, monkeypatch, lambda port: links.opened([f"http://{LET_THROUGH}:{port}/{path}" for path in paths]),
	)
	assert len(long["text"]) == links.TEXT_CHARS
	assert "image/png" in picture["error"]
	assert "error" in slow and "error" in loop
	assert len([path for _, path in site.asked if path == "/loop"]) <= links.REDIRECTS + 1

