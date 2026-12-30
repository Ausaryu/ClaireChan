// @ts-check

import { state } from "../state.js";
import { $, element } from "../dom.js";
import { moment, t } from "../i18n.js";
import { api, reason } from "../hub.js";
import { showPage } from "../conversations.js";
import { nameTab } from "../address.js";
import { drawMessage } from "./message.js";

// The Discord page, which only reads: the channels the user's bot sees, or the messages of one, or those a search found.
// The PC keeps them all and answers each time, so that nothing shows while it is off but what the page already had

/** @typedef {{ id: string, server: string, server_id: string, name: string, kind: string, parent: string, newest: string }} Room */
/** @typedef {import("./message.js").Message} Message */

const EPOCH_MS = 1_420_070_400_000;
const PAGE = 50;
/** @type {HTMLInputElement} */
const FIELD = $("discord-words");

/** @type {{ rooms: Room[], private: boolean, online: boolean } | null} */
let listing = null;
/** @type {Message[]} */
let messages = [];
let read = false;
let more = false;
let words = "";
/** The message a search result opened the channel at */
let aimed = "";
let error = "";
let asks = 0;
/** @type {Map<string, HTMLElement>} The messages drawn, by all they show, so that a picture opened in one stays there */
let drawn = new Map();

export function wireDiscord() {
	$("open-discord").onclick = () => showDiscord();
	$("close-discord").onclick = () => {
		if (words) search("");
		else if (state.discord) showDiscord();
		else showPage("", "leave");
	};
	$("discord-again").onclick = () => showDiscord(state.discord);
	$("discord-search").onsubmit = (event) => {
		event.preventDefault();
		search(FIELD.value.trim());
		FIELD.blur();
	};
	document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
}

/**
 * Shows the page on a channel, at its last messages or at one of them, or on the list of channels without one
 * @param {string} [room]
 * @param {string} [message]
 */
export function showDiscord(room = "", message = "") {
	state.discord = /^\d+$/.test(room) ? room : "";
	aimed = message;
	showPage("discord");
	search("");
}

/** What the page shows is asked again when it comes back, but what the user went to find stays */
export function refresh() {
	if (state.page !== "discord") return;
	error = "";
	if (words || aimed || messages.length > PAGE) list();
	else ask();
}

/** @param {string} wanted */
function search(wanted) {
	words = wanted;
	FIELD.value = wanted;
	messages = [];
	drawn = new Map();
	read = more = false;
	error = "";
	draw();
	ask();
}

function ask() {
	list();
	if (state.discord || words) load();
}

async function list() {
	try {
		if (state.runners.includes("pc")) listing = await (await api("/api/discord/rooms")).json();
	} catch (failure) {
		error = reason(failure);
	}
	draw();
}

/** @param {string} [before] the message whose older ones are asked for, else the last ones */
async function load(before = "") {
	if (!state.runners.includes("pc")) return;
	const asked = ++asks;
	const from = before || (aimed && !words ? String(BigInt(aimed) + 1n) : "0");
	const body = $("discord-body");
	const bottom = body.scrollHeight - body.scrollTop;
	const first = !read;
	try {
		const query = new URLSearchParams({ room: state.discord || "0", before: from, words });
		const page = await (await api(`/api/discord/messages?${query}`)).json();
		// The user went elsewhere meanwhile
		if (asked !== asks) return;
		messages = before ? [...page.messages, ...messages] : page.messages;
		more = page.more;
		read = true;
	} catch (failure) {
		if (asked !== asks) return;
		error = reason(failure);
	}
	draw();
	if (words) return;
	// A channel opens on its last message, and what is read stays in place as older ones come above it
	if (first) body.scrollTop = body.scrollHeight;
	else if (before) body.scrollTop = body.scrollHeight - bottom;
}

function draw() {
	if (state.page !== "discord") return;
	const room = listing?.rooms.find(({ id }) => id === state.discord);
	$("discord-title").textContent = room ? label(room) : t("discord");
	FIELD.placeholder = t(room ? "discordSearchRoom" : "discordSearch");
	nameTab();
	const off = !state.runners.includes("pc");
	$("discord-told").textContent = off ? t("discordPcOff") : error || (listing && !listing.online ? t("discordOffline") : "");
	if (words) $("discord-body").replaceChildren(...drawFound());
	else if (state.discord) $("discord-body").replaceChildren(...drawRoom());
	else $("discord-body").replaceChildren(...drawList());
}

