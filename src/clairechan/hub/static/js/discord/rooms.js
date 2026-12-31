// @ts-check

import { $, element } from "../dom.js";
import { moment, t, when } from "../i18n.js";

// The conversations on the left of the Discord page: the forums of the PC's Discord menu above, then every other channel
// the bot sees in a section that starts folded, and the private messages below

/** @typedef {{ id: string, server: string, server_id: string, name: string, kind: string, parent: string, newest: string }} Room */
/** @typedef {{ rooms: Room[], private: boolean, online: boolean, members?: boolean, forums?: string[] | null }} Listing */

const EPOCH_MS = 1_420_070_400_000;
/** What the list was last drawn from, so that it keeps its place and its focus while nothing changed */
let shown = "";
/** What the hidden channels are folded under, beside the threads folded under the id of their channel */
const HIDDEN = "hidden";
/** @type {Map<string, boolean>} What the user unfolded or folded */
const unfolded = new Map();

/**
 * @param {Listing} listing
 * @param {string} current the conversation being read
 * @param {(room: string) => void} open
 * @param {Record<string, number>} unread how many private messages wait in each conversation
 */
export function drawRooms(listing, current, open, unread = {}) {
	const key = document.documentElement.lang + JSON.stringify([listing.rooms, listing.private, listing.forums]);
	if (key !== shown) {
		shown = key;
		const zones = [$("discord-servers"), $("discord-letters")];
		const places = zones.map((zone) => zone.scrollTop);
		const focused = document.activeElement?.closest("#discord-rooms [data-room]")?.getAttribute("data-room");
		zones[0].replaceChildren(...drawChannels(listing, open));
		zones[1].replaceChildren(...drawLetters(listing, open));
		zones.forEach((zone, index) => { zone.scrollTop = places[index]; });
		if (focused) rowOf(focused)?.focus();
	}
	for (const row of document.querySelectorAll("#discord-letters .discord-room")) {
		const count = unread[row.getAttribute("data-room")] || 0;
		row.querySelector(".discord-unread")?.remove();
		if (count) row.firstElementChild.after(element("b", "discord-unread", String(count)));
	}
	const before = document.querySelector("#discord-rooms [aria-current]");
	if (before?.getAttribute("data-room") === current) return;
	before?.removeAttribute("aria-current");
	const row = rowOf(current);
	row?.setAttribute("aria-current", "true");
	for (let folded = row?.closest("details"); folded; folded = folded.parentElement.closest("details")) folded.open = true;
	row?.scrollIntoView({ block: "nearest" });
}

/**
 * @param {string} room
 * @returns {HTMLElement | null}
 */
const rowOf = (room) => (room ? document.querySelector(`#discord-rooms [data-room="${CSS.escape(room)}"]`) : null);

/**
 * @param {Listing} listing
 * @param {(room: string) => void} open
 */
function drawChannels({ rooms, forums }, open) {
	const channels = rooms.filter((room) => room.server && !threadOf(room));
	if (!channels.length) return [element("p", "live-note", t("discordNoServer"))];
	if (!forums) return drawServers(rooms, channels, open);
	const chosen = channels.filter(({ id }) => forums.includes(id));
	const others = channels.filter(({ id }) => !forums.includes(id));
	const nodes = chosen.length ? drawServers(rooms, chosen, open) : [element("p", "live-note", t("discordNoForum"))];
	if (others.length) nodes.push(drawFold(HIDDEN, "discord-hidden", t("discordHidden"), others.length, false, drawServers(rooms, others, open)));
	return nodes;
}

/**
 * @param {Room[]} rooms
 * @param {Room[]} some the channels to show, under the name of their server
 * @param {(room: string) => void} open
 */
function drawServers(rooms, some, open) {
	return [...new Map(some.map(({ server_id, server }) => [server_id, server]))].flatMap(([id, name]) => {
		const channels = byNewest(rooms, some.filter((room) => room.server_id === id));
		return [
			element("h2", "", name),
			...channels.filter(({ kind }) => kind === "forum").map((forum) => drawThreads(rooms, forum, open)),
			...channels.filter(({ kind }) => kind !== "forum").flatMap((room) => (
				threadsOf(rooms, room).length ? [drawRow(rooms, room, open), drawThreads(rooms, room, open)] : [drawRow(rooms, room, open)]
			)),
		];
	});
}

/**
 * @param {Listing} listing
 * @param {(room: string) => void} open
 */
function drawLetters(listing, open) {
	const letters = byNewest(listing.rooms, listing.rooms.filter(({ server }) => !server));
	const nodes = [element("h2", "", t("discordPrivate")), ...letters.map((room) => drawRow(listing.rooms, room, open))];
	if (!listing.private || !letters.length) nodes.push(element("p", "live-note", t(listing.private ? "discordNoPrivate" : "discordPrivateOff")));
	return nodes;
}

/**
 * The posts of a forum, under its name, or the threads of a channel
 * @param {Room[]} rooms
 * @param {Room} room
 * @param {(room: string) => void} open
 */
function drawThreads(rooms, room, open) {
	const forum = room.kind === "forum";
	const threads = byNewest(rooms, threadsOf(rooms, room));
	const rows = threads.map((thread) => drawRow(rooms, thread, open));
	return drawFold(room.id, "discord-threads", forum ? label(room) : t("discordThreads"), threads.length, forum, rows);
}

/**
 * @param {string} key what remembers whether the user unfolded it
 * @param {string} name its class
 * @param {string} title
 * @param {number} count
 * @param {boolean} opened whether it starts unfolded
 * @param {HTMLElement[]} nodes
 */
function drawFold(key, name, title, count, opened, nodes) {
	const box = element("details", name);
	const summary = element("summary");
	summary.append(element("span", "", title), element("small", "", String(count)));
	box.open = unfolded.get(key) ?? opened;
	box.ontoggle = () => unfolded.set(key, box.open);
	box.append(summary, ...nodes);
	return box;
}

/**
 * @param {Room[]} rooms
 * @param {Room} room
 * @param {(room: string) => void} open
 */
export function drawRow(rooms, room, open) {
	const button = element("button", "discord-room");
	const last = newest(rooms, room);
	button.type = "button";
	button.dataset.room = room.id;
	button.title = label(room);
	button.onclick = () => open(room.id);
	button.append(element("span", "", label(room)));
	if (last) {
		const time = element("time", "", when(last));
		time.title = moment(last);
		button.append(time);
	}
	return button;
}

/** @param {Room} room */
export const label = (room) => (room.server && !threadOf(room) ? `#${room.name}` : room.name);

/** @param {Room} room */
const threadOf = (room) => room.kind.endsWith("thread");

/**
 * @param {Room[]} rooms
 * @param {Room} room
 */
export const threadsOf = (rooms, room) => rooms.filter((thread) => threadOf(thread) && thread.parent === room.id);

/**
 * @param {Room[]} rooms
 * @param {Room[]} some
 */
export const byNewest = (rooms, some) => (
	some.map((room) => ({ room, last: newest(rooms, room) })).sort((a, b) => b.last - a.last).map(({ room }) => room)
);

/**
 * When something was last written in a channel or its threads, in seconds, which the id of a message tells
 * @param {Room[]} rooms
 * @param {Room} room
 */
function newest(rooms, room) {
	const last = Math.max(...[room, ...threadsOf(rooms, room)].map((each) => Number(BigInt(each.newest) >> 22n)));
	return last && (last + EPOCH_MS) / 1000;
}
