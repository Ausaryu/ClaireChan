""" Other applications: launched, and their windows read, looked at, pressed and filled without the mouse.

Discord is read through the accessibility tree, never through its API with the account's token, which Discord forbids to automate.
"""
# Imports
import sys

from clairechan.face.actions.base import Action, Group, Parameter
from clairechan.face.actions.desktop import programs

if sys.platform == "win32":
	from clairechan.face.actions.desktop import service as desktop
else:
	from clairechan.face.actions.desktop import accessibility as desktop

# Constants
WINDOW: Parameter = Parameter(
	"Its program's file name, such as firefox.exe, for its frontmost window, or its id from list_windows.", required=True,
)
ELEMENT: Parameter = Parameter("Its number, which it keeps while its text stays the same.", kind="integer", required=True)
GROUP: Group = Group("desktop", "Programs and windows", remote=True)
ACTIONS: list[Action] = [
	Action(
		name="launch_program",
		description="Opens a program installed on the computer, found by part of its name as the Start menu shows it.",
		run=lambda arguments: programs.launch(arguments["name"] or ""),
		parameters={"name": Parameter("Part of the program's name, such as Spotify or Discord.", required=True)},
	),
	Action(
		name="list_windows",
		description="Lists the open windows of the applications the user lets you use, by the id read_window takes. "
		"Needed only to pick a window other than the frontmost one of its program.",
		run=lambda _: desktop.list_windows(),
	),
	Action(
		name="read_window",
		description="Lists what a window shows, as numbered elements with their type, name and value, without disturbing the user. "
		"Cheaper than look_window, so read first.",
		run=lambda arguments: desktop.read_window(arguments["window"] or ""),
		parameters={"window": WINDOW},
		threaded=True,
	),
	Action(
		name="press",
		description="Presses a button, link, tab or check box of a window, without a mouse, and lists what it changed there, "
		"so do not read the window again. "
		"The user is asked by itself when they must be, so call it without asking them first.",
		run=lambda arguments: desktop.press(arguments["element"] or ""),
		parameters={"element": ELEMENT},
		threaded=True,
	),
	Action(
		name="fill",
		description="Writes text into a field of a window, in place of what it holds, without a keyboard, and lists what it changed. "
		"The user is asked as for press.",
		run=lambda arguments: desktop.fill(arguments["element"] or "", arguments["text"] or ""),
		parameters={"element": ELEMENT, "text": Parameter("What to write.", required=True)},
		threaded=True,
	),
]
if sys.platform == "win32":
	# Wayland draws a window for no other program, and AT-SPI scrolls no page
	ACTIONS.extend([
		Action(
			name="look_window",
			description="Shows you a window as a picture, even behind others, when read_window does not tell enough.",
			run=lambda arguments: desktop.look_window(arguments["window"] or ""),
			parameters={"window": WINDOW},
			threaded=True,
		),
		Action(
			name="read_element",
			description="The whole text of an element, such as a field, which read_window cuts at 200 letters.",
			run=lambda arguments: desktop.read_element(arguments["element"] or ""),
			parameters={"element": ELEMENT},
			threaded=True,
		),
		Action(
			name="scroll",
			description="Scrolls a page by most of the window's height and lists what that shows, "
			"as read_window only lists what is on screen.",
			run=lambda arguments: desktop.scroll(arguments["element"] or "", arguments["direction"] or ""),
			parameters={
				"element": Parameter(
					"The number of an element in the column to scroll: its last one listed to go down, its first one to go up.",
					kind="integer", required=True,
				),
				"direction": Parameter("Where to go.", choices=("down", "up"), required=True),
			},
			threaded=True,
		),
		Action(
			name="open_page",
			description="Opens a web address in a new tab of the user's Firefox, and lists the page as read_window does. "
			"The user is asked as for press.",
			run=lambda arguments: desktop.open_page(arguments["address"] or ""),
			parameters={"address": Parameter("The whole address, starting with https://.", required=True)},
			threaded=True,
		),
	])

