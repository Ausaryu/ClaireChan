""" Her name and her face in the volume mixer of the desktop, in place of "Python". """
# Imports
import json
import os
import shlex
import sys
from pathlib import Path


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

