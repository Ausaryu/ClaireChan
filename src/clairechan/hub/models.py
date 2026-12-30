""" The speech models the hub runs, fetched the first time each is used. """
# Imports
import logging
import tarfile
import urllib.request
from pathlib import Path

import sherpa_onnx

from clairechan.paths import APP_DATA

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.hub")
RELEASES: str = "https://github.com/k2-fsa/sherpa-onnx/releases/download"
VAD_MODEL: Path = APP_DATA / "dictation" / "silero_vad.onnx"
""" Silero VAD (MIT, 0.6 MB), which tells whether a stretch of sound holds a voice. """


# Functions
def fetched(release: str, folder: Path) -> Path:
	""" The folder of a model, unpacked from the archive of its name in that release of sherpa-onnx when it is missing. """
	if folder.is_dir():
		return folder
	LOG.info("Downloading the model %s", folder)
	partial = folder.with_name(f"{folder.name}.part")
	url = f"{RELEASES}/{release}/{folder.name}.tar.bz2"
	with urllib.request.urlopen(url) as response, tarfile.open(fileobj=response, mode="r|bz2") as archive:
		archive.extractall(partial, filter="data")
	(partial / folder.name).rename(folder)
	partial.rmdir()
	return folder


def voice_detector(kept_s: float, pause_s: float = 0.5, longest_s: float = 20.0) -> sherpa_onnx.VoiceActivityDetector:
	""" Cuts 16 kHz sound into the stretches that hold a voice, each ended by a silence of `pause_s`, keeping `kept_s` of it. """
	if not VAD_MODEL.exists():
		VAD_MODEL.parent.mkdir(parents=True, exist_ok=True)
		partial = VAD_MODEL.with_suffix(".part")
		urllib.request.urlretrieve(f"{RELEASES}/asr-models/{VAD_MODEL.name}", partial)
		partial.rename(VAD_MODEL)

	config = sherpa_onnx.VadModelConfig()
	# Under its default of 0.5, so that a quiet voice is kept
	config.silero_vad.model, config.silero_vad.threshold = str(VAD_MODEL), 0.3
	config.silero_vad.min_silence_duration, config.silero_vad.max_speech_duration = pause_s, longest_s
	return sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=kept_s)

