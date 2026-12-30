""" The test Minecraft clients of tools/minecraft, game instances of their own, each driven through the HTTP bridge its mod opens.

On close, the JVM exits on a native crash (0xC0000005) after "Stopping!", which does no harm to a test client.
"""
# Imports
import json
import shutil
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from collections.abc import Mapping
from pathlib import Path

import stouputils as stp
from stouputils.typing import JsonDict

from clairechan import hidden_desktop, minecraft_slots
from clairechan.config import Config
from clairechan.face.actions.report import Answer, Picture
from clairechan.i18n import tr
from clairechan.paths import ROOT

# Constants
BRIDGE_PORT: int = 47620
""" Client n's bridge listens on BRIDGE_PORT + n, the `clairechan.bridge.port` its run of build.gradle sets. """
CLIENT: Path = ROOT / "tools" / "minecraft"
""" The Gradle project of the bridge mod, whose runClient tasks start the test clients. """
MODS: tuple[str, ...] = (
	"sodium-*.jar",
	"iris-*.jar",
	"continuity-*.jar",
	"entityculling-*.jar",
	"ImmediatelyFast-*.jar",
	"lithium-*.jar",
	"ferritecore-*.jar",
	"skinlayers3d-*.jar",
)
""" The mods of the user's install that the test clients load, each by the glob of its jar: the libraries they need are inside. """
OVERRIDES: dict[str, str] = {
	"overrideWidth": "1280",
	"overrideHeight": "720",
	"chatLinksPrompt": "false",
	"realmsNotifications": "false",
	"maxFps": "30",
	"enableVsync": "false",
}
""" What a test client changes in the user's options: a 1280x720 window, no prompt about links or Realms, and 30 frames
a second, enough for a game nobody watches: a recording lifts that limit while it runs. """
MUTED: dict[str, str] = {"soundCategory_master": "0.0"}
""" The option no session may change: the user would hear a client they cannot see. """
CHUNK_BUILDERS: int = 2
""" How many threads of Sodium build the terrain of a test client: each reserves some 60 MB for itself. """
WAIT: str = f'"{Path(sys.executable).with_name("python.exe")}" -m clairechan.minecraft_slots'
""" What ends once the turn of the place that follows it has come. """
STARTING: threading.Lock = threading.Lock()
""" Held while a client is chosen and started, so that two sessions starting at once get different ones. """


# Functions
def start(folder: str, pack: str, settings: Config, place: int = 0, options: Mapping[str, str] | None = None) -> str:
	""" Starts the first free test client at idle priority on a hidden desktop, with the install's options, mods and packs,
	or tells how to wait for one.

	`pack` is the resource pack to load, a name in the install or a full path, and the one `settings` gives the project folder
	`folder` when empty. `place` is the caller's place in the queue, 0 for a session that has not waited.
	`options` are the lines of options.txt this start changes.
	"""
	install = Path(settings.minecraft_install)
	if not settings.minecraft_install or not install.is_dir():
		return tr(
			"Set minecraft_install in config.toml to your Minecraft folder, whose options and mods the test clients copy.",
			"Renseigne minecraft_install (config.toml) avec ton dossier Minecraft : options et mods en sont copiés.",
		)
	pack = pack or settings.minecraft_packs.get(Path(folder).name, "")
	if pack and not (install / "resourcepacks" / pack).exists():
		return tr(
			f"No resource pack {pack} in {install / 'resourcepacks'}.",
			f"Aucun pack {pack} dans {install / 'resourcepacks'}.",
		)

	with STARTING:
		place = place or minecraft_slots.join_queue()
		before = minecraft_slots.ahead(place)
		client = minecraft_slots.free_client()
		if before or client is None:
			minecraft_slots.keep(place)
			return tr(
				"No test client is free, or the PC lacks the memory for one more. "
				f"Your place in the queue is {place}, with {before} ahead. "
				f"Run this with your shell, in the background, and go on with other work: {WAIT} {place}. "
				f"It ends when your turn comes: then call minecraft_start again with place {place}. "
				"Meanwhile, quit the clients you no longer use.",
				f"Aucun client de test n'est libre, ou la mémoire manque pour un de plus. Ta place dans la file est {place}, "
				f"avec {before} devant. Lance ceci dans ton shell, en arrière-plan, et avance sur le reste : {WAIT} {place}. "
				f"Cela finit quand vient ton tour : rappelle alors minecraft_start avec place {place}. "
				"D'ici là, ferme les clients dont tu ne te sers plus.",
			)

		minecraft_slots.leave_queue(place)
		game = CLIENT / ("run" if client == 1 else f"run{client}")
		prepare(game, install, pack, options or {})
		minecraft_slots.take(client, hidden_desktop.run(command("runClient" if client == 1 else f"runClient{client}"), str(game)))
	return tr(
		f"Test client {client} is starting: pass client {client} to the other minecraft tools. "
		"Ready once its state says loading: false.",
		f"Le client de test {client} démarre : passe client {client} aux autres outils minecraft. "
		"Prêt quand son état dit loading: false.",
	)


