""" The accounts of the machines, as the hub tells its clients. """
# Imports
import msgspec

from clairechan.conversations.rotation import Rotation


# Classes
class Elsewhere(msgspec.Struct, frozen=True):
	""" An account of another machine, under the name it has there. """
	engine: str
	name: str
	email: str


class Accounts(msgspec.Struct, frozen=True, tag_field="kind", tag="accounts", omit_defaults=True):
	""" The accounts the connected runners' new conversations may go to, and the one the user picked, empty for none. """
	names: list[str]
	preferred: str
	by_runner: dict[str, list[str]] = {}
	labels: dict[str, str] = {}
	models: dict[str, dict[str, list[str]]] = {}
	""" The models each runner of a Codex account offers, by runner. """
	versions: dict[str, dict[str, str]] = {}
	""" The version each alias of Claude's models resolves to, by runner. """
	in_use: dict[str, str] = {}
	""" The Claude account the turns of each runner go to, of those that change accounts by themselves. """
	codex_in_use: dict[str, str] = {}
	""" The ChatGPT one, likewise. """
	rotation: Rotation | None = None
	""" When and how they do, None for the defaults. """
	logins: dict[str, dict[str, str]] = {}
	""" The address of each account, by runner. """
	terminals: dict[str, dict[str, bool]] = {}
	""" The addresses the terminals of each runner can go to, the one they are signed in with being true. """
	missing: dict[str, list[Elsewhere]] = {}
	""" The accounts other machines are signed in to and each connected one is not. """

