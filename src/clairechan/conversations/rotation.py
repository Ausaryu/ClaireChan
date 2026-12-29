""" Which Claude account a runner's turns go to, and when they move to another one.

The rules are those of the auto-switch engine of claude-swap 1.9.0 with its `best` strategy, adapted from its `autoswitch.py`:
Copyright (c) 2026 Onur Cetinkol, MIT, https://github.com/realiti4/claude-swap, whose license is `docs/licenses/claude-swap.txt`.
`Rotation.next` set to `weekly` adds a choice of its own before them. Shares are percentages and times Unix seconds.
"""
# Imports
from collections.abc import Mapping
from dataclasses import dataclass, field
from math import inf
from typing import Annotated, Literal

import msgspec

# Constants
COOLDOWN_S: float = 300.0
""" The least time between two moves, but away from an account at its limits or that cannot be read. """
LEAD: float = 10.0
""" How much more room than the account it leaves another one needs, so that two accounts near the line do not take turns. """
SPENT_RATIO: float = 2.0
SPENT_LEAD: float = 3.0
""" With every account past the line, one needs `SPENT_RATIO` times the room of the one it replaces, or `SPENT_LEAD` more. """
SOONER_S: float = 300.0
""" How much sooner the fullest window of the account just left must reset for that account to count as recovered. """
SOON_S: float = 4 * 3600.0
""" Within how long that reset counts by itself, when that of the account in use is not known. """
FAILURES: int = 3
""" How many readings of the account in use fail in a row before its turns go to one that can be read. """
WEEKLY_HORIZON_S: float = 95 * 3600.0
""" How near its weekly reset an account must be for `weekly` to spend it first. """
WEEKLY_ROOM: float = 5.0
""" How far under the line that account must be. """
WEEKLY_LEAD_S: float = 3600.0
""" How much sooner than that of the account in use its reset must come. """
SETTLED_S: float = 1800.0
""" How long after any move `weekly` leaves an account that is under the line. """
FRESH_S: float = 900.0
""" How old a reading `weekly` may go by. """


# Classes
class Rotation(msgspec.Struct, frozen=True, omit_defaults=True):
	""" What the user set of the changes of account, which the hub keeps. """
	on: bool = True
	at: Annotated[int, msgspec.Meta(ge=40, le=99)] = 90
	""" How full, in percent, a window of the account in use gets before its turns go to another. """
	next: Literal["room", "weekly"] = "room"
	""" The account they go to: the one with the most room, or first the one whose weekly window resets the soonest. """
	terminals: bool = False
	""" Whether the machine's own Claude Code, in its terminals, moves too, where claude-swap holds the account. """


class Seat(msgspec.Struct, frozen=True):
	""" The account in use and the last move, which a runner keeps from a start to the next. """
	account: str = ""
	preferred: str = ""
	""" The last account the user picked on the hub. """
	by_hand: bool = False
	""" Whether the user picked `account`, which `weekly` then keeps until it is past the line. """
	moved_at: float = 0.0
	left: str = ""
	""" The account the last move left, not gone back to until it recovers, empty once the user picked one. """
	left_room: float | None = None
	left_reset: float | None = None
	left_unread: bool = False


@dataclass(frozen=True)
class Reading:
	""" What an account used of its windows, by name, each with when it resets. """
	windows: Mapping[str, tuple[float, float]] = field(default_factory=dict[str, tuple[float, float]])
	read_at: float = -inf
	failures: int = 0
	silent: bool = False
	""" Whether the account tells its limits only while it is used, as one signed in by a token file alone. """

	def room(self, now: float) -> float | None:
		""" What is left of the fullest window, None when nothing tells. A window past its reset is empty again. """
		return 100.0 - max(share if end > now else 0.0 for share, end in self.windows.values()) if self.windows else None

	def reset(self, now: float) -> float:
		""" When the fullest window resets, infinite when nothing tells. """
		running = [window for window in self.windows.values() if window[1] > now]
		return max(running, default=(0.0, inf), key=lambda window: window[0])[1]

	def weekly(self, now: float) -> float:
		end = self.windows.get("seven_day", (0.0, inf))[1]
		return end if end > now else inf


