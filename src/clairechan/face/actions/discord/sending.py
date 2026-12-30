""" What the bot sends, and whom it may write to, once the user agreed to the very call that asks for it. """
# Imports
import functools
import json
import os
import re
from collections.abc import Callable, Mapping
from pathlib import Path

import msgspec

from clairechan.conversations.permission import ACTING_TOOLS
from clairechan.face.actions.discord.history import SENDS, SENDS_WINDOW_S, Channel, Recipient
from clairechan.face.actions.discord.service import SERVICE, RefusedError
from clairechan.i18n import tr
from clairechan.paths import APP_DATA

# Constants
type Arguments = Mapping[str, str | None]
PREFIX: str = "mcp__clairechan__discord_"
JUDGED: dict[str, tuple[str, int]] = {}
""" The turn and the recipient, 0 for a channel, of each call `permission` judged, without which nothing is done. """
APPROVED: set[tuple[str, int]] = set()
""" The turns the user let write to a recipient, each with that recipient. """
TEXT_CHARS: int = 2000
""" The longest message Discord takes from a bot. """
FILES: int = 10
FILES_BYTES: int = 8 * 1024 * 1024
""" The most the files of a message weigh together, under the limit of a server without boosts. """
PLAIN_PATH: re.Pattern[str] = re.compile(r"[A-Za-z]:[\\/][^:*?\"<>|]+")
""" A file of a drive of this PC: neither a network share, to which Windows would sign in, nor a device, nor a hidden stream. """
PRIVATE_NAME: re.Pattern[str] = re.compile(
	r"\.(?:env|envrc|npmrc|pypirc|netrc|git-credentials)(?:\..*)?|\.(?:ssh|gnupg|aws|azure|kube|docker|git|claude.*|codex.*)"
	r"|id_(?:rsa|dsa|ecdsa|ed25519).*|.*\.(?:env|pem|key|pfx|p12|ppk|kdbx|jks|keystore|ovpn|rdp)|.*(?:credential|secret|password|passwd).*",
	re.IGNORECASE,
)
""" The names of the files and folders that hold keys and passwords, never sent whatever the user is asked. """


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


def permission(tool: str, tool_input: Mapping[str, object], task: str, name: str = "Claire") -> str | None:
	""" Why the session must ask the user before this call, None for one that is refused anyway, asks nothing or has their yes.

	Args:
		task: What names the turn, empty when nothing does, and the user is then asked each time.
		name: Her name, which the reason starts with.
	"""
	if tool not in ACTING_TOOLS or not tool.startswith(PREFIX):
		return None
	arguments = {key: value if isinstance(value, str) else json.dumps(value) for key, value in tool_input.items()}
	try:
		reason, user = asked(tool.removeprefix(PREFIX), arguments, name)
	except RefusedError:
		return None

	JUDGED[call(tool.removeprefix(PREFIX), arguments)] = task, user
	return None if task and not arguments.get("attachments") and (task, user) in APPROVED else reason


def asked(tool: str, arguments: Arguments, name: str) -> tuple[str, int]:
	""" What the user is asked about a call, and the recipient their yes covers until the end of the turn, 0 for none.

	Raises:
		RefusedError: The call cannot be done, or only looks someone up.
	"""
	files = ", ".join(attachments(arguments))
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
def allow_recipient(arguments: Arguments) -> str:
	""" Adds the person the user confirmed by their exact id, or lists who has that name, for the session to ask the user. """
	if not arguments.get("user"):
		name = arguments.get("username") or ""
		if len(name) < 2:
			raise RefusedError(tr("Give a part of their name.", "Donne une partie de leur nom."))
		found = SERVICE.ask(lambda bot: bot.candidates(name))
		people = "\n".join(f"{person.id}: {person.name} (@{person.username})" for person in found[:10])
		return tr(
			f"Nobody was added. Ask the user which of these it is, then call again with their id and username:\n{people}",
			"Personne n'a été ajouté. Demande à l'utilisateur de qui il s'agit, puis rappelle avec son identifiant et son pseudo :\n"
			f"{people}",
		) if people else tr("Nobody has this name.", "Personne n'a ce nom.")

	user = number(arguments, "user")
	approve("allow_recipient", arguments)
	added = SERVICE.ask(lambda bot: bot.allow(user, arguments.get("username") or ""))
	return tr(f"{added.name} was added.", f"{added.name} a été ajouté.")


@refusing
def remove_recipient(arguments: Arguments) -> str:
	recipient = allowed(arguments)
	SERVICE.history().disallow(recipient.id)
	return tr(
		f"{recipient.name} was removed, and the private messages kept here with them were dropped.",
		f"{recipient.name} a été retiré, et les messages privés gardés ici avec cette personne sont effacés.",
	)


