// @ts-check

import { state } from "../state.js";
import { $, element } from "../dom.js";
import { t } from "../i18n.js";
import { api, reason } from "../hub.js";
import { showPage } from "../conversations.js";
import { nameTab } from "../address.js";
import { showActs } from "./acts.js";
import { drawMessage } from "./message.js";
import { watchFaces } from "./faces.js";
import { showMembers } from "./members.js";
import { bot, choose, reachable, readBot } from "./bot.js";
import { showPlug } from "./plug.js";
import { showSettings, wireSettings } from "./settings.js";
import { showWrite, wireWrite } from "./write.js";
import { byNewest, drawRooms, drawRow, label, threadsOf } from "./rooms.js";

// The Discord page: the conversations the user's bot sees, the messages of one or those a search found, and who reads it.
// The machine where the bot runs keeps them all and answers each time. That of the server also writes, and is plugged to Claire

/** @typedef {import("./message.js").Message} Message */

const PAGE = 50;
/** The messages one person writes within this time of one another go under one name */
const TOGETHER_S = 420;
/** How wide the page is, in pixels, for the messages to stand beside the conversations, and the members beside both */
const PAIR = 620;
const WIDE = 900;
/** @type {HTMLInputElement} */
const FIELD = $("discord-words");

/** @type {import("./rooms.js").Listing | null} */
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
/** Whether the members show, as the user last asked: null until then, which shows them where there is room */
/** @type {boolean | null} */
let peopled = null;
/** @type {Map<string, HTMLElement>} The messages drawn, by all they show, so that a picture opened in one stays there */
let drawn = new Map();

export function wireDiscord() {
	$("open-discord").onclick = () => showDiscord();
	$("close-discord").onclick = back;
	$("discord-again").onclick = refresh;
	$("discord-who").onclick = () => {
		peopled = !peopleShow();
		arrange(true);
	};
	$("discord-search").onsubmit = (event) => {
		event.preventDefault();
		search(FIELD.value.trim());
		FIELD.blur();
	};
	wireSettings(showDiscord, draw);
	wireWrite((failure = "") => {
		error = failure;
		if (failure) draw();
		else refresh();
	});
	document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
	new ResizeObserver(() => arrange(false)).observe($("discord"));
}

const wide = () => $("discord").clientWidth >= WIDE;
const alone = () => $("discord").clientWidth < PAIR;

/** Whether the members may show: a conversation is read, and the PC knows how to tell them */
const tellable = () => Boolean(state.discord && !words && listing?.members && reachable());
const peopleShow = () => tellable() && (peopled ?? wide());

function back() {
	if (peopleShow() && !wide()) {
		peopled = null;
		arrange(false);
	} else if (words) search("");
	else if (state.discord && alone()) showDiscord();
	else showPage("", "leave");
}

/**
 * Shows the page on a channel, at its last messages or at one of them, or on the list of channels without one
 * @param {string} [room]
 * @param {string} [message]
 */
export function showDiscord(room = "", message = "") {
	state.discord = /^\d+$/.test(room) ? room : "";
	aimed = message;
	// Over the messages, the members of the last conversation would hide this one
	if (!wide()) peopled = null;
	showPage("discord");
	search("");
}

/** What the page shows is asked again when it comes back, but what the user went to find stays */
export function refresh() {
	if (state.page !== "discord") return;
	error = "";
	arrange(true);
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
		// Both at once but on a first visit with the PC away, when only the first tells whether the bot can be asked
		const rooms = reachable() ? api("/api/discord/rooms") : null;
		await Promise.all([readBot(), rooms]);
		if (rooms || reachable()) listing = await (await (rooms || api("/api/discord/rooms"))).json();
	} catch (failure) {
		error = reason(failure);
	}
	draw();
}

