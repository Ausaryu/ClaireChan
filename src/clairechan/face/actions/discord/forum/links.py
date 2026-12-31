""" Opens the links of the messages she answers, whose text her session is given.

Strangers write them, so nothing but the public web is reached: `connect_to` sees each address a request is about to connect to,
once the name is resolved and again at each redirect. The session never chooses a link, as one it writes could carry away
what it was told besides the post.
"""
# Imports
import asyncio
import ipaddress
import logging
import re
import socket
from collections.abc import Iterable
from html.parser import HTMLParser
from typing import override

import aiohttp

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
LINK: re.Pattern[str] = re.compile(r"https?://[^\s<>\"]+", re.IGNORECASE)
PORTS: tuple[int, ...] = (80, 443)
AT_MOST: int = 3
""" The links opened for one answer. """
REDIRECTS: int = 5
PAGE_S: float = 15.0
PAGE_BYTES: int = 2**20
""" The most read of a page, whose rest is left out. """
TEXT_CHARS: int = 20_000
""" The most given of its text. """
HEADERS: dict[str, str] = {"User-Agent": "Mozilla/5.0 (compatible; ClaireChan)"}


# Classes
class Text(HTMLParser):
	""" What a page shows. """
	def __init__(self) -> None:
		super().__init__()
		self.found: list[str] = []
		self.hidden = False

	@override
	def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
		self.hidden = tag in ("script", "style")

	@override
	def handle_endtag(self, tag: str) -> None:
		self.hidden = False

	@override
	def handle_data(self, data: str) -> None:
		if not self.hidden and (text := " ".join(data.split())):
			self.found.append(text)


# Functions
def written_in(texts: Iterable[str]) -> list[str]:
	""" The last links of the texts, each one once.

	>>> written_in(["See [this](https://example.com/a), <http://example.org/?q=1>.", "https://example.com/a ftp://example.com"])
	['https://example.com/a', 'http://example.org/?q=1']
	"""
	found = [link.rstrip(").,;:!?'*_]|") for text in texts for link in LINK.findall(text)]
	return list(dict.fromkeys(found))[-AT_MOST:]


async def opened(links: Iterable[str]) -> list[dict[str, str]]:
	""" Each link with the text of its page, or without one when it cannot be read. """
	connector = aiohttp.TCPConnector(socket_factory=connect_to)
	# No cookie, and no proxy nor password of this PC, which `trust_env` would take
	async with aiohttp.ClientSession(
		connector=connector, cookie_jar=aiohttp.DummyCookieJar(), headers=HEADERS, timeout=aiohttp.ClientTimeout(total=PAGE_S),
		trust_env=False,
	) as web:
		return await asyncio.gather(*(page(web, link) for link in links))


async def page(web: aiohttp.ClientSession, link: str) -> dict[str, str]:
	try:
		async with web.get(link, max_redirects=REDIRECTS, raise_for_status=True) as answer:
			if not (answer.content_type.startswith("text/") or answer.content_type == "application/json"):
				return {"url": link, "error": f"not a text, but {answer.content_type}"}
			body = bytearray()
			async for piece in answer.content.iter_chunked(2**16):
				body += piece
				if len(body) >= PAGE_BYTES:
					break
			text = body[:PAGE_BYTES].decode(answer.charset or "utf-8", errors="replace")
			shown = await asyncio.to_thread(shown_by, text) if answer.content_type == "text/html" else text
			return {"url": link, "text": shown[:TEXT_CHARS]}
	except (aiohttp.ClientError, OSError, ValueError, LookupError) as error:
		# The post is not told why, which would tell what answers on the network of this PC
		LOG.info("A link of a Discord post was not read: %s", type(error).__name__)
		return {"url": link, "error": "could not be read"}


def shown_by(html: str) -> str:
	r""" The text of a page, a line for each piece of it.

	>>> shown_by("<title>Hi</title><style>p {}</style><p>One &amp;\n two<script>let a = '<p>'</script><p>Three")
	'Hi\nOne & two\nThree'
	"""
	parser = Text()
	parser.feed(html)
	parser.close()
	return "\n".join(parser.found)


def connect_to(place: tuple[int, int, int, str, tuple[str, int] | tuple[str, int, int, int]]) -> socket.socket:
	""" The socket of a connection, `place` being the very address it goes to: a name cannot change address after the check.

	Raises:
		PermissionError: It is not on the public web.
	"""
	family, kind, protocol, _, (address, port, *_) = place
	if port not in PORTS or not is_public(address):
		raise PermissionError("not on the public web")
	return socket.socket(family, kind, protocol)


def is_public(address: str) -> bool:
	""" Whether an address is out of this PC, its networks and its VPN. No IPv6 one is, as those of a home look public too.

	>>> [is_public(address) for address in ("10.0.0.1", "127.0.0.1", "169.254.169.254", "100.64.0.1", "0.0.0.0", "224.0.0.1")]
	[False, False, False, False, False, False]
	>>> is_public("8.8.8.8"), is_public("2606:4700::1111"), is_public("::ffff:10.0.0.1")
	(True, False, False)
	"""
	known = ipaddress.ip_address(address)
	return known.version == 4 and known.is_global and not known.is_multicast

