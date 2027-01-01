""" The round tables of the hub: the conversations of their voices are asked each round in its turn, write on the table by its tools,
and the one that convened them goes on from what they wrote. """
# Imports
import json
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import msgspec
import pytest
from fastapi.testclient import TestClient
from hub_clients import decoded, receive_until, runner, send
from starlette.testclient import WebSocketTestSession
from stouputils.typing import JsonDict

from clairechan.hub.store import Conversation, Store
from clairechan.hub.store.database import STEPS
from clairechan.hub.store.round_tables import Conclusion, Disagreement, Position, RoundTable
from clairechan.hub_protocol import to_hub, to_runner

# Constants
FACTS: str = "Le site pèse 4 Mo (mesuré)."
CLOSING: str = "Le corriger d'abord ?"


# Classes
class Table:
	""" A round table with the machine its sessions run on and the page that shows it. """

	def __init__(self, client: TestClient, store: Store, server: WebSocketTestSession, user: WebSocketTestSession) -> None:
		self.client, self.store, self.server, self.user = client, store, server, user
		self.headers: dict[str, str] = {"Authorization": f"Bearer {store.pair('tablet', 'client')}"}
		self.convener: str = store.create("Le site").id
		conversation = store.conversation(self.convener)
		assert conversation
		conversation.runner, conversation.cwd = "server", "/srv/site"
		store.save(conversation)

	@property
	def id(self) -> str:
		return self.store.round_tables()[0].id

	@property
	def shown(self) -> JsonDict:
		return self.client.get(f"/api/tables/{self.id}", headers=self.headers).json()["table"]

	def seat(self, letter: str) -> JsonDict:
		return next(seat for seat in self.shown["seats"] if seat["letter"] == letter and not seat.get("gone"))

	def act(self, status: int = 204, **asked: object) -> None:
		""" What the user does at the table. """
		answer = self.client.post(f"/api/tables/{self.id}", json={"do": asked}, headers=self.headers)
		assert answer.status_code == status, answer.text

	def called(self, tool: str, **arguments: object) -> str:
		""" What a tool answers a session of the machine. """
		request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": arguments}}
		send(self.server, to_hub.Mcp(call="c", request=msgspec.Raw(json.dumps(request).encode())))
		answer = decoded(self.received("mcp_answer"))
		assert isinstance(answer, to_runner.McpAnswer)
		return json.loads(bytes(answer.answer))["result"]["content"][0]["text"]

	def received(self, kind: str) -> JsonDict:
		""" The next message of a kind, the prompts met on the way being kept for `asked`. """
		while True:
			message: JsonDict = self.server.receive_json()
			if message["kind"] == kind:
				return message
			if message["kind"] == "prompt":
				self.waiting.append(message)

	waiting: list[JsonDict]

	def asked(self, conversation: str) -> str:
		""" The next prompt sent to a conversation. """
		while not (found := [each for each in self.waiting if each["conversation"] == conversation]):
			self.waiting.append(self.received("prompt"))
		self.waiting.remove(found[0])
		return found[0]["text"]

	def tell(self, conversation: str, *events: to_hub.Events) -> None:
		for event in events:
			send(self.server, to_hub.Event(conversation=conversation, event=event))

	def propose(self, *names: str) -> None:
		voices = [{"name": name, "knows": f"{name} a vu.", "defends": f"{name} tient.", "model": "haiku"} for name in names]
		self.tell(self.convener, to_hub.Tool(tool="mcp__maps__round_table_propose", input={"title": "Le site"}))
		assert "proposed" not in self.called(
			"round_table_propose", title="Le site", question="Que corriger ?", facts=FACTS, voices=voices,
		)

	def moderate(self, tool: str, **arguments: object) -> None:
		""" The convener calls a tool, then ends its turn. """
		self.called(tool, table=self.id, **arguments)
		self.tell(self.convener, to_hub.Reply(text="Fait."))

	def write(self, letter: str, *titles: str) -> None:
		""" A voice lays its points and ends its turn. """
		seat = self.seat(letter)
		self.called("round_table_points", seat=seat["id"], points=[{"title": title, "text": f"{title}."} for title in titles])
		self.tell(seat["conversation"], to_hub.Reply(text="Posé."))

	def answer(self, letter: str, to: str, verdict: str = "objects") -> None:
		""" A voice answers a point and ends its turn. """
		seat = self.seat(letter)
		assert self.called(
			"round_table_answers", seat=seat["id"], answers=[{"to": to, "verdict": verdict, "text": "Mesuré autrement."}],
		) == "On the table."
		self.tell(seat["conversation"], to_hub.Reply(text="Répondu."))

	def until(self, stage: str) -> JsonDict:
		""" The table once the page is told it is at a stage. """
		while [entry["stage"] for entry in receive_until(self.user, "tables")["tables"]] != [stage]:
			pass
		return self.shown

	def debate(self) -> None:
		""" Two voices wrote alone, then the second round opened. """
		self.propose("Mainteneur", "Lecteur")
		self.act(kind="start")
		self.write("A", "Trop lourd")
		self.write("B", "Illisible")
		self.asked(self.convener)
		self.moderate("round_table_start", facts="Le cache expire en 5 min.")


