// @ts-check

import { state } from "../state.js";
import { $, element } from "../dom.js";
import { t } from "../i18n.js";
import { api, reason } from "../hub.js";
import { ROOMY, placeContext } from "../context.js";
import { hideShell } from "../shell.js";
import { bot, reachable, readBot, setLinks } from "./bot.js";
import { drawAmong } from "./message.js";
import { showDiscord } from "./page.js";
import { discordLogo } from "./posts.js";
import { label } from "./rooms.js";
import { writer } from "./write.js";

// The Discord conversation that is given to the open conversation of Claire, beside it: its last messages as they come, and where
// to answer there. It is the reading of the Discord page, in the place of the context

/** @type {Map<string, boolean>} Whether the user opened or closed it, by conversation */
const chosen = new Map();
/** @type {Map<string, string>} The one read, by conversation, where several Discord conversations are given to it */
const picked = new Map();
/** @type {import("./rooms.js").Listing | null} */
let listing = null;
/** @type {import("./message.js").Message[]} */
let messages = [];
/** @type {Map<string, HTMLElement>} */
let drawn = new Map();
let read = "";
let asks = 0;
let showWrite = (/** @type {string} */ _room) => {};

/** The Discord conversations given to the open one, and the post it answers in */
function rooms() {
	const given = Object.entries(bot?.links || {}).filter(([, conversation]) => conversation === state.current).map(([room]) => room);
	const post = state.conversations.get(state.current)?.post;
	return post && !given.includes(post) ? [...given, post] : given;
}

const room = () => rooms().find((each) => each === picked.get(state.current)) || rooms()[0] || "";

// Where the page is wide it is open until its person closes it. A post tells its messages in the conversation already
const opened = () => Boolean(room()) && (chosen.get(state.current) ?? (ROOMY.matches && !state.conversations.get(state.current)?.post));

/** @param {boolean} covered whether the terminal stands there */
export function placeBesides(covered) {
	const shown = opened() && !covered;
	$("beside-discord").hidden = !room();
	$("beside-discord").setAttribute("aria-pressed", String(shown));
	$("discord-beside").hidden = !shown || Boolean(state.page);
	if (!$("discord-beside").hidden && read !== room()) open();
	return shown;
}

/** Says whether it showed, the context then taking its place */
export function hideDiscord() {
	const showed = opened();
	if (showed) chosen.set(state.current, false);
	return showed;
}

export function wireBesides() {
	const form = /** @type {HTMLFormElement} */ ($("discord-write").cloneNode(true));
	for (const node of [form, ...form.querySelectorAll("[id]")]) node.removeAttribute("id");
	$("discord-beside").append(form);
	showWrite = writer(form, $("discord-beside"), (failure = "") => failure ? tell(failure) : load());
	$("beside-discord").prepend(discordLogo());
	$("beside-discord").onclick = () => {
		const shown = !$("discord-beside").hidden;
		hideShell();
		chosen.set(state.current, !shown);
		placeContext();
	};
	$("close-discord-beside").onclick = () => {
		chosen.set(state.current, false);
		placeContext();
	};
	$("discord-beside-page").onclick = () => showDiscord(room());
	document.addEventListener("visibilitychange", () => { if (!document.hidden) follow(); });
}

/**
 * Follows what changed on Discord, or finds it as the page connects to the hub
 * @param {Record<string, string>} [links] what is given to each conversation now
 */
export async function followDiscord(links) {
	if (links && bot) setLinks(links);
	else {
		try {
			await readBot();
		} catch {
			// The panel tells why once it is opened
			return;
		}
	}
	placeContext();
	follow();
}

function follow() {
	if (!$("discord-beside").hidden && !document.hidden) load();
}

function open() {
	read = room();
	messages = [];
	drawn = new Map();
	listing = null;
	draw();
	load();
}

async function load() {
	const asked = ++asks;
	const wanted = room();
	const body = $("discord-beside-body");
	try {
		await readBot();
		if (!reachable()) throw new Error(t("discordPcOff"));
		const query = new URLSearchParams({ room: wanted });
		const [page, known] = await Promise.all([api(`/api/discord/messages?${query}`), listing || api("/api/discord/rooms").then((answer) => answer.json())]);
		const got = await page.json();
		// The user went to another conversation meanwhile
		if (asked !== asks || wanted !== room()) return;
		// What is read stays in place, unless it is the end
		const ended = !messages.length || body.scrollHeight - body.scrollTop - body.clientHeight < 40;
		listing = known;
		messages = got.messages;
		tell("");
		draw();
		if (ended) body.scrollTop = body.scrollHeight;
	} catch (error) {
		if (asked === asks) tell(reason(error));
	}
}

/** @param {string} text */
const tell = (text) => { $("discord-beside-told").textContent = text; };

/** @param {string} id */
function named(id) {
	const found = listing?.rooms.find((each) => each.id === id);
	return found ? label(found) : t("discord");
}

function draw() {
	$("discord-beside-title").textContent = named(read);
	const given = rooms();
	$("discord-beside-rooms").replaceChildren(...(given.length > 1 ? given.map((each) => {
		const button = element("button", "live-action", named(each));
		button.type = "button";
		button.setAttribute("aria-pressed", String(each === read));
		button.onclick = () => {
			picked.set(state.current, each);
			open();
		};
		return button;
	}) : []));
	$("discord-beside-body").replaceChildren(...messages.map((message, index) => drawAmong(drawn, { messages, listing }, message, messages[index - 1])));
	showWrite(read);
}