# Functions
def moved(readings: Mapping[str, Reading], seat: Seat, rotation: Rotation, now: float) -> Seat:
	""" The seat after this look at the accounts, the same one when its account is kept.

	>>> readings = {"pro": Reading({"five_hour": (91.0, 9e9)}), "max": Reading({"five_hour": (20.0, 9e9)})}
	>>> moved(readings, Seat("pro"), Rotation(), now=1000.0).account
	'max'
	>>> moved(readings, Seat("pro"), Rotation(at=95), now=1000.0).account
	'pro'
	"""
	target = weekly_choice(readings, seat, rotation, now) if rotation.next == "weekly" else ""
	if not (target := target or roomiest(readings, seat, rotation, now)):
		return seat
	own = readings[seat.account]
	unread, reset = own.failures >= FAILURES, own.reset(now)
	return Seat(
		target, seat.preferred, moved_at=now, left=seat.account,
		left_room=None if unread else own.room(now), left_reset=None if unread or reset == inf else reset, left_unread=unread,
	)


def weekly_choice(readings: Mapping[str, Reading], seat: Seat, rotation: Rotation, now: float) -> str:
	""" The account whose weekly window is lost the soonest, with room to spend it, empty to go by the room. """
	own = readings[seat.account]
	room = own.room(now)
	if room is None or room <= 0 or own.failures >= FAILURES or now - seat.moved_at < COOLDOWN_S:
		return ""
	past_line = 100.0 - room >= rotation.at
	if not past_line and (seat.by_hand or now - seat.moved_at < SETTLED_S):
		return ""

	resets = {
		name: reading.weekly(now) for name, reading in readings.items()
		if name != seat.account and now - reading.read_at <= FRESH_S
		and 100.0 - (reading.room(now) or 0.0) <= rotation.at - WEEKLY_ROOM
	}
	soonest = min(resets, key=lambda name: resets[name], default="")
	if not soonest or resets[soonest] - now > WEEKLY_HORIZON_S:
		return ""
	return soonest if past_line or resets[soonest] <= own.weekly(now) - WEEKLY_LEAD_S else ""


def roomiest(readings: Mapping[str, Reading], seat: Seat, rotation: Rotation, now: float) -> str:
	""" The account with the most room once the one in use is past the line, empty to stay. """
	own = readings[seat.account]
	if not is_past(own, rotation, now):
		return ""
	# At its limits or not to be read, the account is left for any other that has room
	room = own.room(now) or 0.0
	kept = room if room > 0 and own.failures < FAILURES else None
	if kept is not None and now - seat.moved_at < COOLDOWN_S:
		return ""

	others = {
		name: left for name, reading in readings.items()
		if name != seat.account and reading.failures < FAILURES and (left := reading.room(now)) is not None
	}
	spent = bool(others) and all(100.0 - left >= rotation.at for left in others.values())
	fitting = {name: left for name, left in others.items() if fits(left, kept, rotation.at, spent=spent)}
	if kept is not None and seat.left in fitting and not (
		(leads(others[seat.left], kept) or len(fitting) == 1) and has_recovered(readings[seat.left], own, seat, rotation, now)
	):
		del fitting[seat.left]
	# Nothing tells how much room these have: the last resort
	silent = next((name for name, reading in readings.items() if reading.silent and not reading.windows and name != seat.account), "")
	return min(fitting, key=lambda name: (-fitting[name], readings[name].reset(now) if spent else 0.0), default=silent)


def is_past(own: Reading, rotation: Rotation, now: float) -> bool:
	""" Whether the account in use is past the line, or cannot be read. """
	room = own.room(now)
	return own.failures >= FAILURES or (room is not None and 100.0 - room >= rotation.at)


def fits(left: float, room: float | None, at: int, *, spent: bool) -> bool:
	""" Whether an account with `left` is worth leaving one with `room` for, None when that one must be left. """
	if left <= 0 or room is None:
		return left > 0
	return leads(left, room) if spent else 100.0 - left < at and left - room >= LEAD


def leads(left: float, room: float) -> bool:
	return left >= min(room * SPENT_RATIO, room + SPENT_LEAD)


def has_recovered(reading: Reading, own: Reading, seat: Seat, rotation: Rotation, now: float) -> bool:
	""" Whether the account last left is worth more than when it was left, rather than the one in use worth less. """
	left, room, reset = reading.room(now) or 0.0, own.room(now) or 0.0, reading.reset(now)
	if seat.left_unread:
		known = own.reset(now) < inf or reset - now <= SOON_S
		return 100.0 - left < rotation.at or (known and reset < own.reset(now) - SOONER_S)

	if left > room * SPENT_RATIO + SPENT_LEAD:
		return True
	if seat.left_room is not None and left >= min(seat.left_room + SPENT_LEAD, 100.0):
		return True
	return reset < (inf if seat.left_reset is None else seat.left_reset) - SOONER_S