# Functions
@pytest.fixture
def table(client: TestClient, store: Store) -> Iterator[Table]:
	phone = store.pair("phone", "client")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, store.pair("server", "runner")) as server:
		made = Table(client, store, server, user)
		made.waiting = []
		yield made


def test_a_debate_goes_from_blind_points_to_the_decision_of_the_user(table: Table) -> None:
	table.propose("Mainteneur", "Lecteur")
	assert (table.shown["convener"], table.until("proposed")["title"]) == (table.convener, "Le site")

	# Each voice writes alone: it is told the facts and who it is, and nothing of the others
	table.act(kind="start")
	first, second = table.seat("A"), table.seat("B")
	asked = table.asked(first["conversation"])
	assert FACTS in asked and "Mainteneur a vu." in asked and "/srv/site" in asked and "Lecteur" not in asked
	table.write("A", "Trop lourd")
	table.until("first")
	assert "blind" in table.called("round_table_read", table=table.id, voice="A")
	assert "Trop lourd" not in table.called("round_table_read", table=table.id)
	table.write("B", "Illisible")

	# The convener gathers the facts, then each voice reads the others and answers them
	assert "round_table_start" in table.asked(table.convener)
	table.asked(second["conversation"])
	table.moderate("round_table_start", facts="Le cache expire en 5 min.")
	assert "Le cache expire en 5 min." in table.asked(first["conversation"])
	assert 'voice "A"' in table.asked(second["conversation"])
	assert "Trop lourd." in table.called("round_table_read", table=table.id, voice="A")
	table.answer("A", "B1", "concedes")
	table.answer("B", "A1")

	# The objection that stands is told, then the user decides
	assert "- A1 (Trop lourd), objected to by B (Lecteur)" in table.asked(table.convener)
	positions = [{"claim": "Oui", "voices": ["A"]}, {"claim": "Non", "voices": ["B"]}]
	table.moderate(
		"round_table_conclude", agreed=["Le texte est illisible."], recommendation="Oui.",
		disagreements=[{"question": CLOSING, "positions": positions}],
	)
	table.until("concluded")
	table.act(kind="decide", decided=["Oui"], word="Avant vendredi.")
	assert f"- {CLOSING} Oui\n- Avant vendredi." in table.asked(table.convener)
	assert table.until("decided")["conclusion"]["disagreements"][0]["decided"] == "Oui"

	# The user wrote none of what started the voices
	moments = table.client.get("/api/live", headers=table.headers).json()["moments"]
	assert "started" not in [moment["kind"] for moment in moments if moment["conversation"] != table.convener]


def test_a_voice_may_name_its_model_by_the_full_id_its_alias_runs_and_by_no_other(table: Table) -> None:
	send(table.server, to_hub.Accounts(names=["pro"], versions={"haiku": "5.5"}))
	voice = {"name": "Lecteur", "knows": "Il lit.", "defends": "La clarté.", "model": "claude-haiku-5-5"}
	proposal: JsonDict = {"title": "Le site", "question": "Que corriger ?", "facts": FACTS}
	assert "no model claude-haiku-4-5" in table.called(
		"round_table_propose", **proposal, voices=[voice | {"model": "claude-haiku-4-5"}],
	)
	table.called("round_table_propose", **proposal, voices=[voice])
	assert table.seat("A")["model"] == "haiku"


