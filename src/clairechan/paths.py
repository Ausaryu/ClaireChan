""" Where the code and her files lie, which every process reads, the hub and the runners included, without loading Qt. """
# Imports
import contextlib
import os
import sys
from pathlib import Path

# Constants
ROOT: Path = Path(__file__).resolve().parents[2]
""" The ClaireChan repository, which the app runs from, or the folder above the package when it is installed as a dependency. """
CLONE: bool = (ROOT / ".git").exists()
""" Whether the app runs from a git clone, which it then updates and where it puts aside a change that broke it. """
APP_DATA: Path = Path(os.environ.get("APPDATA") or Path.home() / ".local" / "share") / "ClaireChan"
""" Her files: `%APPDATA%\\ClaireChan` on Windows, `~/.local/share/ClaireChan` on the server. """
LOG_FILE: Path = APP_DATA / "clairechan.log"
CRASH_FILE: Path = APP_DATA / "crash.log"
""" Where a crash in native code writes the stack of each thread, which `LOG_FILE` cannot catch. """
MEETING_STATE: Path = APP_DATA / "meeting.json"
""" There while the core transcribes a meeting of the PC. """
CAPTURES: Path = APP_DATA / "captures"
""" Where she draws the windows she looks at, a folder the session reads without asking. """
FORUM_PROMPT: Path = APP_DATA / "discord" / "forum_prompt.txt"
""" What the user adds to what the conversations of the Discord posts are told. """


# Functions
def user_variable(name: str) -> str:
	""" An environment variable of the user as the Windows registry has it now, empty when it has none or on another system.

	The launcher started before `setx` set it passes its own environment to every app it starts again, without that variable.
	"""
	if sys.platform == "win32":
		import winreg

		with contextlib.suppress(OSError), winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
			return str(winreg.QueryValueEx(key, name)[0])
	return ""


def expanded(_kind: type, value: str) -> Path:
	""" The `dec_hook` of msgspec for a `Path` of a TOML file: `~` is the user's folder.

	>>> expanded(Path, "~/accounts") == Path.home() / "accounts"
	True
	"""
	return Path(value).expanduser()

