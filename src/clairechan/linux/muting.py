""" The microphone of other applications, such as a call's, closed while the user speaks to her.

A call that runs under Wayland sees no key of the user's while another window has the focus, so its own push to mute does nothing.
"""
# Imports
import logging
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Mapping

import msgspec

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
POLL_S: float = 0.02
ANSWER_S: float = 3.0
NAMES: tuple[str, ...] = ("application.name", "application.process.binary")
""" What names the application a stream belongs to: Discord calls its own "WEBRTC VoiceEngine", and its program Discord. """


# Classes
class Recording(msgspec.Struct):
	""" A stream an application records, as PulseAudio tells it. """
	index: int
	mute: bool
	properties: dict[str, str]


# Functions
def start(holding: threading.Event, wanted: Callable[[], tuple[str, ...]]) -> None:
	""" Follows `holding` on a thread, on Linux only. """
	if sys.platform != "win32":
		threading.Thread(target=follow, args=(holding, wanted), daemon=True).start()


def follow(holding: threading.Event, wanted: Callable[[], tuple[str, ...]]) -> None:
	""" Mutes what the applications `wanted` names record while `holding` is set, for as long as the app runs. """
	while True:
		holding.wait()
		muted = mute(wanted())
		while holding.is_set():
			time.sleep(POLL_S)
		unmute(muted)


def mute(applications: tuple[str, ...]) -> list[int]:
	""" Mutes what these applications record, and gives the streams it muted: one the user muted already stays theirs. """
	if not applications:
		return []
	try:
		recording = msgspec.json.decode(pactl("-f", "json", "list", "source-outputs"), type=list[Recording])
		found = [stream.index for stream in recording if not stream.mute and belongs(stream.properties, applications)]
		for index in found:
			pactl("set-source-output-mute", str(index), "1")
	except (OSError, subprocess.SubprocessError, msgspec.MsgspecError) as error:
		LOG.warning("Could not mute %s: %s", ", ".join(applications), error)
		return []
	return found


def unmute(streams: list[int]) -> None:
	for index in streams:
		try:
			pactl("set-source-output-mute", str(index), "0")
		except (OSError, subprocess.SubprocessError) as error:
			# The call ended meanwhile
			LOG.info("Could not unmute the stream %d: %s", index, error)


def belongs(properties: Mapping[str, str], applications: tuple[str, ...]) -> bool:
	"""
	>>> call = {"application.name": "WEBRTC VoiceEngine", "application.process.binary": "Discord"}
	>>> belongs(call, ("discord",)), belongs(call, ("zoom",)), belongs({}, ("discord",))
	(True, False, False)
	"""
	return any(name.casefold() in properties.get(key, "").casefold() for name in applications for key in NAMES)


def pactl(*arguments: str) -> str:
	return subprocess.run(["pactl", *arguments], capture_output=True, text=True, check=True, timeout=ANSWER_S).stdout