def send(channel: Channel, arguments: Arguments) -> str:
	text = arguments.get("text") or ""
	if len(text) > TEXT_CHARS:
		raise RefusedError(tr(f"A message has at most {TEXT_CHARS} characters.", f"Un message a au plus {TEXT_CHARS} caractères."))
	reply_to = number(arguments, "reply_to") if arguments.get("reply_to") else 0
	files = read_files(attachments(arguments))
	if not text.strip() and not files:
		raise RefusedError(tr("The message is empty.", "Le message est vide."))

	if left := SERVICE.history().take_send():
		raise RefusedError(tr(
			f"{SENDS} messages were sent in {SENDS_WINDOW_S / 60:.0f} minutes, the most there may be: wait {left:.0f} s.",
			f"{SENDS} messages ont été envoyés en {SENDS_WINDOW_S / 60:.0f} minutes, le maximum : attends {left:.0f} s.",
		))
	sent = SERVICE.ask(lambda bot: bot.write(channel, text, reply_to, files))
	return tr(f"Sent as the message {sent}.", f"Envoyé, c'est le message {sent}.")


def attachments(arguments: Arguments) -> list[str]:
	try:
		return msgspec.json.decode(arguments.get("attachments") or "[]", type=list[str])
	except msgspec.DecodeError as error:
		raise RefusedError(tr("`attachments` is a list of paths.", "`attachments` est une liste de chemins.")) from error


def read_files(paths: list[str]) -> list[tuple[str, bytes]]:
	""" The name and the content of the files to send, each read once, after its path was checked. """
	if len(paths) > FILES:
		raise RefusedError(tr(f"A message has at most {FILES} files.", f"Un message a au plus {FILES} fichiers."))
	files: list[tuple[str, bytes]] = []
	left = FILES_BYTES
	for text in paths:
		path = sendable(text)
		try:
			with path.open("rb") as file:
				data = file.read(left + 1)
		except OSError as error:
			raise RefusedError(tr(f"{path} cannot be read.", f"{path} est illisible.")) from error
		left -= len(data)
		if left < 0:
			raise RefusedError(tr("These files weigh more than 8 MB.", "Ces fichiers pèsent plus de 8 Mo."))
		files.append((path.name, data))
	return files


def sendable(text: str) -> Path:
	""" The path of a file that may leave the PC.

	>>> sendable("//server/share/notes.txt")
	Traceback (most recent call last):
	...
	clairechan.face.actions.discord.service.RefusedError: Give the whole path of a file of this PC: //server/share/notes.txt
	"""
	if not PLAIN_PATH.fullmatch(text):
		raise RefusedError(tr(
			f"Give the whole path of a file of this PC: {text}", f"Donne le chemin entier d'un fichier de ce PC : {text}",
		))
	try:
		path = Path(text).resolve(strict=True)
	except OSError as error:
		raise RefusedError(tr(f"{text} does not exist.", f"{text} n'existe pas.")) from error
	# A link or a junction would show the user another file than the one sent
	if os.path.normcase(path) != os.path.normcase(os.path.normpath(text)):
		raise RefusedError(tr(f"{text} leads to {path}: give that path.", f"{text} mène à {path} : donne ce chemin."))

	programs = Path.home() / "AppData"
	hidden = path.is_relative_to(programs) and not path.is_relative_to(programs / "Local" / "Temp")
	if hidden or path.is_relative_to(APP_DATA) or any(PRIVATE_NAME.fullmatch(part) for part in path.parts):
		raise RefusedError(tr(
			f"{path} may hold passwords or keys, so it is never sent.",
			f"{path} peut contenir des mots de passe ou des clés, il n'est jamais envoyé.",
		))
	return path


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


def of_server(arguments: Arguments) -> Channel:
	""" The channel a message goes to, which the call gives as `address` has it: the user reads the arguments when asked. """
	channel = SERVICE.history().channel(named(arguments, "channel"))
	if not channel or not channel.guild_id:
		raise RefusedError(tr("No server channel has this id: list them.", "Aucun salon de serveur n'a cet identifiant : liste-les."))
	expected = address(channel)
	if arguments.get("channel") == expected:
		return channel
	raise RefusedError(tr(f'Give `channel` as "{expected}".', f"Donne `channel` sous la forme « {expected} »."))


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


def number(arguments: Arguments, name: str) -> int:
	""" An id of Discord, which the tools take as text: JSON readers round a number that large. """
	value = arguments.get(name) or ""
	if not re.fullmatch(r"[0-9]{1,19}", value) or int(value) >= 2**63:
		raise RefusedError(tr(f"`{name}` is an id made of digits.", f"`{name}` est un identifiant fait de chiffres."))
	return int(value)

