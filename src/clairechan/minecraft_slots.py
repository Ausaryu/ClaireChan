""" Which test Minecraft client may start, from the clients that run, the memory left and the sessions that wait their turn.

Run as a module with a place in the queue, it ends when that place's turn comes: a session waits for it in the background.
"""
# Imports
import sys
import time
from contextlib import suppress
from pathlib import Path

import psutil

from clairechan.paths import APP_DATA

# Constants
CLIENTS: int = 5
""" How many test clients may run at once, as many as the client runs of tools/minecraft/build.gradle. """
FREELY: int = 3
""" How many start whatever the memory left, the next ones only when they leave `SPARE_BYTES` to the user. """
CLIENT_BYTES: int = 2 << 30
""" What a test client takes once in a world. """
SPARE_BYTES: int = 3 << 30
LOADING_S: int = 90
""" How long after its start a client may still take the memory it needs. """
PLACE_S: int = 180
""" How long a place in the queue is kept with nobody waiting on it, for the session to come and start its client. """
POLL_S: float = 5.0
SLOTS: Path = APP_DATA / "minecraft"
""" One `client<n>` file per client, holding the process it was started as, and one `place<n>` file per session that waits. """


# Functions
def main() -> None:
	place = int(sys.argv[1])
	while ahead(place) or free_client() is None:
		keep(place)
		time.sleep(POLL_S)
	keep(place)
	print(f"Your turn: call minecraft_start with place {place} within {PLACE_S // 60} minutes.")


def free_client() -> int | None:
	""" The first client that may start now. """
	running = {number: process for number in range(1, CLIENTS + 1) if (process := process_of(number))}
	loading = sum(time.time() - process.create_time() < LOADING_S for process in running.values())
	needed = SPARE_BYTES + CLIENT_BYTES * (loading + 1)
	if len(running) >= FREELY and psutil.virtual_memory().available < needed:
		return None
	return next((number for number in range(1, CLIENTS + 1) if number not in running), None)


def process_of(client: int) -> psutil.Process | None:
	""" The process a client runs as, from its start until it has let go of its files. """
	slot = SLOTS / f"client{client}"
	with suppress(FileNotFoundError, psutil.NoSuchProcess):
		process = psutil.Process(int(slot.read_text(encoding="utf-8")))
		# Windows gives the number of an ended process to a later one
		if process.create_time() <= slot.stat().st_mtime:
			return process
	return None


def take(client: int, process: psutil.Process) -> None:
	(SLOTS / f"client{client}").write_text(str(process.pid), encoding="utf-8")


def ahead(place: int) -> int:
	""" How many sessions wait before `place`. """
	return sum(each < place for each in waiting())


def waiting() -> list[int]:
	places: list[int] = []
	for file in SLOTS.glob("place*"):
		# A session whose turn came takes its file away
		with suppress(FileNotFoundError):
			if time.time() - file.stat().st_mtime < PLACE_S:
				places.append(int(file.name.removeprefix("place")))
	return places


def join_queue() -> int:
	""" A place after every other one, numbered by the time it is taken at so that a place given up is never given again. """
	place = max([int(time.time()), *(each + 1 for each in waiting())])
	keep(place)
	return place


def keep(place: int) -> None:
	SLOTS.mkdir(parents=True, exist_ok=True)
	(SLOTS / f"place{place}").touch()


def leave_queue(place: int) -> None:
	(SLOTS / f"place{place}").unlink(missing_ok=True)


if __name__ == "__main__":
	main()

