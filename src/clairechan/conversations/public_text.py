""" What a text loses before strangers may read it: secrets, and what names this computer and its account. """
# Imports
import re
from pathlib import Path

from clairechan.conversations.permission import mask_text

# Constants
LEFT_OUT: str = "[...]"
PATH: re.Pattern[str] = re.compile(
	r"(?<![\w/\\])(?:"
	# A folder may hold spaces, and the last part ends at the first one
	r"(?:[A-Za-z]:|\\\\[\w.$-]+)(?:\\{1,2}[^\\/:*?\"<>|\r\n`]+(?=\\))*\\{1,2}[^\\\s:*?\"<>|`)\]]*"
	r"|[A-Za-z]:/[^\s:*?\"<>|`)\]]*"
	r"|/(?:mnt/[a-z]|[a-z]|home|root|Users)/[^\s:*?\"<>|`)\]]*"
	r")",
)
""" A whole path of this computer, as Windows, Git Bash and WSL write it. """
ACCOUNT: str = Path.home().name


# Functions
def public(text: str, given: str = "") -> str:
	""" The text without what looks like a secret, nor the name of the account of this computer. A path leaves its file's name alone.
	What stands in `given`, which its readers wrote, stays.

	>>> public("See C:\\\\Users\\\\Ada Lovelace\\\\My shop\\\\cart.py and /c/Users/ada/a.txt, or D:/x/y.md.")
	'See cart.py and a.txt, or y.md.'
	>>> public("https://example.com/c/d and a/b/c or C:\\\\")
	'https://example.com/c/d and a/b/c or [...]'
	>>> public("Yes, D:/x/y.md", "Look at D:/x/y.md")
	'Yes, D:/x/y.md'
	"""
	def named(found: re.Match[str]) -> str:
		path = found[0]
		if path.rstrip(".,;") in given:
			return path
		parts = [part for part in re.split(r"[\\/]", path) if part]
		return parts[-1] if len(parts) > 1 else LEFT_OUT

	text = PATH.sub(named, mask_text(text))
	return text if ACCOUNT in given else re.sub(rf"(?<!\w){re.escape(ACCOUNT)}(?!\w)", LEFT_OUT, text, flags=re.IGNORECASE)