function drawList() {
	if (!listing) return [];
	const servers = new Map(listing.rooms.filter(({ server }) => server).map(({ server_id, server }) => [server_id, server]));
	const sections = [...servers].map(([id, name]) => (
		drawSection(name, listing.rooms.filter((room) => room.server_id === id && !threadOf(room)))
	));
	const alone = listing.rooms.filter(({ server }) => !server);
	const letters = drawSection(t("discordPrivate"), alone);
	if (!listing.private || !alone.length) letters.append(element("p", "live-note", t(listing.private ? "discordNoPrivate" : "discordPrivateOff")));
	if (!servers.size) sections.push(element("p", "live-note", t("discordNoServer")));
	return [...sections, letters];
}

/**
 * @param {string} name
 * @param {Room[]} rooms
 */
function drawSection(name, rooms) {
	const section = element("section", "discord-server");
	section.append(element("h2", "", name), drawCards(rooms));
	return section;
}

/** @param {Room[]} rooms */
function drawCards(rooms) {
	const cards = element("div", "table-cards");
	cards.append(...rooms.map((room) => ({ room, last: newest(room) })).sort((a, b) => b.last - a.last).map(({ room, last }) => {
		const threads = threadsOf(room).length;
		const button = /** @type {HTMLButtonElement} */ (element("button", "table-open"));
		button.type = "button";
		button.onclick = () => showDiscord(room.id);
		button.append(element("strong", "", label(room)), element("time", "", last ? moment(last) : ""));
		if (threads) button.append(element("span", "table-names", t(room.kind === "forum" ? "discordPosts" : "discordThreads", threads)));
		const card = element("div", "table-card");
		card.append(button);
		return card;
	}));
	return cards;
}

function drawRoom() {
	const room = listing?.rooms.find(({ id }) => id === state.discord);
	const threads = room ? threadsOf(room) : [];
	/** @type {HTMLElement[]} */
	const nodes = [];
	if (threads.length) {
		const forum = room.kind === "forum";
		const box = /** @type {HTMLDetailsElement} */ ($("discord-threads") || element("details", "discord-threads"));
		if (!box.id) box.open = forum;
		box.id = "discord-threads";
		box.replaceChildren(element("summary", "", t(forum ? "discordPosts" : "discordThreads", threads.length)), drawCards(threads));
		nodes.push(box);
	}
	if (more) nodes.push(action("discordOlder", () => load(messages[0].id)));
	nodes.push(...messages.map(drawOne));
	if (read && !messages.length && !threads.length) nodes.push(element("p", "live-note", t("discordEmpty")));
	if (aimed) nodes.push(action("discordLatest", () => showDiscord(state.discord)));
	return nodes;
}

// What a search found, the last written first, each one opening its channel there
function drawFound() {
	/** @type {HTMLElement[]} */
	const nodes = [...messages].reverse().map((message) => {
		const room = listing?.rooms.find(({ id }) => id === message.room);
		const box = element("div", "discord-found");
		const open = action("discordGo", () => showDiscord(message.room, message.id));
		open.textContent = room ? [room.server, label(room)].filter(Boolean).join(" · ") : t("discordGo");
		box.append(open, drawOne(message));
		return box;
	});
	if (read && !messages.length) nodes.push(element("p", "live-note", t("discordNothing")));
	if (more) nodes.push(action("discordOlder", () => load(messages[0].id)));
	return nodes;
}

/** @param {Message} message */
function drawOne(message) {
	const people = new Map(messages.map(({ author, name }) => [author, name]));
	const rooms = new Map(listing?.rooms.map(({ id, name }) => [id, name]));
	const answered = messages.find(({ id }) => id === message.reply_to)?.name || (message.reply_to === "0" ? "" : t("discordSomeone"));
	const fresh = drawMessage(message, { people, rooms, answered });
	fresh.classList.toggle("aimed", message.id === aimed);
	const key = fresh.outerHTML;
	const node = drawn.get(key) || fresh;
	drawn.set(key, node);
	return node;
}

/**
 * @param {string} word
 * @param {() => void} act
 */
function action(word, act) {
	const button = /** @type {HTMLButtonElement} */ (element("button", "live-action", t(word)));
	button.type = "button";
	button.onclick = act;
	return button;
}

/** @param {Room} room */
const label = (room) => (room.server && !threadOf(room) ? `#${room.name}` : room.name);

/** @param {Room} room */
const threadOf = (room) => room.kind.endsWith("thread");

/** @param {Room} room */
const threadsOf = (room) => listing.rooms.filter((thread) => threadOf(thread) && thread.parent === room.id);

/**
 * When something was last written in a channel or its threads, in seconds, which the id of a message tells
 * @param {Room} room
 */
function newest(room) {
	const last = Math.max(...[room, ...threadsOf(room)].map((each) => Number(BigInt(each.newest) >> 22n)));
	return last && (last + EPOCH_MS) / 1000;
}
