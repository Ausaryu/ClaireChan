""" The test Minecraft clients: their bridge answers the tools, and each starts from the user's install with its project's pack. """
# Imports
import json
import os
import subprocess
import sys
import threading
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import override

import psutil
import pytest
from stouputils.typing import JsonDict
from waiting import eventually

from clairechan import hidden_desktop, minecraft_slots
from clairechan.config import Config
from clairechan.face.actions import find
from clairechan.face.actions.minecraft import service as minecraft


# Functions
@pytest.fixture
def minecraft_install(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
	""" A Minecraft install with a mod, a pack and options, beside test clients that start nothing and answer nothing. """
	install = tmp_path / "install"
	(install / "mods").mkdir(parents=True)
	(install / "mods" / "sodium-fabric.jar").touch()
	(install / "mods" / "axiom.jar").touch()
	(install / "config").mkdir()
	sodium = {"quality": {"hidden_fluid_culling": True}, "performance": {"chunk_builder_threads": 12, "use_fog_occlusion": True}}
	(install / "config" / "sodium-options.json").write_text(json.dumps(sodium), encoding="utf-8")
	(install / "servers.dat").touch()
	(install / "resourcepacks").mkdir()
	(install / "resourcepacks" / "switch_pack.zip").touch()
	(install / "options.txt").write_text('guiScale:2\noverrideWidth:0\nresourcePacks:["vanilla","file/old.zip"]\n', encoding="utf-8")
	(tmp_path / "client" / "mods").mkdir(parents=True)
	(tmp_path / "client" / "mods" / "jei.jar").touch()

	def no_launch(command: str, cwd: str) -> psutil.Process:
		return psutil.Process()

	monkeypatch.setattr(hidden_desktop, "run", no_launch)
	monkeypatch.setattr(minecraft, "CLIENT", tmp_path / "client")
	monkeypatch.setattr(minecraft_slots, "SLOTS", tmp_path / "slots")
	return install


def leave_free(monkeypatch: pytest.MonkeyPatch, gigabytes: int) -> None:
	""" Has the PC tell that much memory left. """
	def memory() -> SimpleNamespace:
		return SimpleNamespace(available=gigabytes << 30)
	monkeypatch.setattr(psutil, "virtual_memory", memory)


def test_a_minecraft_tool_relays_the_bridge_answer_and_says_when_the_client_is_off(monkeypatch: pytest.MonkeyPatch) -> None:
	received: list[JsonDict] = []
	class Bridge(BaseHTTPRequestHandler):
		def do_POST(self) -> None:
			received.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
			self.send_response(200)
			self.end_headers()
			self.wfile.write(b'{"ok":true}')

		@override
		def log_message(self, format: str, *args: object) -> None:
			pass

	server = HTTPServer(("127.0.0.1", 0), Bridge)
	threading.Thread(target=server.handle_request, daemon=True).start()
	monkeypatch.setattr(minecraft, "BRIDGE_PORT", server.server_port - 2)
	assert find("minecraft_hold").run({"client": "2", "key": "use"}) == '{"ok":true}'
	assert received == [{"key": "use", "ticks": "1"}]

	server.server_close()
	assert find("minecraft_state").run({"client": "2"}) == "Test client 2 is not running: start one with minecraft_start."


def test_two_sessions_starting_a_minecraft_client_at_once_get_different_ones(
	tmp_path: Path, minecraft_install: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	commands: list[str] = []
	def launch(command: str, cwd: str) -> psutil.Process:
		commands.append(command)
		return psutil.Process()
	monkeypatch.setattr(hidden_desktop, "run", launch)
	settings = replace(Config.load(user=False), minecraft_install=str(minecraft_install))

	# Gradle wrote the command of the first client, that of the second before its mod changed, and none for the third
	(tmp_path / "client" / "src").mkdir()
	(tmp_path / "client" / "build" / "commands").mkdir(parents=True)
	for at, name in enumerate((
		"build.gradle", "gradle.properties", "build/commands/runClient2.json", "src/Bridge.java", "build/commands/runClient.json",
	), 1):
		(tmp_path / "client" / name).write_text('["java", "Main", "--username", "ClaireChan"]', encoding="utf-8")
		os.utime(tmp_path / "client" / name, (at, at))

	for _ in range(3):
		minecraft.start(str(tmp_path), "", settings)
	assert commands[0] == "java Main --username ClaireChan"
	assert [command.split()[3:5] for command in commands[1:]] == [["writeCommands", "runClient2"], ["writeCommands", "runClient3"]]
	run3 = tmp_path / "client" / "run3"
	assert "overrideWidth:1280" in (run3 / "options.txt").read_text(encoding="utf-8").splitlines()
	assert sorted(jar.name for jar in (run3 / "mods").iterdir()) == ["jei.jar", "sodium-fabric.jar"]
	assert json.loads((run3 / "config" / "sodium-options.json").read_text(encoding="utf-8")) == {
		"quality": {"hidden_fluid_culling": True}, "performance": {"chunk_builder_threads": 2, "use_fog_occlusion": True},
	}


def test_a_session_waits_its_turn_for_a_client_the_memory_has_no_room_for(
	tmp_path: Path, minecraft_install: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
	settings = replace(Config.load(user=False), minecraft_install=str(minecraft_install))
	monkeypatch.setattr(minecraft_slots, "POLL_S", 0.01)
	# The process of the tests stands for the clients, whenever it started
	monkeypatch.setattr(minecraft_slots, "LOADING_S", 10 ** 9)
	leave_free(monkeypatch, 1)
	answers = [minecraft.start(str(tmp_path), "", settings) for _ in range(5)]
	assert [answer.startswith("Test client") for answer in answers] == [True, True, True, False, False]
	first, second = (int(answer.partition("in the queue is ")[2].partition(",")[0]) for answer in answers[3:])
	assert [minecraft_slots.ahead(place) for place in (first, second)] == [0, 1]

	# Three clients still loading count for the memory they are about to take
	leave_free(monkeypatch, 10)
	assert not minecraft.start(str(tmp_path), "", settings, first).startswith("Test client")
	leave_free(monkeypatch, 14)
	monkeypatch.setattr(sys, "argv", ["minecraft_slots", str(first)])
	minecraft_slots.main()
	assert f"with place {first}" in capsys.readouterr().out
	assert not minecraft.start(str(tmp_path), "", settings, second).startswith("Test client")
	assert minecraft.start(str(tmp_path), "", settings, first).startswith("Test client 4 is starting")
	assert minecraft.start(str(tmp_path), "", settings, second).startswith("Test client 5 is starting")


def test_a_client_is_free_again_once_its_process_ended_and_a_place_nobody_waits_on_is_lost(
	tmp_path: Path, minecraft_install: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	settings = replace(Config.load(user=False), minecraft_install=str(minecraft_install))
	leave_free(monkeypatch, 32)
	with subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE) as game:
		def launch(command: str, cwd: str) -> psutil.Process:
			return psutil.Process(game.pid)
		monkeypatch.setattr(hidden_desktop, "run", launch)
		for number in range(1, minecraft_slots.CLIENTS + 1):
			assert minecraft.start(str(tmp_path), "", settings).startswith(f"Test client {number} is starting")
		assert minecraft.start(str(tmp_path), "", settings).startswith("No test client is free")
		assert len(minecraft_slots.waiting()) == 1
		game.communicate(b"\n")

	os.utime(next((tmp_path / "slots").glob("place*")), (0, 0))
	# Windows may list an ended process a moment longer
	eventually(lambda: minecraft_slots.free_client() == 1, "the first client to be free")
	assert minecraft_slots.waiting() == []


def test_a_minecraft_test_client_loads_the_resource_pack_of_its_project(
	tmp_path: Path, minecraft_install: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	packs = {"Switch": "switch_pack.zip"}
	settings = replace(Config.load(user=False), minecraft_install=str(minecraft_install), minecraft_packs=packs)

	assert minecraft.start(str(tmp_path / "Switch"), "", settings).startswith("Test client 1 is starting")
	run = tmp_path / "client" / "run"
	assert (run / "resourcepacks" / "switch_pack.zip").exists()
	assert 'resourcePacks:["vanilla","file/switch_pack.zip"]' in (run / "options.txt").read_text(encoding="utf-8").splitlines()

	# A call over the tool leaves out the argument it does not give
	monkeypatch.setattr(Config, "load", lambda: settings)
	assert str(find("minecraft_start").run({"folder": str(tmp_path / "Other")})).startswith("Test client 2 is starting")


def test_a_session_picks_a_pack_of_its_own_and_options_for_one_start(
	tmp_path: Path, minecraft_install: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	settings = replace(Config.load(user=False), minecraft_install=str(minecraft_install))
	monkeypatch.setattr(Config, "load", lambda: settings)
	pack = tmp_path / "build" / "resource_pack"
	pack.mkdir(parents=True)
	(pack / "pack.mcmeta").touch()
	options = {"key_key.attack": "key.keyboard.k", "maxFps": "60", "soundCategory_master": "1.0"}

	started = find("minecraft_start").run({"folder": str(tmp_path), "pack": str(pack), "options": json.dumps(options)})
	assert str(started).startswith("Test client 1 is starting")
	run = tmp_path / "client" / "run"
	assert (run / "resourcepacks" / "resource_pack" / "pack.mcmeta").exists()
	assert (run / "options.txt").read_text(encoding="utf-8").splitlines() == [
		"guiScale:2", "overrideWidth:1280", 'resourcePacks:["vanilla","file/resource_pack"]', "overrideHeight:720",
		"chatLinksPrompt:false", "realmsNotifications:false", "maxFps:60", "enableVsync:false",
		"key_key.attack:key.keyboard.k", "soundCategory_master:0.0",
	]
	assert "key.keyboard.k" not in (minecraft_install / "options.txt").read_text(encoding="utf-8")