def command(task: str) -> str:
	""" What starts a client: the command Gradle wrote for its `task`, or Gradle itself, which writes it again,
	when the mod or its build changed since. """
	written = CLIENT / "build" / "commands" / f"{task}.json"
	sources = [CLIENT / "build.gradle", CLIENT / "gradle.properties", *(CLIENT / "src").rglob("*")]
	if written.exists() and written.stat().st_mtime > max(source.stat().st_mtime for source in sources):
		return subprocess.list2cmdline(json.loads(written.read_text(encoding="utf-8")))
	# A daemon started from the user's desktop would open the game there, outside the idle job.
	return f'"{CLIENT}\\gradlew.bat" -p "{CLIENT}" writeCommands {task} --no-daemon --console=plain'


def prepare(game: Path, install: Path, pack: str, options: Mapping[str, str]) -> None:
	""" Refreshes the game folder of a test client from the install, so its options, mods and packs match it at each start. """
	shutil.rmtree(game / "mods", ignore_errors=True)
	(game / "mods").mkdir(parents=True)
	jars = [*(CLIENT / "mods").glob("*.jar"), *(jar for glob in MODS for jar in (install / "mods").glob(glob))]
	for jar in jars:
		shutil.copy2(jar, game / "mods" / jar.name)

	shutil.copytree(install / "config", game / "config", dirs_exist_ok=True)
	sodium = game / "config" / "sodium-options.json"
	if sodium.exists():
		settings = json.loads(sodium.read_text(encoding="utf-8"))
		settings["performance"]["chunk_builder_threads"] = CHUNK_BUILDERS
		stp.json_dump(settings, sodium)

	shutil.copy2(install / "servers.dat", game / "servers.dat")
	(game / "resourcepacks").mkdir(exist_ok=True)
	# A full path takes the place of the install's folder
	source = install / "resourcepacks" / pack
	loaded = game / "resourcepacks" / source.name
	already_there = loaded.exists() and source.samefile(loaded)
	if pack and not already_there:
		if source.is_dir():
			shutil.rmtree(loaded, ignore_errors=True)
			shutil.copytree(source, loaded)
		else:
			shutil.copy2(source, loaded)
	write_options(install / "options.txt", game / "options.txt", source.name if pack else "", options)


def write_options(source: Path, target: Path, pack: str, options: Mapping[str, str]) -> None:
	""" Copies the install's options with the test overrides, then `options`, and loads `pack` in place of any other file pack. """
	settings = dict(line.split(":", 1) for line in source.read_text(encoding="utf-8").splitlines() if ":" in line)
	packs: list[str] = [name for name in json.loads(settings["resourcePacks"]) if not name.startswith("file/")]
	file_packs = [f"file/{pack}"] if pack else []
	settings |= {**OVERRIDES, **options, **MUTED}
	settings["resourcePacks"] = json.dumps([*packs, *file_packs], separators=(",", ":"))
	target.write_text("".join(f"{key}:{value}\n" for key, value in settings.items()), encoding="utf-8")


def screenshot(client: int) -> Answer:
	""" What the test client shows, which the bridge saves into a picture file. """
	answer = call(client, "/screenshot")
	path = json.loads(answer).get("path") if answer.startswith("{") else None
	return Picture(said=answer, path=Path(path)) if path else answer


def call(client: int, route: str, body: JsonDict | None = None) -> str:
	""" The bridge's JSON answer to a route, or why the client cannot answer. """
	url = f"http://127.0.0.1:{BRIDGE_PORT + client}{route}"
	request = urllib.request.Request(url, data=json.dumps(body or {}).encode(), method="POST")
	try:
		with urllib.request.urlopen(request, timeout=15) as response:
			return response.read().decode()
	except (urllib.error.URLError, TimeoutError):
		return tr(
			f"Test client {client} is not running: start one with minecraft_start.",
			f"Le client de test {client} ne tourne pas : lance-en un avec minecraft_start.",
		)

