""" Plays `claude --remote-control` in a real pseudo-terminal for the tests: shows the address of the session,
then a prompt box, over which it echoes each line typed into it. """
# Imports
import msvcrt


# Functions
def main() -> None:
	print("Remote Control active https://claude.ai/code/session_01Real", flush=True)
	typed = ""
	while True:
		print(f"\x1b[3H{chr(0x2500) * 9}\n\x1b[K> {typed}", end="", flush=True)
		match msvcrt.getwch():
			case "\r":
				print(f"\x1b[2HTyped: {typed}", end="")
				typed = ""
			case "\x15":
				typed = ""
			case key:
				typed += key


if __name__ == "__main__":
	main()