def test_the_pc_is_told_that_a_synthesis_is_ready_wherever_the_debate_ran(table: Table) -> None:
	table.debate()
	table.answer("A", "B1")
	table.answer("B", "A1")
	with runner(table.client, table.store.pair("pc", "runner")) as pc:
		table.called("round_table_conclude", table=table.id, agreed=[], recommendation="Oui.", disagreements=[])
		told = receive_until(pc, "table_concluded")
	assert (told["conversation"], told["title"], told["recommendation"]) == (table.convener, "Le site", "Oui.")


def test_a_voice_that_ends_its_turn_without_writing_is_told_once_then_no_longer_waited_for(table: Table) -> None:
	table.propose("Mainteneur", "Lecteur")
	table.act(kind="start")
	silent = table.seat("B")["conversation"]
	table.write("A", "Trop lourd")
	table.asked(silent)
	table.tell(silent, to_hub.Reply(text="Voici mon avis."))
	assert "round_table_points" in table.asked(silent)
	table.tell(silent, to_hub.Reply(text="Voilà."))
	assert "round_table_start" in table.asked(table.convener)
	table.tell(table.convener, to_hub.Reply(text="Je l'attends."))
	assert table.seat("B")["failed"]

	# Asked once more, it writes, and the convener is told again
	table.act(kind="relaunch", seat="B")
	assert "It is blind." in table.asked(silent)
	table.write("B", "Illisible")
	assert 'voice "B"' in table.asked(table.convener)


def test_the_user_speaks_to_all_once_the_blind_round_is_over_and_to_one_voice_at_once(table: Table) -> None:
	table.propose("Mainteneur", "Lecteur")
	table.act(kind="start")
	first, second = table.seat("A")["conversation"], table.seat("B")["conversation"]
	table.asked(first)
	table.act(kind="say", text="Budget nul.")
	table.act(kind="say", text="Et le mobile ?", to="B")
	table.write("A", "Trop lourd")
	table.write("B", "Illisible")
	assert "It is blind." in table.asked(second)
	assert "Et le mobile ?" in table.asked(second)
	table.tell(second, to_hub.Reply(text="Vu."))

	table.asked(table.convener)
	table.moderate("round_table_start")
	told =table.asked(first)
	assert "- U1: Budget nul." in told and "mobile" not in told
	table.answer("A", "U1", "completes")
	table.answer("B", "U2", "completes")
	table.asked(table.convener)
	table.moderate("round_table_conclude", agreed=[], disagreements=[], recommendation="Rien.")

	# Said to the voices at rest, it has them answer again, and the convener after them
	table.act(kind="say", text="Et sans refonte ?")
	assert "Et sans refonte ?" in table.asked(first)
	table.answer("A", "U3", "completes")
	table.answer("B", "U3", "completes")
	assert "Write its synthesis" in table.asked(table.convener)


def test_a_voice_invited_late_writes_alone_first_and_the_others_are_not_asked_again(table: Table) -> None:
	table.debate()
	table.answer("A", "B1")
	table.answer("B", "A1")
	table.until("debated")
	first = table.seat("A")["conversation"]
	for _round in range(2):
		table.asked(first)
	table.act(kind="add", voice={"name": "Mécano", "knows": "Il répare.", "defends": "Le simple.", "model": "haiku"})
	late = table.seat("C")["conversation"]
	assert "It is blind." in table.asked(late)
	table.write("C", "Sans cache")
	assert 'voice "A"' in table.asked(late)
	table.answer("C", "A1")
	assert (table.until("debated")["seats"][0]["done"], len(table.seat("C")["answers"])) == (2, 1)
	assert first not in {each["conversation"] for each in table.waiting}


def test_a_stopped_debate_goes_on_where_it_was(table: Table) -> None:
	table.debate()
	table.answer("A", "B1")
	second = table.seat("B")["conversation"]
	table.act(kind="stop")
	assert table.received("stop")["conversation"] == second
	table.tell(second, to_hub.Failed(text="Stopped."))
	assert (table.until("stopped")["seats"][1].get("failed"), len(table.seat("A")["answers"])) == (None, 1)
	assert "the user stopped the debate" in table.called("round_table_answers", seat=table.seat("B")["id"], answers=[])

	table.waiting.clear()
	table.act(kind="start")
	assert "Second and last round" in table.asked(second)
	table.answer("B", "A1")
	table.until("debated")


