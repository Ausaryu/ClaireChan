""" Her shortcuts, held from any window: the desktop itself watches them, once the user agreed in its own dialog.

Wayland lets no program read the keyboard of another one, so each process asks the GlobalShortcuts portal for its own.
"""
# Imports
import logging
import secrets
import threading
import time
from functools import cache

from jeepney import DBusAddress, DBusErrorResponse, HeaderFields, MatchRule, Message, MessageType, message_bus
from jeepney.io.blocking import DBusConnection
from stouputils.typing import is_generic_instance

from clairechan.i18n import tr
from clairechan.linux import keys as key_codes
from clairechan.linux.bus import Variant, call, session_bus
from clairechan.linux.programs import APP_ID

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
DESKTOP: str = "org.freedesktop.portal.Desktop"
OBJECT: str = "/org/freedesktop/portal/desktop"
PORTAL: DBusAddress = DBusAddress(OBJECT, DESKTOP, "org.freedesktop.portal.GlobalShortcuts")
REGISTRY: DBusAddress = DBusAddress(OBJECT, DESKTOP, "org.freedesktop.host.portal.Registry")
ANSWER_S: float = 300.0
""" How long the user has to agree to the shortcuts in the dialog of their desktop. """
LOOK_S: float = 0.25
""" How late a shortcut changed in her menu is seen. """
RETRY_S: float = 30.0
DICTATE: str = "dictate"
TALK_SLOT: int = 0


# Classes
class Shortcuts:
	""" What this process asked for by slot, and which of them are held now. """

	def __init__(self) -> None:
		self.wanted: dict[int, tuple[int, ...]] = {}
		self.active: set[str] = set()
		""" The ids of the shortcuts held. """
		self.thread: threading.Thread | None = None

	def held(self, keys: tuple[int, ...], slot: int) -> bool:
		if self.wanted.get(slot, ()) != keys:
			self.wanted = self.wanted | {slot: keys}
		if keys and self.thread is None:
			self.thread = threading.Thread(target=self.follow, daemon=True, name="shortcuts")
			self.thread.start()
		return any(each in self.active for each in ids(slot, keys))

	def dictating(self) -> bool:
		return any(each.startswith(DICTATE) for each in self.active)

	def follow(self) -> None:
		""" Has the desktop watch the shortcuts, asking it again each time one of them changes. """
		while True:
			asked = self.wanted
			try:
				with session_bus() as connection:
					self.watch(connection, asked)
			except (OSError, TimeoutError, DBusErrorResponse) as error:
				LOG.warning("The desktop does not hold her shortcuts: %s", error)
				# Nothing tells their release any more
				self.active = set()
				time.sleep(RETRY_S)
			self.active = set()

	def watch(self, connection: DBusConnection, asked: dict[int, tuple[int, ...]]) -> None:
		call(connection, message_bus, "AddMatch", "s", MatchRule(type="signal", sender=DESKTOP).serialise())
		register(connection)
		bind(connection, [shortcut for slot, keys in asked.items() for shortcut in described(slot, keys)])
		while self.wanted == asked:
			try:
				message = connection.receive(timeout=LOOK_S)
			except TimeoutError:
				continue
			self.hear(message)

	def hear(self, message: Message) -> None:
		member = message.header.fields.get(HeaderFields.member)
		if message.header.message_type is MessageType.signal and member in ("Activated", "Deactivated"):
			shortcut = str(message.body[1])
			self.active = self.active | {shortcut} if member == "Activated" else self.active - {shortcut}


# Functions
@cache
def shortcuts() -> Shortcuts:
	return Shortcuts()


def ids(slot: int, keys: tuple[int, ...]) -> tuple[str, ...]:
	""" The names the desktop keeps the shortcuts under: other keys are another shortcut, which it asks the user about again.

	>>> ids(0, (0x20,)), ids(1, (0x20,)), ids(0, (0x11, 0x20))
	(('talk-32', 'dictate-32'), ('close-32',), ('talk-17-32',))
	"""
	name = "-".join(map(str, keys))
	if slot != TALK_SLOT:
		return (f"close-{name}",)
	return (f"talk-{name}",) if 0x11 in keys else (f"talk-{name}", f"{DICTATE}-{name}")


def described(slot: int, keys: tuple[int, ...]) -> list[tuple[str, dict[str, Variant]]]:
	""" The shortcuts of a slot as the portal takes them. """
	if not keys:
		return []
	if not key_codes.trigger(keys):
		LOG.warning("The desktop holds no shortcut without one key besides Ctrl, Shift, Alt and Super")
		return []
	texts = (tr("Close her bubble", "Fermer sa bulle"),) if slot != TALK_SLOT else (
		tr("Hold to talk to her", "Maintenir pour lui parler"), tr("Hold to dictate", "Maintenir pour dicter"),
	)
	pressed = [key_codes.trigger((0x11, *keys) if each.startswith(DICTATE) else keys) for each in ids(slot, keys)]
	return [
		(each, {"description": ("s", text), "preferred_trigger": ("s", trigger)})
		for each, text, trigger in zip(ids(slot, keys), texts, pressed, strict=False)
	]


def register(connection: DBusConnection) -> None:
	""" Tells the desktop which application asks, by the name of its launcher. """
	try:
		call(connection, REGISTRY, "Register", "sa{sv}", APP_ID, {})
	except DBusErrorResponse as error:
		LOG.info("The portal does not know her launcher: %s", error)


def bind(connection: DBusConnection, wanted: list[tuple[str, dict[str, Variant]]]) -> None:
	if not wanted:
		return
	token = secrets.token_hex(8)
	created = answered(connection, PORTAL, "CreateSession", "a{sv}", {"session_handle_token": ("s", token)})
	session = str(created["session_handle"][1])
	answered(connection, PORTAL, "BindShortcuts", "oa(sa{sv})sa{sv}", session, wanted, "", {})


def answered(
	connection: DBusConnection, portal: DBusAddress, method: str, signature: str, *values: object, wait_s: float = ANSWER_S,
) -> dict[str, Variant]:
	""" What the portal answers a request, which comes later as a signal.

	Raises:
		OSError: The user refused, or closed the dialog.
	"""
	*before, options = values
	assert is_generic_instance(options, dict[str, tuple[str, object]])
	(request,) = call(connection, portal, method, signature, *before, options | {"handle_token": ("s", secrets.token_hex(8))})
	deadline = time.monotonic() + wait_s
	while (left := deadline - time.monotonic()) > 0:
		message = connection.receive(timeout=left)
		fields = message.header.fields
		if fields.get(HeaderFields.member) == "Response" and fields.get(HeaderFields.path) == request:
			code, results = message.body
			if code:
				raise OSError(f"{method} was refused ({code})")
			return dict(results)
	raise TimeoutError(method)

