""" Her name and her face in the volume mixer of the desktop, in place of "Python". """
# Imports
import json
import os
import shlex
import sys
from pathlib import Path

# Constants
LATENCY: float | str = "high" if sys.platform == "win32" else 0.2
""" The sound a stream keeps ahead, in seconds. The 35 ms PortAudio picks on Linux are less than PipeWire takes at a time, up to 43 ms,
which left a hole of silence after each piece. """
TAIL_S: float = 0.0 if sys.platform == "win32" else 0.25
""" The silence played after a sound, as closing a stream on Linux cuts the end of what it still holds. """


# Functions
def name_session(name: str, icon: Path) -> None:
	""" Names this process's sound `name`, after her, with the picture `icon`, before it plays any. """
	if sys.platform == "win32":
		from clairechan.voice import core_audio
		core_audio.name_session(name, icon)
		return
	# PipeWire reads them as the audio library first opens a device
	said = json.dumps({"application.name": name or "Claire", "node.description": name or "Claire", "application.icon-name": str(icon)})
	os.environ["PIPEWIRE_PROPS"] = os.environ["PIPEWIRE_ALSA"] = said
	os.environ["PULSE_PROP"] = f"application.name={shlex.quote(name or 'Claire')}"

