""" What her voice asks of the conversations: list them, start one, switch to one or rename the current one. """
# Imports
from typing import TYPE_CHECKING

from clairechan.claude_code import peers, terminal
from clairechan.conversations.registry import Conversation, full_listing, name, pick
from clairechan.hub_protocol import to_hub
from clairechan.i18n import tr

if TYPE_CHECKING:
	from clairechan.app.core import Core


# Functions
def answer(core: Core, op: str, value: str, text: str = "") -> str:
	""" Lists, starts, picks, renames or writes `text` to a conversation, and returns what she says about it. """
	match op:
		case "tell":
			return tell(core, value, text)
		case "new":
			conversation = core.registry.add(value)
			core.refocus()
			return tr(f"New conversation: {name(conversation)}.", f"Nouvelle conversation : {name(conversation)}.")
		case "switch":
			return switch(core, value)
		case "rename":
			core.registry.current().title = value.strip(" .!?")
			core.registry.save()
			if core.hub:
				core.hub.adopt(core.registry.current())
			return tr(f"Renamed: {value}.", f"Renommée : {value}.")
		case "sister_account":
			return core.pool.for_sister(core.registry.current().account).name
		case _:
			return listing(core)


def switch(core: Core, spoken_name: str) -> str:
	if not (conversation := find(core, spoken_name)):
		return tr(
			f"I don't find the conversation {spoken_name}. Here they are:\n{listing(core)}",
			f"Je ne trouve pas la conversation {spoken_name}. Les voici :\n{listing(core)}",
		)
	core.registry.focus(conversation)
	core.refocus()
	return tr(f"Back to {name(conversation)}.", f"On reprend {name(conversation)}.")


def find(core: Core, spoken_name: str) -> Conversation | None:
	""" The conversation a spoken name means, hers or one of the hub's, which becomes hers. """
	if spoken_name.startswith("session:"):
		session = spoken_name.removeprefix("session:").strip()
		if not session:
			return None
		if local := next((c for c in core.registry.conversations if c.session == session and not c.parent), None):
			return local
		if core.hub:
			return next((core.hub.take(entry) for entry in core.hub.others() if entry.session == session), None)
		return None
	if (conversation := core.registry.find(spoken_name)) or not core.hub:
		return conversation
	others = core.hub.others()
	index = pick(spoken_name, [entry.title for entry in others], offset=len(core.registry.conversations))
	return None if index is None else core.hub.take(others[index])


def tell(core: Core, to: str, text: str) -> str:
	""" Gives a message to the one conversation its sender names, by its title, its id or its session's name,
	through the hub when another machine holds it.
	Returns why it was not given, empty when it was: it never goes to another one instead. """
	known = [each for each in core.registry.conversations if not each.blank]
	found = [
		each for each in known
		if to in (each.id, name(each)) or peers.reaches(to, each.named or terminal.session_name(each.title), each.link)
	]
	# Those of the hub the PC could not reach now are not offered
	others = [each for each in core.hub.others() if each.title] if core.hub and core.hub.link.socket else []
	away = [each for each in others if to in (each.id, each.title) or peers.reaches(to, terminal.session_name(each.title), "")]
	count = len(found) + len(away)
	if core.hub and away and count == 1:
		core.hub.link.send(to_hub.Tell(conversation=away[0].id, text=text))
		return ""
	if found and count == 1:
		if found[0].parent:
			core.sisters.waiting_sisters.add(found[0].id)
		core.type(text, "child", found[0])
		return ""
	choices = ", ".join([f"{name(each)} ({each.id})" for each in known] + [f"{each.title} ({each.id})" for each in others])
	return tr(
		f'Not sent, {count} conversations are called "{to}". Choose who it is for, by id if need be: {choices}',
		f"Pas envoyé, {count} conversations s'appellent « {to} ». Choisis à qui il s'adresse, par son id au besoin : {choices}",
	)


def listing(core: Core) -> str:
	""" Her conversations, and those of the hub when the PC is its runner, with the pinned ones in the order the hub shows them. """
	if not core.hub:
		return core.registry.listing()
	listed = full_listing(core.registry, [entry.title for entry in core.hub.others()])
	pinned = sorted((entry for entry in core.hub.known.values() if entry.top_at), key=lambda entry: entry.top_at)
	if not pinned:
		return listed
	titles = ", ".join(entry.title or tr("New conversation", "Nouvelle conversation") for entry in pinned)
	return f"{listed}\n{tr('Pinned on the hub:', 'Épinglées sur le hub :')} {titles}"

