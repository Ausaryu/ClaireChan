""" A line read as it is written by a Japanese voice, whose engine only knows Japanese: each sound becomes the kana nearest to it,
so that she says French or English words themselves, with her accent.

espeak-ng tells the sounds, from the library most Linux desktops have for their screen reader. Without it such a line is not said.
"""
# ruff: noqa: RUF001, RUF002 # the phonetic alphabet and the kana, which look like other letters
# Imports
import ctypes
import logging
import re
import threading
from ctypes.util import find_library
from functools import cache

from clairechan import i18n

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
VOICES: dict[str, str] = {"fr": "fr", "en": "en-us"}
""" The voice of espeak-ng for each language her lines are in. """
FRENCH: re.Pattern[str] = re.compile(
	r"[àâçèéêëîïôùûœ]|\b(?:le|la|les|des|du|un|une|et|est|je|tu|il|elle|pas|que|qui|pour|dans|sur|oui)\b", re.IGNORECASE,
)
ENGLISH: re.Pattern[str] = re.compile(r"\b(?:the|a|an|and|is|are|was|it|i|you|he|she|not|that|this|for|in|to|of|yes)\b", re.IGNORECASE)
NO_PLAYBACK: int = 2
UTF8: int = 1
IPA: int = 2
LOCK: threading.Lock = threading.Lock()
""" The library keeps one voice for the whole process. """
VOWELS: dict[str, int] = {
	**dict.fromkeys("aɑɐʌæ", 0), **dict.fromkeys("iɪᵻ", 1), **dict.fromkeys("uʊyøœəɚɜ", 2),
	**dict.fromkeys("eɛ", 3), **dict.fromkeys("oɔ", 4),
}
""" The column of each vowel in `ROWS`: a, i, u, e, o. """
ROWS: dict[str, str] = {
	"": "ア イ ウ エ オ -",
	"p": "パ ピ プ ペ ポ プ", "b": "バ ビ ブ ベ ボ ブ", "t": "タ ティ トゥ テ ト ト", "d": "ダ ディ ドゥ デ ド ド",
	"k": "カ キ ク ケ コ ク", "g": "ガ ギ グ ゲ ゴ グ", "f": "ファ フィ フ フェ フォ フ", "v": "ヴァ ヴィ ヴ ヴェ ヴォ ヴ",
	"s": "サ スィ ス セ ソ ス", "z": "ザ ズィ ズ ゼ ゾ ズ", "ʃ": "シャ シ シュ シェ ショ シュ", "ʒ": "ジャ ジ ジュ ジェ ジョ ジュ",
	"m": "マ ミ ム メ モ ム", "n": "ナ ニ ヌ ネ ノ ヌ", "ɲ": "ニャ ニ ニュ ニェ ニョ ニュ", "ŋ": "ンガ ンギ ング ンゲ ンゴ ング",
	"l": "ラ リ ル レ ロ ル", "j": "ヤ イ ユ イェ ヨ イユ", "w": "ワ ウィ ウ ウェ ウォ ウ",
	"ɥ": "ユア ユイ ユ ユエ ユオ ユ", "h": "ハ ヒ フ ヘ ホ フ",
}
""" The kana of each consonant before each vowel, then alone. """
SAME: dict[str, str] = {
	**dict.fromkeys("ʁrɹɾɫʀ", "l"), "ɡ": "g", "x": "h", "θ": "s", "ð": "z", "c": "k",
}
""" The consonants Japanese does not tell from another. """
PALATAL: dict[str, str] = {
	"p": "ピュ", "b": "ビュ", "t": "テュ", "d": "デュ", "k": "キュ", "g": "ギュ", "f": "フュ", "v": "ヴュ", "s": "シュ", "z": "ジュ",
	"ʃ": "シュ", "ʒ": "ジュ", "m": "ミュ", "n": "ニュ", "ɲ": "ニュ", "l": "リュ", "h": "ヒュ", "": "ユ",
}
""" A consonant before the French "u". """
GLIDE: re.Pattern[str] = re.compile("(?<=[ィイキギシジニヒビピミリ])イェ")
""" A "ye" after an "i", which already glides into it, as in "modifié". """
NASAL: str = "\u0303"
LONG: str = "ː"
LAST_SOUND: dict[str, str] = {"tʃ": "ʧ", "dʒ": "ʒ", "ʤ": "ʒ"}
NOISE: re.Pattern[str] = re.compile(r"```.*?```|https?://\S+|[*_`#>|~]+", re.DOTALL)
LINK: re.Pattern[str] = re.compile(r"\[([^\]]*)\]\([^)]*\)")
PIECE: re.Pattern[str] = re.compile(r"(.+?)([.!?\u2026]+(?=\s|$)|[,;:]+(?=\s|$)|\n+|$)", re.DOTALL)
STOPS: dict[str, str] = {"!": "!", "?": "?", ".": "。", "\u2026": "。", "\n": "。", ",": "、", ";": "、", ":": "、"}


