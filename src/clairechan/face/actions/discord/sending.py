""" What the bot sends, and what it may do, once the user agreed to the very call that asks for it. """
# Imports
import functools
import json
import re
from collections.abc import Callable, Mapping

from clairechan.conversations.permission import ACTING_TOOLS
from clairechan.discord_bot.history import SENDS, SENDS_WINDOW_S, Channel, Recipient
from clairechan.discord_bot.refusals import RefusedError
from clairechan.face.actions.discord.forum import rights
from clairechan.face.actions.discord.sent_files import attachments, read_files
from clairechan.face.actions.discord.service import SERVICE
from clairechan.i18n import tr

# Constants
type Arguments = Mapping[str, str | None]
PREFIX: str = "mcp__clairechan__discord_"
JUDGED: dict[str, tuple[str, int]] = {}
""" The turn and the recipient, 0 for a channel, of each call `permission` judged, without which nothing is done. """
APPROVED: set[tuple[str, int]] = set()
""" The turns the user let write to a recipient, each with that recipient. """
TEXT_CHARS: int = 2000
""" The longest message Discord takes from a bot. """
TITLE_CHARS: int = 100
""" The longest title Discord takes for a post. """
FORUMS: tuple[str, ...] = ("forum", "media")
""" The kinds of channel that hold posts. """


# Functions
def refusing[**P](tool: Callable[P, str]) -> Callable[P, str]:
	""" Has a tool answer why it did nothing. """
	@functools.wraps(tool)
	def run(*args: P.args, **kwargs: P.kwargs) -> str:
		try:
			return tool(*args, **kwargs)
		except RefusedError as refusal:
			return str(refusal)
	return run


def permission(
	tool: str, tool_input: Mapping[str, object], task: str, name: str = "Claire", *, by_user: bool = False,
) -> str | None:
	""" Why the session must ask the user before this call, None for one that is refused anyway, asks nothing or has their yes.

	Args:
		task: What names the turn, empty when nothing does, and the user is then asked each time.
		name: Her name, which the reason starts with.
		by_user: Whether the user asked for this turn, in which nothing of Discord was read. A transcription then asks
			nothing, nor does a private message to a trusted recipient. One to the owner of the bot never does.
	"""
	if tool not in ACTING_TOOLS or not tool.startswith(PREFIX):
		return None
	arguments = {key: value if isinstance(value, str) else json.dumps(value) for key, value in tool_input.items()}
	try:
		reason, user = asked(tool.removeprefix(PREFIX), arguments, name)
	except RefusedError:
		return None

	recipient = SERVICE.history().recipient(user)
	trusted = by_user and (tool.startswith(f"{PREFIX}transcription_") or (recipient and recipient.trusted))
	if trusted or (recipient and is_owner(recipient.id)):
		# No yes was given, so none covers the rest of the turn, where something of Discord may be read
		JUDGED[call(tool.removeprefix(PREFIX), arguments)] = task, 0
		return None
	JUDGED[call(tool.removeprefix(PREFIX), arguments)] = task, user
	return None if task and not arguments.get("attachments") and (task, user) in APPROVED else reason


def is_owner(user: int) -> bool:
	""" Whether `user` is the one writing to themselves. False when Discord cannot tell, and they are then asked. """
	try:
		return SERVICE.ask(rights.owner) == user
	except RefusedError:
		return False


