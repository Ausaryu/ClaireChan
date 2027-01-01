""" Discord as the bot sees it: the few REST routes it calls and its gateway, served on the loopback to the real `discord.py`.

A route the bot has no reason to call is noted in `unexpected`: it registers no command and answers nobody by itself.
"""
# Imports
import asyncio
import itertools
import json
import threading
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from aiohttp import WSMsgType, web
from stouputils.typing import JsonDict
from waiting import WAIT_S

# Constants
TOKEN: str = "a-token"
BOT, ADA, BOB, GUILD, GENERAL, STAFF, FORUM, ROLE = range(1, 9)
""" The bot alone has the role, which Discord shows its members under. """
TEXT, DIRECT, THREAD, PRIVATE_THREAD, FORUM_KIND = 0, 1, 11, 12, 15
READ_AND_WRITE: str = str(1 << 10 | 1 << 11 | 1 << 16 | 1 << 38)
""" The permissions to view a channel, to write in it and in its threads, and to read its history. """
NAMES: dict[int, str] = {BOT: "claire", ADA: "ada", BOB: "bob"}


# Functions
def reply(data: object, status: int = 200) -> web.Response:
	""" An answer without a charset in its type, which `discord.py` would take for text. """
	return web.Response(body=json.dumps(data).encode(), content_type="application/json", status=status)


# Classes
@dataclass(frozen=True)
class Sent:
	""" A message the bot sent, with the names and contents of its files. """
	channel: int
	body: JsonDict
	files: dict[str, bytes]