# Functions
def reading(text: str) -> str:
	""" The text in kana, sounding as it does in its own language, empty when nothing tells its sounds. """
	library = espeak()
	if library is None:
		return ""
	plain = NOISE.sub(" ", LINK.sub(r"\1", text))
	said: list[str] = []
	with LOCK:
		library.espeak_SetVoiceByName(VOICES[language_of(text)].encode())
		for words, stop in PIECE.findall(plain):
			if sound := kana(sounds(library, words)):
				said.append(sound + STOPS.get(stop[:1], "。"))
	return "".join(said)


def language_of(text: str) -> str:
	""" The language a line is in, French or English, the two she speaks: by its words, else the one the user last spoke.

	>>> language_of("Les tests sont passés."), language_of("All the tests of the app are green.")
	('fr', 'en')
	"""
	french, english = len(FRENCH.findall(text)), len(ENGLISH.findall(text))
	if french == english:
		return "fr" if i18n.heard == "fr" else "en"
	return "fr" if french > english else "en"


@cache
def espeak() -> ctypes.CDLL | None:
	if not (name := find_library("espeak-ng")):
		LOG.warning("Nothing tells her how lines sound as written: install espeak-ng, or have her say them in Japanese")
		return None
	library = ctypes.CDLL(name)
	library.espeak_TextToPhonemes.restype = ctypes.c_char_p
	if library.espeak_Initialize(NO_PLAYBACK, 0, None, 0) < 0:
		LOG.warning("espeak-ng has no voices: she cannot say lines as they are written")
		return None
	return library


def sounds(library: ctypes.CDLL, words: str) -> str:
	""" The words in the phonetic alphabet, as the library reads them clause by clause. """
	left = ctypes.c_char_p(words.strip().encode())
	heard: list[str] = []
	while left.value:
		heard.append(library.espeak_TextToPhonemes(ctypes.byref(left), UTF8, IPA).decode())
	return " ".join(heard)


def kana(phonetic: str) -> str:
	""" Sounds of the phonetic alphabet, as the kana nearest to them.

	>>> kana("bɔ̃ʒˈuʁ"), kana("ʒə- syˌi klˈɛʁ"), kana("fʁɑ̃sˈɛ"), kana("mwˈa"), kana("modifjˈe")
	('ボンジュル', 'ジュシュイクレル', 'フランセ', 'モワ', 'モディフィエ')
	"""
	for pair, single in LAST_SOUND.items():
		phonetic = phonetic.replace(pair, single)
	said: list[str] = []
	before = ""
	""" The consonant waiting for its vowel. """
	for sound in re.sub(r"\([a-z-]+\)|[ˈˌ\-\s]", "", phonetic):
		sound = SAME.get(sound, sound)
		if sound == NASAL:
			said.append("ン")
		elif sound == LONG:
			said.append("ー")
		elif sound == "y":
			said.append(PALATAL.get(before, ROWS.get(before, ROWS[""]).split()[2]))
			before = ""
		elif sound in VOWELS:
			said.append(ROWS[before].split()[VOWELS[sound]])
			before = ""
		elif sound in ROWS:
			said.append(alone(before, sound))
			before = sound
	return GLIDE.sub("エ", "".join(said) + alone(before, ""))


def alone(consonant: str, following: str) -> str:
	""" A consonant no vowel follows, but the consonant `following` or nothing.

	>>> alone("m", "w"), alone("f", "j"), alone("n", "t"), alone("t", ""), alone("", "t")
	('モ', 'フィ', 'ン', 'ト', '')
	"""
	if not consonant:
		return ""
	row = ROWS[consonant].split()
	if following in ("w", "j"):
		return row[4 if following == "w" else 1]
	if consonant == "n" and following:
		return "ン"
	return row[5]

