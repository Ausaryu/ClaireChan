""" What the sister sessions write, as they write it: their transcript holds a text only once it is whole.
Each has a hook that posts the pieces to this machine, which a session does without while nobody listens. """
# Imports
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler
from typing import override

import msgspec

from clairechan import loopback
from clairechan.claude_code import hooks

# Constants
NAME: str = "sister_texts"
""" Names the address the hook posts to, the same from a start to the next for the sessions that outlive it. """
TIMEOUT_S: float = 5.0


# Functions
def hook() -> dict[str, list[dict[str, object]]]:
	""" The hook of a sister session's settings, none on a machine that never listened. """
	if not (address := loopback.kept(NAME)).port:
		return {}
	posted = {"type": "http", "url": f"http://127.0.0.1:{address.port}/{address.token}", "timeout": TIMEOUT_S}
	return {"MessageDisplay": [{"hooks": [posted]}]}


def serve(heard: Callable[[hooks.MessageDisplay], object]) -> None:
	""" Listens to the sister sessions of this machine, each piece of their texts `heard` on a thread of its own. """
	address = loopback.kept(NAME)

	class Request(BaseHTTPRequestHandler):
		def do_POST(self) -> None:
			if self.path.strip("/") != address.token:
				self.send_error(403)
				return
			body = self.rfile.read(int(self.headers["Content-Length"]))
			self.send_response(204)
			self.end_headers()
			heard(msgspec.json.decode(body, type=hooks.MessageDisplay))

		@override
		def log_message(self, format: str, *args: object) -> None:
			pass

	loopback.serve(Request, address, NAME)