class FakeDiscord:
	""" One server where the bot, Ada and Bob are. What it holds is only touched on its loop, by `do` from a test. """
	def __init__(self) -> None:
		self.numbers = itertools.count(1000)
		self.app_owner: int = ADA
		""" Who owns the application of the bot. """
		self.rooms: dict[int, JsonDict] = {
			GENERAL: self.room(GENERAL, "general"), STAFF: self.room(STAFF, "staff"),
			FORUM: self.room(FORUM, "ideas", FORUM_KIND),
		}
		self.rooms[STAFF]["permission_overwrites"] = [{"id": str(GUILD), "type": 0, "allow": "0", "deny": READ_AND_WRITE}]
		self.said: dict[int, list[JsonDict]] = {room: [] for room in self.rooms}
		self.archived: set[int] = set()
		self.files: dict[int, bytes] = {}
		self.avatars: dict[int, bytes] = {}
		self.joined: dict[int, list[int]] = {}
		""" Who a private thread took in. """
		self.sent: list[Sent] = []
		self.pinned: list[int] = []
		self.bots = {BOT}
		self.sockets: list[web.WebSocketResponse] = []
		self.intents = 0
		self.close_code = 0
		""" What the gateway closes a bot that identifies with, 0 to accept it. """
		self.refused_intents = 0
		""" The intents its owner did not turn on, which the gateway refuses. """
		self.voice_endpoint = ""
		""" Where the bot connects to a voice channel, empty when no test expects it to. """
		self.unexpected: list[str] = []
		self.loop = asyncio.new_event_loop()
		self.thread = threading.Thread(target=self.loop.run_forever, daemon=True)
		self.thread.start()
		self.url = self.do(self.listen)

	def do[T](self, job: Callable[[], Awaitable[T]]) -> T:
		async def done() -> T:
			return await job()
		return asyncio.run_coroutine_threadsafe(done(), self.loop).result(WAIT_S)

	async def listen(self) -> str:
		app = web.Application(client_max_size=2**25)
		app.router.add_get("/users/@me", self.me)
		app.router.add_get("/oauth2/applications/@me", self.application)
		app.router.add_get("/users/{user}", self.user)
		app.router.add_post("/users/@me/channels", self.open_dm)
		app.router.add_get("/channels/{channel}", self.channel)
		app.router.add_patch("/channels/{channel}", self.change)
		app.router.add_put("/channels/{channel}/messages/pins/{message}", self.pin)
		app.router.add_get("/channels/{channel}/messages", self.messages)
		app.router.add_post("/channels/{channel}/messages", self.receive)
		app.router.add_post("/channels/{channel}/threads", self.create_post)
		app.router.add_get("/channels/{channel}/messages/{message}", self.message)
		app.router.add_get("/channels/{channel}/threads/archived/public", self.archived_threads)
		app.router.add_get("/channels/{channel}/threads/archived/private", self.no_threads)
		app.router.add_get("/channels/{channel}/users/@me/threads/archived/private", self.no_threads)
		app.router.add_get("/channels/{channel}/thread-members", self.thread_members)
		app.router.add_get("/files/{file}", self.file)
		app.router.add_get("/avatars/{user}/{file}", self.avatar)
		app.router.add_get("/embed/avatars/{file}", self.given_avatar)
		app.router.add_get("/gateway/", self.gateway)
		app.router.add_route("*", "/{path:.*}", self.other)
		self.runner = web.AppRunner(app)
		await self.runner.setup()
		site = web.TCPSite(self.runner, "127.0.0.1", 0)
		await site.start()
		return f"http://127.0.0.1:{self.runner.addresses[0][1]}"

	def close(self) -> None:
		self.do(self.runner.cleanup)
		self.loop.call_soon_threadsafe(self.loop.stop)
		self.thread.join(WAIT_S)
		self.loop.close()

	# What a test makes happen on Discord
	def say(self, author: int, text: str, channel: int = GENERAL, **more: object) -> int:
		""" Someone writes, which the bot is told if it is connected. """
		async def said() -> int:
			message = self.written(channel, author, text, **more)
			await self.tell("MESSAGE_CREATE", self.event(message))
			return int(message["id"])
		return self.do(said)

	def attach(self, name: str, kind: str, data: bytes) -> JsonDict:
		""" A file for the `attachments` of `say`. """
		number = next(self.numbers)
		self.files[number] = data
		url = f"{self.url}/files/{number}"
		return {"id": str(number), "filename": name, "size": len(data), "content_type": kind, "url": url, "proxy_url": url}

	def rename(self, name: str) -> None:
		self.do(lambda: self.tell("GUILD_UPDATE", self.guild() | {"name": name}))

	def edit(self, channel: int, message: int, text: str) -> None:
		async def edited() -> None:
			found = self.find(channel, message)
			found |= {"content": text, "edited_timestamp": "2030-01-01T00:00:00+00:00"}
			await self.tell("MESSAGE_UPDATE", self.event(found))
		self.do(edited)

	def delete(self, channel: int, message: int) -> None:
		async def deleted() -> None:
			self.said[channel].remove(self.find(channel, message))
			await self.tell("MESSAGE_DELETE", {"id": str(message), "channel_id": str(channel), "guild_id": str(GUILD)})
		self.do(deleted)

	def start_thread(self, name: str, *, archived: bool, parent: int = FORUM, joined: list[int] | None = None) -> int:
		""" A thread, private to those in `joined` when given. """
		async def started() -> int:
			number = self.thread_room(name, parent, ADA, PRIVATE_THREAD if joined is not None else THREAD, archived=archived)
			if joined is not None:
				self.joined[number] = joined
			if archived:
				self.archived.add(number)
			await self.tell("THREAD_CREATE", self.rooms[number])
			return number
		return self.do(started)

	def drop_channel(self, channel: int) -> None:
		async def dropped() -> None:
			room = self.rooms.pop(channel)
			await self.tell("THREAD_DELETE" if room["type"] in (THREAD, PRIVATE_THREAD) else "CHANNEL_DELETE", room)
		self.do(dropped)

	def hang_up(self) -> None:
		""" Cuts the gateway, for the bot to connect again. """
		async def cut() -> None:
			for socket in list(self.sockets):
				await socket.close(code=4009)
		self.do(cut)

	# What Discord holds
	def room(self, number: int, name: str, kind: int = TEXT) -> JsonDict:
		return {
			"id": str(number), "type": kind, "name": name, "position": 0, "permission_overwrites": [], "guild_id": str(GUILD),
			"last_message_id": None, "available_tags": [],
		}

	def thread_room(self, name: str, parent: int, owner: int, kind: int = THREAD, *, archived: bool = False) -> int:
		number = next(self.numbers) << 22
		self.rooms[number] = self.room(number, name, kind) | {
			"parent_id": str(parent), "owner_id": str(owner), "message_count": 0, "member_count": 1,
			"thread_metadata": {
				"archived": archived, "auto_archive_duration": 60, "locked": False,
				"archive_timestamp": "2026-01-01T00:00:00+00:00",
			},
		}
		self.said[number] = []
		return number

	def person(self, user: int) -> JsonDict:
		return {
			"id": str(user), "username": NAMES[user], "global_name": NAMES[user].title(), "discriminator": "0",
			"avatar": "a1" if user in self.avatars else None, "bot": user in self.bots,
		}

	def written(self, channel: int, author: int, text: str, **more: object) -> JsonDict:
		message: JsonDict = {
			"id": str(next(self.numbers) << 22), "channel_id": str(channel), "author": self.person(author), "content": text,
			"timestamp": "2026-01-01T00:00:00+00:00", "edited_timestamp": None, "tts": False, "mention_everyone": False,
			"mentions": [], "mention_roles": [], "attachments": [], "embeds": [], "pinned": False, "type": 0, **more,
		}
		self.said[channel].append(message)
		self.rooms[channel]["last_message_id"] = message["id"]
		return message

	def find(self, channel: int, message: int) -> JsonDict:
		return next(found for found in self.said[channel] if int(found["id"]) == message)

	def event(self, message: JsonDict) -> JsonDict:
		return message if self.rooms[int(message["channel_id"])]["type"] == DIRECT else message | {"guild_id": str(GUILD)}

	def guild(self) -> JsonDict:
		rooms = [room for room in self.rooms.values() if room["type"] not in (DIRECT, THREAD, PRIVATE_THREAD)]
		threads = [
			room for number, room in self.rooms.items() if room["type"] in (THREAD, PRIVATE_THREAD) and number not in self.archived
		]
		return {
			"id": str(GUILD), "name": "Lab", "owner_id": str(ADA), "member_count": 3, "large": False, "unavailable": False,
			"roles": [{
				"id": str(role), "name": name, "permissions": READ_AND_WRITE, "position": int(role == ROLE), "color": 0,
				"colors": {"primary_color": 0}, "hoist": role == ROLE, "managed": False, "mentionable": False,
			} for role, name in ((GUILD, "@everyone"), (ROLE, "Claire"))],
			"channels": rooms, "threads": threads, "emojis": [], "stickers": [], "features": [], "stage_instances": [],
			"members": [
				{
					"user": self.person(user), "roles": [str(ROLE)] if user == BOT else [],
					"joined_at": "2026-01-01T00:00:00+00:00", "deaf": False, "mute": False, "flags": 0,
				} for user in NAMES
			],
			"presences": [{"user": {"id": str(ADA)}, "status": "idle", "client_status": {"desktop": "idle"}, "activities": [
				{"name": "Chess", "type": 0, "created_at": 0},
			]}],
			"voice_states": [], "verification_level": 0, "default_message_notifications": 0, "explicit_content_filter": 0,
			"mfa_level": 0, "nsfw_level": 0, "premium_tier": 0, "afk_timeout": 0, "preferred_locale": "en-US",
			"system_channel_flags": 0,
		}

	# The REST routes
	async def me(self, request: web.Request) -> web.Response:
		if request.headers["Authorization"] != f"Bot {TOKEN}":
			return reply({"message": "401: Unauthorized", "code": 0}, status=401)
		return reply(self.person(BOT))

	async def application(self, _request: web.Request) -> web.Response:
		return reply({
			"id": "99", "name": "claire", "description": "", "icon": None, "bot_public": False, "bot_require_code_grant": False,
			"owner": self.person(self.app_owner), "verify_key": "", "flags": 0, "team": None,
		})

	async def user(self, request: web.Request) -> web.Response:
		user = int(request.match_info["user"])
		return reply(self.person(user)) if user in NAMES else reply({"message": "Unknown User", "code": 10013}, status=404)

	async def open_dm(self, request: web.Request) -> web.Response:
		user = int((await request.json())["recipient_id"])
		return reply(self.dm(user))

	async def open_both(self) -> None:
		self.dm(ADA)
		self.dm(BOB)

	def dm(self, user: int) -> JsonDict:
		""" The private conversation with a user, whose id is 100 more than theirs. """
		number = 100 + user
		if number not in self.rooms:
			self.rooms[number] = {
				"id": str(number), "type": DIRECT, "recipients": [self.person(user)], "last_message_id": None,
			}
			self.said[number] = []
		return self.rooms[number]

	async def channel(self, request: web.Request) -> web.Response:
		if room := self.rooms.get(int(request.match_info["channel"])):
			return reply(room)
		return reply({"message": "Unknown Channel", "code": 10003}, status=404)

	async def change(self, request: web.Request) -> web.Response:
		room, changed = self.rooms[int(request.match_info["channel"])], await request.json()
		for tag in changed.get("available_tags", []):
			tag["id"] = tag.get("id") or str(next(self.numbers))
		room |= changed
		await self.tell("THREAD_UPDATE" if room["type"] == THREAD else "CHANNEL_UPDATE", room)
		return reply(room)

	async def pin(self, request: web.Request) -> web.Response:
		self.pinned.append(int(request.match_info["message"]))
		return web.Response(status=204)

	def tags(self, post: int) -> list[str]:
		""" The names of the tags a post of the forum has. """
		names = {tag["id"]: tag["name"] for tag in self.rooms[FORUM]["available_tags"]}
		return [names[tag] for tag in self.rooms[post].get("applied_tags", [])]

	async def messages(self, request: web.Request) -> web.Response:
		""" A page of a channel, newest first, as Discord gives it for `before` and `after` alike. """
		said = self.said[int(request.match_info["channel"])]
		limit = int(request.query["limit"])
		if after := request.query.get("after"):
			page = [message for message in said if int(message["id"]) > int(after)][:limit]
		else:
			before = int(request.query.get("before", 2**63))
			page = [message for message in said if int(message["id"]) < before][-limit:]
		return reply(page[::-1])

	async def message(self, request: web.Request) -> web.Response:
		return reply(self.find(int(request.match_info["channel"]), int(request.match_info["message"])))

	async def receive(self, request: web.Request) -> web.Response:
		""" Takes a message of the bot, and tells it to every connected one, as Discord does. """
		channel = int(request.match_info["channel"])
		body, files = await self.posted(request)
		self.sent.append(Sent(channel, body, files))
		message = self.written(channel, BOT, body.get("content") or "")
		await self.tell("MESSAGE_CREATE", self.event(message))
		return reply(message)

	async def create_post(self, request: web.Request) -> web.Response:
		""" Takes a post of the bot, whose first message has the id of the post. """
		body, files = await self.posted(request)
		post = self.thread_room(body["name"], int(request.match_info["channel"]), BOT)
		self.rooms[post]["applied_tags"] = body.get("applied_tags", [])
		self.sent.append(Sent(post, body["message"], files))
		message = self.written(post, BOT, body["message"].get("content") or "", id=str(post))
		await self.tell("THREAD_CREATE", self.rooms[post])
		await self.tell("MESSAGE_CREATE", self.event(message))
		return reply(self.rooms[post] | {"message": message})

	async def posted(self, request: web.Request) -> tuple[JsonDict, dict[str, bytes]]:
		""" What the bot posts, and the names and contents of its files. """
		if request.content_type == "application/json":
			return await request.json(), {}
		form = await request.post()
		files = {part.filename: part.file.read() for part in form.values() if isinstance(part, web.FileField)}
		return json.loads(str(form["payload_json"])), files

	async def archived_threads(self, request: web.Request) -> web.Response:
		parent = request.match_info["channel"]
		threads = [room for number, room in self.rooms.items() if number in self.archived and room["parent_id"] == parent]
		return reply({"threads": threads, "members": [], "has_more": False})

	async def no_threads(self, _request: web.Request) -> web.Response:
		return reply({"message": "Missing Access", "code": 50001}, status=403)

	async def thread_members(self, request: web.Request) -> web.Response:
		thread = request.match_info["channel"]
		return reply([
			{"id": thread, "user_id": str(user), "join_timestamp": "2026-01-01T00:00:00+00:00", "flags": 0}
			for user in self.joined[int(thread)]
		])

	async def avatar(self, request: web.Request) -> web.Response:
		return web.Response(body=self.avatars[int(request.match_info["user"])])

	async def given_avatar(self, _request: web.Request) -> web.Response:
		return web.Response(body=b"given by Discord")

	async def file(self, request: web.Request) -> web.Response:
		return web.Response(body=self.files[int(request.match_info["file"])])

	async def other(self, request: web.Request) -> web.Response:
		self.unexpected.append(f"{request.method} {request.path}")
		return reply({"message": "404: Not Found", "code": 0}, status=404)

	# The gateway
	async def move_bot(self, channel: str | None) -> None:
		await self.tell("VOICE_STATE_UPDATE", {
			"guild_id": str(GUILD), "channel_id": channel, "user_id": str(BOT), "session_id": "voice", "deaf": False, "mute": False,
			"self_deaf": False, "self_mute": True, "self_video": False, "suppress": False, "request_to_speak_timestamp": None,
		})
		if channel:
			await self.tell("VOICE_SERVER_UPDATE", {"token": "t", "guild_id": str(GUILD), "endpoint": self.voice_endpoint})

	async def tell(self, event: str, data: JsonDict) -> None:
		for number, socket in enumerate(self.sockets):
			await socket.send_json({"op": 0, "s": number + 1, "t": event, "d": data})

	async def gateway(self, request: web.Request) -> web.WebSocketResponse:
		socket = web.WebSocketResponse()
		await socket.prepare(request)
		await socket.send_json({"op": 10, "d": {"heartbeat_interval": 45_000}})
		async for frame in socket:
			if frame.type is not WSMsgType.TEXT:
				break
			asked: JsonDict = json.loads(frame.data)
			match asked["op"]:
				case 1:
					await socket.send_json({"op": 11})
				case 2 if asked["d"]["intents"] & self.refused_intents:
					await socket.close(code=4014)
				case 2 if self.close_code:
					await socket.close(code=self.close_code)
				case 2:
					self.intents = asked["d"]["intents"]
					self.sockets.append(socket)
					await self.tell("READY", {
						"v": 10, "user": self.person(BOT), "guilds": [{"id": str(GUILD), "unavailable": True}], "session_id": "s",
						"resume_gateway_url": f"{self.url}/gateway/", "application": {"id": "99", "flags": 0},
					})
					await self.tell("GUILD_CREATE", self.guild())
				case 4 if self.voice_endpoint:
					await self.move_bot(asked["d"]["channel_id"])
				case 6:
					# The session is over: the bot identifies again
					await socket.send_json({"op": 9, "d": False})
				case _:
					self.unexpected.append(f"gateway {asked['op']}")
		if socket in self.sockets:
			self.sockets.remove(socket)
		return socket

