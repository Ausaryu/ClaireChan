""" What is laid on a round table: the points of each voice, what they answer one another, the user's word and the synthesis. """
# Imports
import time
from collections.abc import Sequence
from typing import TYPE_CHECKING

import msgspec

from clairechan.hub.round_table import wording
from clairechan.hub.round_table.course import ask, convener_of, settle
from clairechan.hub.store.round_tables import Answer, Conclusion, Disagreement, Fate, Point, Remark, RoundTable, Seat, Verdict
from clairechan.hub_protocol.round_tables import Concluded

if TYPE_CHECKING:
	from clairechan.hub.server import Hub


# Classes
class Claim(msgspec.Struct, frozen=True):
	title: str
	""" The claim, in a sentence. """
	text: str
	""" Its reasons and its proofs, in Markdown. """


class Reply(msgspec.Struct, frozen=True):
	to: str
	""" The id of the point or of the user's remark it answers, as "B2" or "U1". """
	verdict: Verdict
	text: str


class Revision(msgspec.Struct, frozen=True):
	point: str
	""" The id of one of your own points. """
	fate: Fate
	text: str
	""" The new wording of a point you rephrase, else why you keep or withdraw it. """


# Functions
def writing(hub: Hub, seat_id: str, round_number: int) -> tuple[RoundTable, Seat]:
	""" The table and the voice that writes on it, one that failed being waited for again.

	Raises:
		KeyError:   No table has this voice.
		ValueError: The user stopped the debate.
	"""
	if not (found := hub.store.seated_at(seat_id)):
		raise KeyError(f"no voice {seat_id}")

	table, seat = found
	if table.stopped:
		raise ValueError("the user stopped the debate: end your turn")
	if seat.failed:
		seat.failed, seat.running = "", round_number
	return table, seat


async def lay(hub: Hub, seat_id: str, claims: Sequence[Claim]) -> list[str]:
	""" Lays points of a voice on the table, and gives their ids. """
	table, seat = writing(hub, seat_id, 1)
	first = seat.numbered + 1
	seat.numbered += len(claims)
	laid = [
		Point(f"{seat.letter}{number}", claim.title.strip(), claim.text.strip(), time.time())
		for number, claim in enumerate(claims, first)
	]
	seat.points += laid
	await settle(hub, table)
	return [point.id for point in laid]


async def answer(hub: Hub, seat_id: str, replies: Sequence[Reply], own: Sequence[Revision], priorities: Sequence[str]) -> None:
	""" Keeps what a voice says of the points of the others, of the user's remarks and of its own points.

	Raises:
		ValueError: One of the ids is not one it may answer, nothing being kept then.
	"""
	table, seat = writing(hub, seat_id, 2)
	answered, revised = {reply.to for reply in replies}, {each.point: each for each in own}
	others = {point.id for each in table.seated if each is not seat and table.round == 2 for point in each.points}
	remarks = {remark.id for remark in table.remarks}
	if unknown := answered - others - remarks | revised.keys() - {point.id for point in seat.points}:
		raise ValueError(
			f"{', '.join(sorted(unknown))}: `answers` take the points of the others and the user's remarks, `own` your points",
		)

	seat.answers = [each for each in seat.answers if each.to not in answered]
	seat.answers += [Answer(reply.to, reply.verdict, reply.text.strip(), time.time()) for reply in replies]
	seat.points = [
		msgspec.structs.replace(point, fate=revised[point.id].fate, revised=revised[point.id].text.strip())
		if point.id in revised else point for point in seat.points
	]
	seat.priorities = list(priorities) or seat.priorities
	await settle(hub, table)


async def say(hub: Hub, table: RoundTable, text: str, to: str = "") -> bool:
	""" Lays a remark of the user on the table, and says whether the voices hear it now.
	One for all of them waits for the second round, as the first one is blind.

	Raises:
		ValueError: The debate is stopped.
	"""
	if table.stopped:
		raise ValueError("the debate is stopped: resume it first")
	letter = table.seat(to).letter if to else ""
	remark = Remark(f"U{len(table.remarks) + 1}", text.strip(), time.time(), letter)
	table.remarks.append(remark)

	heard = [
		seat for seat in table.seated
		if seat.conversation and not seat.failed and (seat.letter == letter or (not letter and table.round == 2))
	]
	for seat in heard:
		if table.round == 2 and not seat.running:
			ask(table, seat, 2)
	await settle(hub, table, [(seat.conversation, wording.remark(table, seat, remark)) for seat in heard])
	return bool(heard)


async def conclude(
	hub: Hub, table: RoundTable, agreed: Sequence[str], disagreements: Sequence[Disagreement], recommendation: str,
) -> None:
	""" Lays the synthesis of the convener on the table, which the PC says aloud is ready.

	Raises:
		ValueError: Voices still write.
	"""
	if late := [seat.name for seat in table.seated if seat.running]:
		raise ValueError(f"still writing: {', '.join(late)}")
	table.conclusion = Conclusion(list(agreed), list(disagreements), recommendation.strip(), time.time())
	await settle(hub, table)
	await hub.send_runner("pc", Concluded(table.convener, table.title, table.conclusion.recommendation))


async def decide(hub: Hub, table: RoundTable, decided: Sequence[str], word: str) -> None:
	""" Keeps what the user decided of each disagreement, in their order, and has the convener go on from there.

	Args:
		decided: Empty for a disagreement they leave to the recommendation.

	Raises:
		ValueError: The table has no synthesis yet, or another one than the user read.
	"""
	if not table.conclusion or len(decided) != len(table.conclusion.disagreements):
		raise ValueError("the synthesis changed meanwhile")
	table.conclusion = msgspec.structs.replace(table.conclusion, settled=True, word=word.strip(), disagreements=[
		msgspec.structs.replace(each, decided=choice.strip())
		for each, choice in zip(table.conclusion.disagreements, decided, strict=True)
	])
	await settle(hub, table, [(convener_of(hub, table), wording.decided(table))])

