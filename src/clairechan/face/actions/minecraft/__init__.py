""" The test Minecraft clients of `tools/minecraft`, driven over HTTP: started, joined to a server, played and looked at. """
# Imports
import json
from collections.abc import Mapping

from clairechan.config import Config
from clairechan.face.actions.base import Action, Group, Parameter
from clairechan.face.actions.minecraft import service as minecraft
from clairechan.minecraft_slots import CLIENTS

# Constants
CLIENT: Parameter = Parameter("The test client's number, as minecraft_start gave it.", kind="integer", required=True)
FOLDER: Parameter = Parameter("The folder your session works in, such as D:\\advanced_desktop\\projects\\Switch.", required=True)
PACK: Parameter = Parameter(
	"The resource pack to load instead of the one of the folder's project: a name in the resourcepacks folder of the user's install, "
	"or the full path of a zip or a folder, such as your build's.",
)
OPTIONS: Parameter = Parameter(
	"Lines of options.txt to change for this start only, by name, such as "
	'{"key_key.attack": "key.keyboard.k", "guiScale": "3"}. The sound stays off.', kind="object",
)
PLACE: Parameter = Parameter("Your place in the queue, once your turn has come.", kind="integer")
GROUP: Group = Group("minecraft", "Minecraft test clients")
ACTIONS: list[Action] = [
	Action(
		name="minecraft_start",
		description="Starts a test Minecraft client, a game instance of its own, never the user's, with the options, mods and "
		"resource pack of the user's install in a 1280x720 window, and tells its number, which the other minecraft tools take. "
		"Call it again for more players on your server. Ready once minecraft_state says loading: false. "
		f"Up to {CLIENTS} run at once, for every session, the last ones only while the PC has memory to spare: "
		"with none free, it gives you a place in the queue and what to run to wait for your turn.",
		run=lambda arguments: minecraft.start(
			arguments["folder"] or "", arguments.get("pack") or "", Config.load(), int(arguments.get("place") or "0"),
			option_lines(arguments.get("options") or "{}"),
		),
		parameters={"folder": FOLDER, "pack": PACK, "options": OPTIONS, "place": PLACE},
		threaded=True,
		child=True,
	),
	Action(
		name="minecraft_state",
		description="The test client's screen, and in a world the player's position, rotation, health, gamemode and hotbar, as JSON.",
		run=lambda arguments: minecraft.call(client_number(arguments), "/state"),
		parameters={"client": CLIENT},
		threaded=True,
		child=True,
	),
	Action(
		name="minecraft_connect",
		description="Joins a server with the test client, whose player is ClaireChan followed by its number from 2 on, "
		"so the server needs online-mode=false.",
		run=lambda arguments: minecraft.call(
			client_number(arguments), "/connect", {"address": arguments.get("address") or "localhost"}
		),
		parameters={"client": CLIENT, "address": Parameter("host:port, localhost by default.")},
		threaded=True,
		child=True,
	),
	Action(
		name="minecraft_disconnect",
		description="Leaves the world or server of the test client, back to the title screen.",
		run=lambda arguments: minecraft.call(client_number(arguments), "/disconnect"),
		parameters={"client": CLIENT},
		threaded=True,
		child=True,
	),
	Action(
		name="minecraft_command",
		description="Runs a command as the test client's player. Its feedback arrives in minecraft_chat.",
		run=lambda arguments: minecraft.call(client_number(arguments), "/command", {"command": arguments["command"] or ""}),
		parameters={"client": CLIENT, "command": Parameter("The command, with or without its slash.", required=True)},
		threaded=True,
		child=True,
	),
	Action(
		name="minecraft_chat",
		description="The chat, system and action bar lines the test client received from an index on, and the next index.",
		run=lambda arguments: minecraft.call(client_number(arguments), "/chat", {"after": arguments.get("after") or "0"}),
		parameters={"client": CLIENT, "after": Parameter("Index of the first line, 0 by default.", kind="integer")},
		threaded=True,
		child=True,
	),
	Action(
		name="minecraft_hold",
		description="Presses a key of the test client for some ticks, after one click: a KeyMapping name such as forward, attack, "
		"inventory or key.jei.showRecipe, or a keyboard key such as r, u or space. With a screen open, the key goes to it as the "
		"keyboard does, so minecraft_move first to act on an item under the pointer.",
		run=lambda arguments: minecraft.call(
			client_number(arguments), "/hold", {"key": arguments["key"] or "", "ticks": arguments.get("ticks") or "1"}
		),
		parameters={
			"client": CLIENT,
			"key": Parameter("The key's name, as in the description.", required=True),
			"ticks": Parameter("How long, in ticks of 1/20 s, 1 by default.", kind="integer"),
		},
		threaded=True,
		child=True,
	),
	Action(
		name="minecraft_look",
		description="Turns the test client's player to a rotation.",
		run=lambda arguments: minecraft.call(
			client_number(arguments), "/look", {"yaw": arguments.get("yaw") or "0", "pitch": arguments.get("pitch") or "0"}
		),
		parameters={
			"client": CLIENT,
			"yaw": Parameter("Degrees, 0 south, 90 west.", kind="number"),
			"pitch": Parameter("Degrees, -90 up, 90 down.", kind="number"),
		},
		threaded=True,
		child=True,
	),
	Action(
		name="minecraft_click",
		description="Clicks a pixel of the test client's open screen, in the coordinates of minecraft_screenshot.",
		run=lambda arguments: minecraft.call(
			client_number(arguments), "/click",
			{"x": arguments["x"] or "0", "y": arguments["y"] or "0", "button": arguments.get("button") or "1"},
		),
		parameters={
			"client": CLIENT,
			"x": Parameter("Pixel column.", kind="integer", required=True),
			"y": Parameter("Pixel row.", kind="integer", required=True),
			"button": Parameter("1 left, 2 middle, 3 right, 1 by default.", kind="integer"),
		},
		threaded=True,
		child=True,
	),
	Action(
		name="minecraft_move",
		description="Moves the pointer of the test client to a pixel of its open screen, in the coordinates of "
		"minecraft_screenshot. The next minecraft_hold of a key acts on what lies under it.",
		run=lambda arguments: minecraft.call(
			client_number(arguments), "/move", {"x": arguments["x"] or "0", "y": arguments["y"] or "0"}
		),
		parameters={
			"client": CLIENT,
			"x": Parameter("Pixel column.", kind="integer", required=True),
			"y": Parameter("Pixel row.", kind="integer", required=True),
		},
		threaded=True,
		child=True,
	),
	Action(
		name="minecraft_screenshot",
		description="Shows you what the test client shows, saved into a picture file.",
		run=lambda arguments: minecraft.screenshot(client_number(arguments)),
		parameters={"client": CLIENT},
		threaded=True,
		child=True,
	),
	Action(
		name="minecraft_record_start",
		description=(
			"Films what the test client shows into an MP4 at 8 Mb/s, 16 above 60 fps, until minecraft_record_stop. "
			"It costs no tokens: hand the user the video to show an animation. "
			"While the PC is locked the hidden desktop renders about 15 frames a second, so film only while it is unlocked."
		),
		run=lambda arguments: minecraft.call(client_number(arguments), "/record_start", {"fps": arguments.get("fps") or "60"}),
		parameters={
			"client": CLIENT,
			"fps": Parameter("Frames a second, 60 by default.", kind="integer"),
		},
		threaded=True,
		child=True,
	),
	Action(
		name="minecraft_record_stop",
		description="Stops the recording minecraft_record_start began and tells the path of its MP4, plus a 60 fps copy above 60.",
		run=lambda arguments: minecraft.call(client_number(arguments), "/record_stop"),
		parameters={"client": CLIENT},
		threaded=True,
		child=True,
	),
	Action(
		name="minecraft_quit",
		description="Closes the test client.",
		run=lambda arguments: minecraft.call(client_number(arguments), "/quit"),
		parameters={"client": CLIENT},
		threaded=True,
		child=True,
	),
]


# Functions
def option_lines(options: str) -> dict[str, str]:
	""" The options of a JSON object, their values as options.txt writes them.

	>>> option_lines('{"key_key.attack": "key.keyboard.k", "guiScale": 3, "hideGui": true}')
	{'key_key.attack': 'key.keyboard.k', 'guiScale': '3', 'hideGui': 'true'}
	"""
	return {name: value if isinstance(value, str) else json.dumps(value) for name, value in json.loads(options).items()}


def client_number(arguments: Mapping[str, str | None]) -> int:
	return int(arguments["client"] or "0")