def asked(tool: str, arguments: Arguments, name: str) -> tuple[str, int]:
	""" What the user is asked about a call, and the recipient their yes covers until the end of the turn, 0 for none.

	Raises:
		RefusedError: The call cannot be done, or only looks someone up.
	"""
	files = ", ".join(attachments(arguments.get("attachments")))
	joined = tr(f" with these files: {files}", f" avec ces fichiers : {files}") if files else ""
	match tool:
		case "send_dm":
			recipient = addressee(arguments)
			return tr(
				f"{name} wants to write on Discord to {recipient.name} until the end of this task, from this message on{joined}",
				f"{name} veut écrire sur Discord à {recipient.name} jusqu'à la fin de cette tâche, à partir de ce message{joined}",
			), recipient.id
		case "send_channel":
			channel = of_server(arguments)
			return tr(
				f"{name} wants to write on Discord in {shown(channel)} of {channel.guild}{joined}",
				f"{name} veut écrire sur Discord dans {shown(channel)} de {channel.guild}{joined}",
			), 0
		case "create_post":
			forum, title = to_forum(arguments)
			return tr(
				f'{name} wants to create the post "{title}" on Discord in the forum {shown(forum)} of {forum.guild}{joined}',
				f"{name} veut créer le post « {title} » sur Discord dans le forum {shown(forum)} de {forum.guild}{joined}",
			), 0
		case "trust_recipient":
			recipient = addressee(arguments)
			return tr(
				f"{name} wants to write to {recipient.name} on Discord and send them files without another question, "
				"whenever you ask for it",
				f"{name} veut pouvoir écrire à {recipient.name} sur Discord et lui envoyer des fichiers sans autre question, "
				"quand tu le demandes",
			), 0
		case "transcription_start":
			channel = voice_channel(arguments)
			return tr(
				f"{name} wants to have your Discord bot join #{channel.name} of {channel.guild}, record all who speak "
				"and post the text there",
				f"{name} veut faire venir ton bot Discord dans #{channel.name} de {channel.guild}, enregistrer tous ceux "
				"qui y parlent et y publier le texte",
			), 0
		case "transcription_stop":
			where = SERVICE.to_stop(arguments)
			return tr(
				f"{name} wants to stop the Discord transcription of {where}",
				f"{name} veut arrêter la transcription Discord de {where}",
			), 0
		case _:
			user, username = number(arguments, "user"), arguments.get("username") or ""
			return tr(
				f"{name} wants to be able to write to {username} (id {user}) on Discord, and to read their private messages",
				f"{name} veut pouvoir écrire à {username} (identifiant {user}) sur Discord, et lire ses messages privés",
			), 0


def call(tool: str, arguments: Arguments) -> str:
	# The `PreToolUse` hook that asks the user adds its `reason` to the arguments the tool then gets
	return json.dumps([tool, {name: value for name, value in arguments.items() if name != "reason"}], sort_keys=True)


def approve(tool: str, arguments: Arguments) -> None:
	""" Lets one call through on what `permission` judged, and records the yes that covers the rest of the turn. """
	if not (judged := JUDGED.pop(call(tool, arguments), None)):
		raise RefusedError(tr("The user was not asked about this.", "L'utilisateur n'a pas été consulté."))
	if all(judged):
		APPROVED.add(judged)


@refusing
def send_dm(arguments: Arguments) -> str:
	recipient = addressee(arguments)
	approve("send_dm", arguments)
	history = SERVICE.history()
	if not history.dm(recipient.id):
		SERVICE.ask(lambda bot: bot.reader.open_dm(recipient))
	if channel := history.dm(recipient.id):
		return send(channel, arguments)
	raise RefusedError(tr("They were just removed from the recipients.", "Cette personne vient d'être retirée des destinataires."))


@refusing
def send_channel(arguments: Arguments) -> str:
	channel = of_server(arguments)
	approve("send_channel", arguments)
	return send(channel, arguments)


@refusing
def create_post(arguments: Arguments) -> str:
	""" Creates a post of a forum, or tells the tags of the forum when the call gives no title. """
	if not arguments.get("title"):
		place = of_server(arguments, "forum")
		tags = SERVICE.ask(lambda bot: bot.tags(place))
		return tr(f"Nothing was created: give a `title`. {tags}", f"Rien n'a été créé : donne un `title`. {tags}")

	forum, title = to_forum(arguments)
	approve("create_post", arguments)
	text, files = content(arguments)
	count_send()
	post = Channel(
		SERVICE.ask(lambda bot: bot.create_post(forum, title, text, arguments.get("tag") or "", files)),
		forum.guild, forum.guild_id, title, "public_thread", forum.id,
	)
	return tr(f"The post was created: {address(post)}.", f"Le post est créé : {address(post)}.")


def send(channel: Channel, arguments: Arguments) -> str:
	text, files = content(arguments)
	reply_to = number(arguments, "reply_to") if arguments.get("reply_to") else 0
	count_send()
	sent = SERVICE.ask(lambda bot: bot.write(channel, text, reply_to, files))
	return tr(f"Sent as the message {sent}.", f"Envoyé, c'est le message {sent}.")


def content(arguments: Arguments) -> tuple[str, list[tuple[str, bytes]]]:
	""" The text of a message and its files, by their names and contents. """
	text = arguments.get("text") or ""
	if len(text) > TEXT_CHARS:
		raise RefusedError(tr(f"A message has at most {TEXT_CHARS} characters.", f"Un message a au plus {TEXT_CHARS} caractères."))
	files = read_files(attachments(arguments.get("attachments")))
	if not text.strip() and not files:
		raise RefusedError(tr("The message is empty.", "Le message est vide."))
	return text, files