/** @param {string} [before] the message whose older ones are asked for, else the last ones */
async function load(before = "") {
	if (bot && !reachable()) return;
	const asked = ++asks;
	const from = before || (aimed && !words ? String(BigInt(aimed) + 1n) : "0");
	const body = $("discord-body");
	const bottom = body.scrollHeight - body.scrollTop;
	const first = !read;
	const ended = bottom - body.clientHeight < 2;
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
	if (first || (ended && !before)) body.scrollTop = body.scrollHeight;
	else if (before) body.scrollTop = body.scrollHeight - bottom;
}

/**
 * Sets out what the width of the page has room for
 * @param {boolean} again whether to ask for the members once more
 */
function arrange(again) {
	const page = $("discord");
	if (page.hidden) return;
	const people = peopleShow();
	page.classList.toggle("wide", wide());
	page.classList.toggle("alone", alone());
	page.classList.toggle("peopled", people);
	$("discord-who").hidden = !tellable();
	$("discord-who").setAttribute("aria-expanded", String(people));
	if (people) showMembers(state.discord, again);
}

function draw() {
	if (state.page !== "discord") return;
	const room = listing?.rooms.find(({ id }) => id === state.discord);
	$("discord-title").textContent = room ? label(room) : t("discord");
	FIELD.placeholder = t(room ? "discordSearchRoom" : "discordSearch");
	nameTab();
	const off = Boolean(bot) && !reachable();
	$("discord-told").textContent = off ? t("discordPcOff") : error || (listing && !listing.online ? t("discordOffline") : "");
	$("discord").classList.toggle("reading", Boolean(state.discord || words));
	arrange(false);
	if (listing) drawRooms(listing, state.discord, showDiscord, bot?.where === "server" ? bot.unread : {});
	const reading = Boolean(room && !words && room.kind !== "forum");
	showPlug(words ? undefined : room, (failure = "") => {
		error = failure;
		draw();
	});
	showWrite(reading);
	showSettings();
	if (reading && bot?.unread[state.discord] && !document.hidden) choose("read", { room: state.discord }).catch(() => {});
	const nodes = words ? drawFound() : state.discord ? drawRoom() : [element("p", "live-note", listing?.rooms.length ? t("discordPick") : "")];
	$("discord-body").replaceChildren(...nodes);
	showActs();
}

function drawRoom() {
	const rooms = listing?.rooms || [];
	const forum = rooms.find(({ id, kind }) => id === state.discord && kind === "forum");
	if (forum) {
		const posts = byNewest(rooms, threadsOf(rooms, forum));
		return posts.length ? posts.map((post) => drawRow(rooms, post, showDiscord)) : [element("p", "live-note", t("discordEmpty"))];
	}
	/** @type {HTMLElement[]} */
	const nodes = [];
	if (more) nodes.push(action("discordOlder", () => load(messages[0].id)));
	nodes.push(...messages.map((message, index) => drawOne(message, messages[index - 1])));
	if (read && !messages.length) nodes.push(element("p", "live-note", t("discordEmpty")));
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
	if (state.discord) {
		nodes.push(action("discordSearch", () => {
			state.discord = "";
			search(words);
		}));
	}
	return nodes;
}

/**
 * @param {Message} message
 * @param {Message} [previous] the one shown just above it
 */
function drawOne(message, previous) {
	const people = new Map(messages.map(({ author, name }) => [author, name]));
	const rooms = new Map(listing?.rooms.map(({ id, name }) => [id, name]));
	const answered = message.quoted || messages.find(({ id }) => id === message.reply_to);
	const follows = previous?.author === message.author && message.at - previous.at < TOGETHER_S && message.reply_to === "0";
	const fresh = drawMessage(message, { people, rooms }, answered, follows);
	fresh.classList.toggle("aimed", message.id === aimed);
	const key = fresh.outerHTML;
	const node = drawn.get(key) || fresh;
	drawn.set(key, node);
	if (node === fresh && listing?.members) watchFaces(node);
	return node;
}

/**
 * @param {string} word
 * @param {() => void} act
 */
function action(word, act) {
	const button = element("button", "live-action", t(word));
	button.type = "button";
	button.onclick = act;
	return button;
}
