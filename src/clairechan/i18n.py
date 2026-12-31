""" The language of her own lines: French when the user last spoke French to her, English otherwise. """
# Imports
import locale

# Constants
heard: str = "en"
""" Whisper's code of the language of the last sentence meant for her, set from the microphone's thread. """


def read_english_dates() -> None:
	""" Has dates read and written with the English names Claude Code gives them, "Jan" or "pm": on Linux, Qt sets the language of
	the desktop for the whole process as its application starts. """
	locale.setlocale(locale.LC_TIME, "C")


def tr(english: str, french: str) -> str:
	""" Her line in the language the user speaks.

	>>> tr("Yes?", "Oui ?")
	'Yes?'
	"""
	return french if heard == "fr" else english

