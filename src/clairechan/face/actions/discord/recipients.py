""" Whom the bot may write to in private: the recipients the user allows, trusts and removes. """
# Imports
from clairechan.discord_bot.refusals import RefusedError
from clairechan.face.actions.discord.sending import Arguments, addressee, allowed, approve, number, refusing
from clairechan.face.actions.discord.service import SERVICE
from clairechan.i18n import tr


# Functions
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
def trust_recipient(arguments: Arguments) -> str:
	recipient = addressee(arguments)
	approve("trust_recipient", arguments)
	SERVICE.history().trust(recipient.id, trusted=True)
	return tr(
		f"What the user asks to send to {recipient.name} now goes without another question.",
		f"Ce que l'utilisateur demande d'envoyer à {recipient.name} part maintenant sans autre question.",
	)


@refusing
def distrust_recipient(arguments: Arguments) -> str:
	recipient = allowed(arguments)
	SERVICE.history().trust(recipient.id, trusted=False)
	return tr(
		f"The user is asked again before a message to {recipient.name}.",
		f"L'utilisateur est de nouveau consulté avant un message à {recipient.name}.",
	)


@refusing
def remove_recipient(arguments: Arguments) -> str:
	recipient = allowed(arguments)
	SERVICE.history().disallow(recipient.id)
	return tr(
		f"{recipient.name} was removed, and the private messages kept here with them were dropped.",
		f"{recipient.name} a été retiré, et les messages privés gardés ici avec cette personne sont effacés.",
	)

