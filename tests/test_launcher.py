""" What the launcher decides before it runs the app. """
# Imports
import sys
from pathlib import Path

import pytest

from clairechan import launcher


# Functions
def test_a_role_runs_in_its_named_python_when_the_venv_has_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr("sys.executable", str(tmp_path / "python.exe"))
	assert launcher.role_python("Face") == str(tmp_path / "python.exe")
	named = tmp_path / ("Claire Face.exe" if sys.platform == "win32" else "Claire Face")
	named.touch()
	assert launcher.role_python("Face") == str(named)


def test_the_app_and_all_it_starts_load_numpy_with_one_thread(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	given: list[dict[str, str]] = []

	class App:
		""" Stands in for an app that ends before it is ready. """
		stdout = ("Loading...\n",)

		def __init__(self, _command: list[str], *, env: dict[str, str], **_options: object) -> None:
			given.append(env)

		def wait(self) -> int:
			return 0

	monkeypatch.delenv("OPENBLAS_NUM_THREADS", raising=False)
	monkeypatch.setattr(launcher, "LAUNCHER_LOG", tmp_path / "launcher.log")
	monkeypatch.setattr(launcher.subprocess, "Popen", App)
	launcher.main()
	assert [env["OPENBLAS_NUM_THREADS"] for env in given] == ["1"]

