""" Transcribes the sentences of a recorded voice channel, run with `python -m` on the folder of its session.

A process of its own runs at a low priority, and gives its memory back at its end. It ends once the recording did and no sound is left,
or at once when its input closes, her face being gone: the next one goes on with the sounds left.
"""
# Imports
import logging
import os
import sys
import threading
import time
import wave
from collections import deque
from pathlib import Path

import numpy as np
import stouputils as stp

from clairechan.voice import voice_channel
from clairechan.voice.audio import Audio, load_whisper
from clairechan.voice.sentences import RECENT_LINES, written

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
CPU_THREADS: int = 2
""" The cores Whisper takes at most without an NVIDIA GPU. """
POLL_S: float = 2.0
""" How long between two looks at the folder. """


# Functions
def main() -> None:
	logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
	threading.Thread(target=stop_with_the_face, daemon=True).start()
	transcribe(Path(sys.argv[1]))


def stop_with_the_face() -> None:
	# Not `sys.stdin`, whose lock a thread still reading makes the interpreter crash on as it ends
	os.read(0, 1)
	os._exit(1)


def transcribe(folder: Path) -> None:
	""" Replaces each sound of the folder with its text, until none is left once the recording ended. """
	languages: deque[str] = deque(maxlen=RECENT_LINES)
	while True:
		ended = voice_channel.load(folder).ended_at > 0
		try:
			for path in sorted(folder.glob("*.wav")):
				text, language = written(load_whisper(CPU_THREADS), sound(path), languages, skip_silence=True)
				if text:
					languages.append(language)
					with stp.super_open(path.with_suffix(".txt"), "w") as file:
						file.write(text)
				path.unlink()
		# Such as a game that fills the memory of the GPU: the sound stays, and is tried again
		except Exception:
			if ended:
				raise
			LOG.exception("A sentence is left for later")
		if ended:
			return
		time.sleep(POLL_S)


def sound(path: Path) -> Audio:
	with wave.open(str(path), "rb") as file:
		return np.frombuffer(file.readframes(file.getnframes()), dtype=np.int16).astype(np.float32) / np.float32(32768)


if __name__ == "__main__":
	main()