def test_a_voice_changed_once_it_wrote_starts_again_in_a_conversation_of_its_own(table: Table) -> None:
	table.debate()
	before = table.seat("B")
	voice = {key: before[key] for key in ("knows", "defends", "model", "effort")}
	table.act(kind="change", seat="B", voice=voice | {"name": "Lectrice"})
	assert (table.seat("B")["name"], table.seat("B")["conversation"]) == ("Lectrice", before["conversation"])

	table.act(kind="change", seat="B", voice=voice | {"name": "Lectrice", "defends": "Les phrases courtes."})
	after = table.seat("B")
	assert after["conversation"] != before["conversation"] and "points" not in after
	assert "Les phrases courtes." in table.asked(after["conversation"])
	table.write("B", "Trop long")
	assert [point["id"] for point in table.seat("B")["points"]] == ["B2"]


def test_what_the_debate_does_not_allow_says_why(table: Table) -> None:
	table.propose("Mainteneur")
	table.act(kind="start", status=409)
	table.act(kind="relaunch", seat="A", status=409)
	table.act(kind="say", text="Et moi ?", to="Z", status=404)
	table.act(kind="decide", decided=[], status=409)
	table.act(kind="add", voice={"name": "Mécano", "knows": "", "defends": "", "model": "gpt-9"}, status=409)
	assert "whole path" in table.called("round_table_propose", title="Le site", question="?", facts="", voices=[], folder="site")
	table.act(kind="amend", question="Que garder ?", facts=FACTS)
	assert table.shown["question"] == "Que garder ?"


def test_a_deleted_table_stops_and_waits_in_the_bin_until_restored(table: Table) -> None:
	table.debate()
	table.answer("A", "B1")
	assert table.client.delete(f"/api/tables/{table.id}", headers=table.headers).status_code == 204
	assert table.received("stop")["conversation"] == table.seat("B")["conversation"]
	while not receive_until(table.user, "tables")["tables"][0]["deleted"]:
		pass
	table.act(kind="start", status=409)
	assert "in the bin" in table.called("round_table_start", table=table.id)
	assert table.id not in table.called("round_table_read")

	assert table.client.post(f"/api/tables/{table.id}/restore", headers=table.headers).status_code == 204
	assert (table.until("stopped").get("deleted"), len(table.seat("A")["answers"])) == (None, 1)
	table.act(kind="start")


def test_a_table_in_the_bin_for_30_days_goes_with_the_conversations_of_its_voices_and_leaves_its_convener(table: Table) -> None:
	table.debate()
	voices = [seat["conversation"] for seat in table.shown["seats"]]
	table.client.delete(f"/api/tables/{table.id}", headers=table.headers)
	old = table.store.round_table(table.id)
	old.deleted -= 31 * 24 * 3600
	table.store.save_round_table(old)
	with runner(table.client, table.store.pair("pc", "runner")):
		while receive_until(table.user, "tables")["tables"]:
			pass
	assert [table.store.conversation(voice) for voice in voices] == [None, None]
	assert isinstance(table.store.conversation(table.convener), Conversation)


def test_a_table_decided_before_its_stage_was_kept_is_finished(tmp_path: Path) -> None:
	before = next(number for number, step in enumerate(STEPS) if "conclusion.settled" in step[0])
	sides = [Position("Oui", ["A"]), Position("Non", ["B"])]
	with closing(Store(tmp_path / "hub.db").db) as db, db:
		for name, choice in (("left", ""), ("made", "Oui")):
			conclusion = Conclusion([], [Disagreement(CLOSING, sides), Disagreement(CLOSING, sides, choice)], "Oui.", 1)
			made = RoundTable(name, "Le site", "", "", "", "pc", [], conclusion=conclusion)
			db.execute("INSERT INTO round_tables VALUES (?, 1, ?)", (name, msgspec.json.encode(made).decode()))
		# Which later steps add
		db.execute("ALTER TABLE conversations DROP COLUMN post")
		db.execute("DROP TABLE contexts")
		db.execute(f"PRAGMA user_version = {before}")

	store = Store(tmp_path / "hub.db")
	with closing(store.db):
		assert [store.round_table(name).stage for name in ("left", "made")] == ["concluded", "decided"]


def test_a_table_asked_from_the_page_is_prepared_by_a_new_conversation(table: Table) -> None:
	answer = table.client.post("/api/tables", json={"subject": "Refaire le site ?"}, headers=table.headers)
	made = answer.json()["conversation"]
	assert "Refaire le site ?" in table.asked(made)

