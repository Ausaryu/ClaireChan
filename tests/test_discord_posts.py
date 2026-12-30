""" The posts Claire creates in a forum with the user's bot, against a fake Discord. """
# Imports
import json
from pathlib import Path

import test_discord
from fake_discord import FORUM, GUILD, FakeDiscord
from stouputils.typing import JsonDict
from test_discord import IN_GENERAL, ask, ask_for_user, texts, tool, turn_on

from clairechan.face.actions.discord.history import SENDS

# Constants
server = test_discord.server
IN_FORUM: str = f"#ideas | Lab ({GUILD}/{FORUM})"
""" The forum as `discord_create_post` takes it. """
IDEA_TAG: JsonDict = {"id": "70", "name": "Idea", "moderated": False, "emoji_id": None, "emoji_name": None}


# Functions
def test_a_post_is_created_with_its_tag_and_files_once_the_user_agreed_to_this_very_one(
	server: FakeDiscord, tmp_path: Path,
) -> None:
	server.rooms[FORUM]["available_tags"] = [IDEA_TAG]
	turn_on()
	path = tmp_path / "notes.txt"
	path.write_bytes(b"some notes")
	post: dict[str, str | None] = {
		"forum": IN_FORUM, "title": "A new\nmode", "text": "Hello @everyone", "tag": "idea", "attachments": json.dumps([str(path)]),
	}
	assert tool("discord_create_post", **post) == "The user was not asked about this."
	reason = f'Claire wants to create the post "A new mode" on Discord in the forum #ideas of Lab with these files: {path}'
	# Even in a turn the user asked for
	assert ask("discord_create_post", **post) == ask_for_user("discord_create_post", **post) == reason
	changed = post | {"text": "Something else"}
	assert tool("discord_create_post", **changed) == "The user was not asked about this."
	assert server.sent == []

	told = tool("discord_create_post", **post)
	(sent,) = server.sent
	assert told == f"The post was created: A new mode | Lab ({GUILD}/{sent.channel})."
	assert (sent.body["content"], sent.body["allowed_mentions"]["parse"], sent.files) == (
		"Hello @everyone", [], {"notes.txt": b"some notes"},
	)
	assert server.tags(sent.channel) == ["Idea"]
	assert texts(sent.channel) == ["Hello @everyone"]
	# One yes creates one post
	assert tool("discord_create_post", **post) == "The user was not asked about this."


def test_a_post_that_cannot_be_created_is_refused_without_asking_the_user(server: FakeDiscord) -> None:
	server.rooms[FORUM] |= {"available_tags": [IDEA_TAG], "flags": 1 << 4}
	turn_on()
	good = {"forum": IN_FORUM, "title": "A mode", "text": "Hello", "tag": "Idea"}
	wants = "This forum wants a `tag` among: Idea."
	for wrong, refusal in [
		({"forum": str(FORUM)}, f'Give `forum` as "{IN_FORUM}".'),
		({"forum": IN_GENERAL}, "#general is not a forum."),
		({"title": "x" * 101}, "A title has 1 to 100 characters."),
		({"title": " "}, "A title has 1 to 100 characters."),
		({"title": ""}, f"Nothing was created: give a `title`. {wants}"),
		({"tag": "Bug"}, f"Nothing was created. {wants}"),
		({"tag": ""}, f"Nothing was created. {wants}"),
	]:
		assert ask("discord_create_post", **good | wrong) is None
		assert tool("discord_create_post", **good | wrong) == refusal
	assert server.sent == []


def test_a_post_counts_among_the_messages_that_may_leave(server: FakeDiscord) -> None:
	turn_on()
	message: dict[str, str | None] = {"channel": IN_GENERAL, "text": "Hello"}
	post: dict[str, str | None] = {"forum": IN_FORUM, "title": "A mode", "text": "Hello"}
	ask("discord_create_post", **post)
	assert tool("discord_create_post", **post).startswith("The post was created: ")
	for _ in range(SENDS - 1):
		ask("discord_send_channel", **message)
		tool("discord_send_channel", **message)
	assert len(server.sent) == SENDS
	ask("discord_create_post", **post)
	assert tool("discord_create_post", **post).startswith("10 messages were sent in 10 minutes")
	assert len(server.sent) == SENDS

