""" The conversations of the Discord posts on the hub: kept apart, on the PC alone, and quiet. """
# Imports
from pathlib import Path

from fastapi.testclient import TestClient
from hub_clients import receive_until, runner
from stouputils.typing import JsonDict
from test_push import SUBSCRIPTION, FakeNotifier, hub
from waiting import eventually

from clairechan.hub.children import ON_PC
from clairechan.hub.store import Store

# Constants
ADOPTED: JsonDict = {"kind": "adopt", "conversation": "c1", "title": "An idea", "post": "900"}


# Functions
def told(conversation: str, **event: object) -> JsonDict:
	return {"kind": "event", "conversation": conversation, "event": event}


def test_a_post_is_listed_as_one_and_never_leaves_the_pc_nor_becomes_a_sister_session(store: Store, client: TestClient) -> None:
	phone, pc, server = store.pair("phone", "client"), store.pair("pc", "runner"), store.pair("server", "runner")
	watching = client.websocket_connect(f"/ws/client?token={phone}")
	with watching as user, runner(client, pc) as on_pc, runner(client, server):
		on_pc.send_json(ADOPTED)
		assert receive_until(user, "conversation")["post"] == "900"
		on_pc.send_json(told("c1", kind="prompt", text="{}", origin="discord"))
		on_pc.send_json(told("c1", kind="session", session="s1", account="max"))
		on_pc.send_json(told("c1", kind="reply", text="Here."))
		receive_until(user, "event", "reply")
		for asked in ({"kind": "move", "runner": "server"}, {"kind": "promote"}):
			user.send_json({**asked, "conversation": "c1"})
			assert receive_until(user, "error")["text"] == ON_PC
		# A name given later leaves it a post
		on_pc.send_json({"kind": "adopt", "conversation": "c1", "title": "A better idea"})
		assert receive_until(user, "conversation")["post"] == "900"
	kept = store.conversation("c1")
	assert kept and (kept.runner, kept.title, kept.post, kept.child) == ("pc", "A better idea", "900", "")


def test_a_copy_of_a_post_answers_no_post(store: Store, client: TestClient) -> None:
	with runner(client, store.pair("pc", "runner")) as on_pc:
		on_pc.send_json(ADOPTED)
		eventually(lambda: store.conversation("c1"), "the conversation of the post")
	post = store.conversation("c1")
	assert post and post.post == "900" and not store.copy(post, "A copy").post


def test_the_phone_is_told_what_a_post_asks_the_user_and_not_what_it_answers(store: Store, tmp_path: Path) -> None:
	notifier = FakeNotifier()
	client = hub(store, tmp_path, notifier)
	phone = store.pair("phone", "client")
	with client:
		client.post("/api/push", headers={"Authorization": f"Bearer {phone}"}, json=SUBSCRIPTION)
		with runner(client, store.pair("pc", "runner")) as on_pc:
			on_pc.send_json(ADOPTED)
			on_pc.send_json(told("c1", kind="reply", text="An answer to a stranger"))
			on_pc.send_json(told("c1", kind="asked", request="r1", tool="Bash", input={"command": "dir"}))
			eventually(lambda: notifier.sent, "the phone to be notified")
	assert [payload["conversation"] for _, payload in notifier.sent] == ["c1"]
	assert "stranger" not in str(notifier.sent)

