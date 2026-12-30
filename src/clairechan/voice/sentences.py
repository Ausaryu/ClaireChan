""" The text of a recorded sentence, in the language that those before it make likely. """
# Imports
from collections import Counter
from collections.abc import Iterable

from clairechan.voice.audio import Audio, Whisper

# Constants
RECENT_LINES: int = 20
""" Lines whose languages outweigh Whisper's doubts on a short word, few enough for a meeting to change language. """


# Functions
def written(whisper: Whisper, audio: Audio, recent: Iterable[str], *, skip_silence: bool = False) -> tuple[str, str]:
	""" What Whisper hears in the sentence, empty for nothing, and its language.

	Args:
		recent: The languages of the last lines.
		skip_silence: Whether its silences are left out before Whisper makes words of them, for a sound cut without Silero VAD.
	"""
	_, _, likely = whisper.detect_language(audio)
	spoken = Counter(recent)
	language, _ = max(likely, key=lambda guess: guess[1] * (1 + spoken[guess[0]]))
	segments, _ = whisper.transcribe(
		audio, language=language, beam_size=1, condition_on_previous_text=False, vad_filter=skip_silence,
	)
	return " ".join(segment.text.strip() for segment in segments), language