def count_send() -> None:
	if left := SERVICE.history().take_send():
		raise RefusedError(tr(
			f"{SENDS} messages were sent in {SENDS_WINDOW_S / 60:.0f} minutes, the most there may be: wait {left:.0f} s.",
			f"{SENDS} messages ont été envoyés en {SENDS_WINDOW_S / 60:.0f} minutes, le maximum : attends {left:.0f} s.",
		))


def addressee(arguments: Arguments) -> Recipient:
	""" The recipient of a message, whose name the call gives beside their id: the user reads the arguments when asked. """
	recipient = allowed(arguments)
	expected = f"{recipient.name} ({recipient.id})"
	if arguments.get("user") == expected:
		return recipient
	raise RefusedError(tr(f'Give `user` as "{expected}".', f"Donne `user` sous la forme « {expected} »."))


def allowed(arguments: Arguments) -> Recipient:
	""" The recipient whose exact id the call gives, alone or after their name as in `ada (123)`. """
	if recipient := SERVICE.history().recipient(named(arguments, "user")):
		return recipient
	raise RefusedError(tr(
		"This person is not an allowed recipient: ask the user, then use discord_allow_recipient.",
		"Cette personne n'est pas un destinataire autorisé : demande à l'utilisateur, puis utilise discord_allow_recipient.",
	))


def of_server(arguments: Arguments, name: str = "channel") -> Channel:
	""" The channel a message goes to, which the call gives as `address` has it: the user reads the arguments when asked. """
	channel = SERVICE.history().channel(named(arguments, name))
	if not channel or not channel.guild_id:
		raise RefusedError(tr("No server channel has this id: list them.", "Aucun salon de serveur n'a cet identifiant : liste-les."))
	expected = address(channel)
	# A post is given by its number alone too, as its conversation knows it by no other name
	if arguments.get(name) == expected or (channel.parent and arguments.get(name) == str(channel.id)):
		return channel
	raise RefusedError(tr(f'Give `{name}` as "{expected}".', f"Donne `{name}` sous la forme « {expected} »."))


def to_forum(arguments: Arguments) -> tuple[Channel, str]:
	""" The forum a post goes to and its title, on one line, once the forum is known to take the tag. """
	forum, title = of_server(arguments, "forum"), " ".join((arguments.get("title") or "").split())
	if forum.kind not in FORUMS:
		raise RefusedError(tr(f"{shown(forum)} is not a forum.", f"{shown(forum)} n'est pas un forum."))
	if not 0 < len(title) <= TITLE_CHARS:
		raise RefusedError(tr(f"A title has 1 to {TITLE_CHARS} characters.", f"Un titre a de 1 à {TITLE_CHARS} caractères."))
	SERVICE.ask(lambda bot: bot.check_tag(forum, arguments.get("tag") or ""))
	return forum, title


def address(channel: Channel) -> str:
	""" A channel with its server, their names then their ids.

	>>> address(Channel(1, "Lab", 3, "general", "text", 0)), address(Channel(2, "Lab", 3, "An idea", "public_thread", 1))
	('#general | Lab (3/1)', 'An idea | Lab (3/2)')
	"""
	return f"{shown(channel)} | {channel.guild} ({channel.guild_id}/{channel.id})"


def shown(channel: Channel) -> str:
	""" The name of a channel as Discord writes it, that of a thread or a post being a title.

	>>> shown(Channel(1, "Lab", 3, "general", "text", 0)), shown(Channel(2, "Lab", 3, "An idea", "public_thread", 1))
	('#general', 'An idea')
	"""
	return channel.name if channel.parent else f"#{channel.name}"


def named(arguments: Arguments, name: str) -> int:
	""" An id given alone or after the name of what it is, as in `ada (123)` or `#general | Lab (12/123)`. """
	value = arguments.get(name) or ""
	after = re.fullmatch(r".+ \((?:[0-9]+/)?([0-9]+)\)", value)
	return number({name: after[1] if after else value}, name)


def voice_channel(arguments: Arguments) -> Channel:
	channel = of_server(arguments)
	if channel.kind != "voice":
		raise RefusedError(tr(f"#{channel.name} is not a voice channel.", f"#{channel.name} n'est pas un salon vocal."))
	return channel


def number(arguments: Arguments, name: str) -> int:
	""" An id of Discord, which the tools take as text: JSON readers round a number that large. """
	value = arguments.get(name) or ""
	if not re.fullmatch(r"[0-9]{1,19}", value) or int(value) >= 2**63:
		raise RefusedError(tr(f"`{name}` is an id made of digits.", f"`{name}` est un identifiant fait de chiffres."))
	return int(value)

