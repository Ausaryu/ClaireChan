from enum import Enum, IntEnum
from typing import Any

class MessageType(Enum):
	method_call = 1
	method_return = 2
	error = 3
	signal = 4

class HeaderFields(IntEnum):
	path = 1
	interface = 2
	member = 3
	error_name = 4
	reply_serial = 5
	destination = 6
	sender = 7
	signature = 8
	unix_fds = 9

class Header:
	message_type: MessageType
	fields: dict[HeaderFields, object]

class Message:
	header: Header
	body: tuple[Any, ...]

class DBusAddress:
	object_path: str
	bus_name: str | None
	interface: str | None
	def __init__(self, object_path: str, bus_name: str | None = None, interface: str | None = None) -> None: ...
	def with_interface(self, interface: str | None) -> DBusAddress: ...

class DBusErrorResponse(Exception):
	name: str
	data: tuple[object, ...]
	def __init__(self, msg: Message) -> None: ...

class MatchRule:
	def __init__(self, *, type: str | None = None, sender: str | None = None) -> None: ...
	def serialise(self) -> str: ...

# A generator of messages, which every call takes in the place of an address
message_bus: DBusAddress

def new_method_call(
	remote_obj: DBusAddress, method: str, signature: str | None = None, body: tuple[object, ...] = (),
) -> Message: ...
