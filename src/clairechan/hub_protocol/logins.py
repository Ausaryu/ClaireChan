""" What the hub and a runner tell each other of its accounts: those it has, the one to use, and the logins started from a client. """
# Imports
import msgspec

from clairechan.conversations.rotation import Rotation


# Classes
class Accounts(msgspec.Struct, frozen=True, tag_field="kind", tag="accounts", omit_defaults=True):
	""" The accounts the runner's new conversations may go to, told as it connects. """
	names: list[str]
	labels: dict[str, str] = {}
	models: dict[str, list[str]] = {}
	""" The models its Codex account offers, which the hub offers in place of Claude's, none when it runs Claude. """
	versions: dict[str, str] = {}
	""" The version each alias of Claude's models resolves to on that machine, such as 5.6 for `opus`. """
	in_use: str = ""
	""" The Claude account its turns go to, empty when they do not change accounts by themselves. """
	codex_in_use: str = ""
	""" The ChatGPT one, likewise. """
	logins: dict[str, str] = {}
	""" The address each account is signed in with, where it is known. """
	terminals: dict[str, bool] = {}
	""" The addresses its terminals can go to, the one they are signed in with being true. None without claude-swap. """


class Prefer(msgspec.Struct, frozen=True, tag_field="kind", tag="prefer", omit_defaults=True):
	""" The account the user picked for new conversations, which leave it as the `rotation` says. Empty for the runner's first. """
	account: str
	picked: bool = False
	""" Whether the user just picked it, rather than the hub telling it again. """
	rotation: Rotation | None = None
	""" None for the defaults. """

	@property
	def kept(self) -> Rotation:
		return self.rotation or Rotation()


class SignIn(msgspec.Struct, frozen=True, tag_field="kind", tag="sign_in"):
	""" The hub asks this machine to start a fresh provider login, or forwards its single-use code. """
	request: str
	engine: str
	name: str
	code: str = ""
	email: str = ""
	""" The address its login page is filled in with, when the account is known from another machine. """


class SignInStatus(msgspec.Struct, frozen=True, tag_field="kind", tag="sign_in_status"):
	""" Transient instructions returned to the device which requested sign-in. """
	request: str
	status: str
	url: str = ""
	code: str = ""

