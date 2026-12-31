""" The transcriber of a voice channel with a fake Whisper, which writes how long each sentence is, or fails with `fail` first. """
# Imports
import sys
from collections.abc import Sequence
from types import SimpleNamespace

import numpy as np
import pytest

from clairechan.voice import transcriber


# Classes
class Whisper:
	def detect_language(self, _audio: Sequence[float]) -> tuple[str, float, list[tuple[str, float]]]:
		return "en", 1.0, [("en", 1.0)]

	def transcribe(self, audio: Sequence[float], **_options: object) -> tuple[list[SimpleNamespace], None]:
		if sys.argv[0] == "fail":
			raise RuntimeError("CUDA out of memory")
		return [SimpleNamespace(text=f"{len(audio) / 16000:.1f} s at {np.max(audio):.2f}")], None


# Functions
def load_whisper(_cpu_threads: int) -> Whisper:
	return Whisper()


if __name__ == "__main__":
	sys.argv = sys.argv[1:] if sys.argv[1] == "fail" else sys.argv
	with pytest.MonkeyPatch.context() as patch:
		patch.setattr(transcriber, "load_whisper", load_whisper)
		transcriber.main()

