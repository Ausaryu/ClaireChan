""" Calls on the session bus of the desktop. """
# Imports
import contextlib
import logging
from collections.abc import Generator

from jeepney import DBusAddress, DBusErrorResponse, MessageType, new_method_call
from jeepney.io.blocking import DBusConnection, open_dbus_connection

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
CALL_S: float = 5.0
type Variant = tuple[str, object]
""" A value with its D-Bus type, as jeepney takes the ones of a dictionary. """


# Functions
@contextlib.contextmanager
def session_bus() -> Generator[DBusConnection]:
	connection = open_dbus_connection("SESSION")
	try:
		yield connection
	finally:
		connection.close()


def call(
	connection: DBusConnection, address: DBusAddress, method: str, signature: str = "", *values: object, wait_s: float = CALL_S,
) -> tuple[object, ...]:
	""" What a method answers.

	Raises:
		DBusErrorResponse: The desktop refused it, or has no such method.
	"""
	message = new_method_call(address, method, signature or None, values)
	reply = connection.send_and_get_reply(message, timeout=wait_s)
	if reply.header.message_type is MessageType.error:
		raise DBusErrorResponse(reply)
	body: tuple[object, ...] = reply.body
	return body


def ask(address: DBusAddress, method: str, signature: str = "", *values: object) -> tuple[object, ...] | None:
	""" The same on a connection of its own, None where this desktop cannot answer. """
	try:
		with session_bus() as connection:
			return call(connection, address, method, signature, *values)
	except (OSError, KeyError, TimeoutError, DBusErrorResponse) as error:
		LOG.info("The desktop did not answer %s: %s", method, error)
		return None

