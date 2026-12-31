// @ts-check

import { $, element } from "../dom.js";
import { t } from "../i18n.js";
import { api, reason } from "../hub.js";
import { ask, confirmAction } from "../dialog.js";
import { bot, choose, readBot } from "./bot.js";
import { drawFace, watchFaces } from "./faces.js";
import { drawMessage } from "./message.js";

// What the gear of the Discord page opens: where the bot runs, the requests of those who wrote without being allowed,
// who may talk to Claire, who never may, and apart from these rights, what the user calls people and notes of them.
// Claire has no tool for any of it but the notes

/** @typedef {import("./bot.js").Known} Known */

const SEARCH_MS = 300;
/** @type {Known} */
const NOBODY = { id: "", name: "", username: "", nickname: "", note: "", allowed: false, blocked: false, room: "" };
let failed = "";
/** The part of the settings where the user looks for someone to add, none when empty */
let picking = "";
let words = "";
let found = [];
let wait = 0;
/** What opens a conversation of the page behind, once the settings close */
let go = (/** @type {string} */ _room) => {};
let redraw = () => {};

/**
 * @param {(room: string) => void} open
 * @param {() => void} changed
 */
export function wireSettings(open, changed) {
	const dialog = /** @type {HTMLDialogElement} */ ($("discord-settings"));
	go = (room) => {
		dialog.close();
		open(room);
	};
	redraw = changed;
	$("discord-gear").onclick = async () => {
		failed = "";
		pick("");
		dialog.showModal();
		await attempt(readBot);
	};
}

/** Draws them again when something changed, but never under what the user types */
export function showSettings() {
	const dialog = /** @type {HTMLDialogElement} */ ($("discord-settings"));
	$("discord-gear").classList.toggle("bot-works", Boolean(bot?.requests.length));
	if (dialog.open && !document.querySelector("dialog.question-dialog[open]")) draw();
}

/** @param {() => Promise<unknown>} act */
async function attempt(act) {
	failed = "";
	try {
		await act();
	} catch (error) {
		failed = reason(error);
	}
	draw();
	redraw();
}

function draw() {
	const root = $("discord-choices");
	if (!bot) {
		root.replaceChildren(note(failed || t("discordLoadsSettings")));
		return;
	}
	const server = bot.where === "server";
	const typed = document.activeElement?.id === "discord-find";
	const nodes = [drawWhere(server)];
	if (failed) nodes.unshift(note(failed, "alert"));
	if (server) {
		if (bot.requests.length) nodes.push(drawRequests());
		nodes.push(drawPeople(), drawAllowlist(), drawBlocklist());
	}
	const place = $("discord-settings").scrollTop;
	root.replaceChildren(...nodes);
	$("discord-settings").scrollTop = place;
	if (typed) {
		const field = /** @type {HTMLInputElement} */ ($("discord-find"));
		field.focus();
		field.setSelectionRange(field.value.length, field.value.length);
	}
	watchFaces(root);
}

/** @param {boolean} server */
function drawWhere(server) {
	const box = section("discordWhere");
	const choice = element("div", "discord-where");
	choice.setAttribute("role", "radiogroup");
	choice.setAttribute("aria-label", t("discordWhere"));
	for (const [word, value] of /** @type {[string, boolean][]} */ ([["discordOnServer", true], ["discordOnPc", false]])) {
		const label = element("label");
		const radio = element("input");
		radio.type = "radio";
		radio.name = "discord-where";
		radio.checked = value === server;
		radio.onchange = () => attempt(() => choose("where", { server: value }));
		label.append(radio, " ", element("span", "", t(word)));
		choice.append(label);
	}
	const trouble = { token: "discordNoToken", intents: "discordNoIntents", refused: "discordRefused" }[bot.trouble];
	const told = server ? trouble || (bot.online ? "discordIsOnline" : "discordConnects") : "discordPcHint";
	box.append(choice, note(t(told)));
	return box;
}

function drawAllowlist() {
	const box = section("discordAllowlist", bot.allowlist ? bot.people.filter((each) => each.allowed && !each.blocked).length : 0);
	const label = element("label", "toggle", t("discordAllowlistOn"));
	const check = element("input");
	check.type = "checkbox";
	check.id = "discord-allowlist";
	check.checked = bot.allowlist;
	check.onchange = () => attempt(() => choose("allowlist", { on: check.checked }));
	label.append(check);
	box.append(label, note(t(bot.allowlist ? "discordAllowlistHint" : "discordAllowlistOff")));
	if (!bot.allowlist) return box;
	const allowed = bot.people.filter((each) => each.allowed && !each.blocked);
	if (!allowed.length) box.append(note(t("discordNoAllowed")));
	box.append(...allowed.map((person) => drawListed(person, "discordDisallow", () => choose("allow", { user: person.id, on: false }))));
	box.append(...drawPicker("allow", "discordAllowSomeone", (each) => !each.allowed && !each.blocked, (person) => [["discordAllow", () => choose("allow", { user: person.id })]]));
	return box;
}

function drawBlocklist() {
	const blocked = bot.people.filter((each) => each.blocked);
	const box = section("discordBlocklist", blocked.length);
	box.append(note(t("discordBlocklistHint")), ...blocked.map((person) => drawListed(person, "discordUnblock", () => choose("block", { user: person.id, on: false }))));
	box.append(...drawPicker("block", "discordBlockSomeone", (each) => !each.blocked, (person) => [["discordBlock", () => block(person)]]));
	return box;
}

/**
 * Someone of a list, with the one button that takes them off it
 * @param {Known} person
 * @param {string} word
 * @param {() => Promise<unknown>} act
 */
function drawListed(person, word, act) {
	const row = element("article", "discord-person discord-listed");
	row.append(drawPerson(person), buttons([word, act]));
	return row;
}

/**
 * What adds someone to a part of the settings: a button, which opens a search among the people known and those of the servers
 * @param {string} part
 * @param {string} word
 * @param {(person: Known) => boolean} wanted who the part lacks
 * @param {(person: Known) => Button[]} acts
 */
function drawPicker(part, word, wanted, acts) {
	const open = picking === part;
	const toggle = buttons([open ? "cancel" : word, async () => pick(open ? "" : part)]);
	toggle.classList.add("discord-add");
	if (!open) return [toggle];
	const field = element("input");
	field.id = "discord-find";
	field.type = "search";
	field.maxLength = 100;
	field.value = words;
	field.placeholder = t("discordFind");
	field.setAttribute("aria-label", t("discordFind"));
	field.oninput = () => {
		words = field.value;
		clearTimeout(wait);
		wait = setTimeout(() => attempt(find), SEARCH_MS);
	};
	const typed = words.trim().toLowerCase();
	const known = new Map(bot.people.map((each) => [each.id, each]));
	const kept = bot.people.filter((each) => `${each.nickname}\n${each.name}\n${each.username}\n${each.id}`.toLowerCase().includes(typed));
	const others = found.filter(({ id }) => !known.has(id)).map((each) => ({ ...NOBODY, ...each }));
	// Someone may be blocked before they share a server with the bot
	const absent = part === "block" && /^\d{17,19}$/.test(typed) && !kept.length && !others.length;
	const shown = absent ? [{ ...NOBODY, id: typed, name: typed }] : [...kept, ...others].filter(wanted);
	return [toggle, field, ...shown.map((person) => {
		const row = element("article", "discord-person discord-listed");
		row.append(drawPerson(person), buttons(...acts(person)));
		return row;
	}), ...(shown.length ? [] : [note(t(typed ? "discordNobody" : "discordTypeName"))])];
}

/** @param {string} part */
function pick(part) {
	picking = part;
	words = "";
	found = [];
	if (part) setTimeout(() => document.getElementById("discord-find")?.focus());
}

// A stranger wrote these: no picture nor file of theirs loads by itself
function drawRequests() {
	const box = section("discordRequests", bot.requests.length);
	box.append(note(t("discordRequestsHint")));
	for (const { person, messages } of bot.requests) {
		const row = element("article", "discord-request");
		const said = element("div", "discord-asked");
		said.append(...messages.map((message) => drawMessage(message, { people: new Map(), rooms: new Map() }, undefined, true)));
		row.append(drawPerson(person), said, buttons(
			["discordAllow", () => choose("allow", { user: person.id })],
			["discordAllowGive", async () => {
				await choose("allow", { user: person.id });
				await choose("entrust", { room: person.room });
				go(person.room);
			}],
			["discordIgnore", () => choose("ignore", { user: person.id })],
			["discordBlock", () => block(person)],
		));
		box.append(row);
	}
	return box;
}

// Who the user has a name or a note for. Being there gives no right: the two lists alone do
function drawPeople() {
	const noted = bot.people.filter((each) => each.nickname || each.note);
	const box = section("discordPeople", noted.length);
	box.append(note(t("discordPeopleHint")), ...noted.map((person) => {
		const row = element("article", "discord-person");
		row.append(drawPerson(person));
		if (person.note) row.append(element("p", "discord-note", person.note));
		row.append(buttons(...described(person)));
		return row;
	}), ...drawPicker("describe", "discordAddPerson", (each) => !each.nickname && !each.note, described));
	return box;
}

/** @param {Known} person @returns {Button[]} */
const described = (person) => [
	["discordNickname", () => describe(person, "nickname")], ["discordNote", () => describe(person, "note")],
	...(person.blocked ? [] : [/** @type {Button} */ (["discordWriteTo", () => write(person.id)])]),
];

/** @param {{ id: string, name: string, username: string, nickname: string }} person */
function drawPerson({ id, name, username, nickname }) {
	const line = element("div", "discord-who-line");
	const told = element("span");
	told.append(element("strong", "", nickname || name), " ", element("small", "", [nickname && name, username && `@${username}`].filter(Boolean).join(" · ")));
	line.append(drawFace(id, nickname || name), told);
	return line;
}

async function find() {
	const asked = words.trim();
	const people = asked.length < 2 ? [] : await (await api(`/api/discord/people?${new URLSearchParams({ words: asked })}`)).json();
	if (asked === words.trim()) found = people;
}

/** @param {string} user */
async function write(user) {
	const { room } = await choose("open", { user });
	go(room);
}

/**
 * @param {{ id: string, name: string, nickname: string, note: string }} person
 * @param {"nickname" | "note"} what
 */
async function describe(person, what) {
	const said = await ask(t(what === "note" ? "discordNoteAsk" : "discordNicknameAsk", person.nickname || person.name), person[what]);
	if (said !== null) await choose("describe", { user: person.id, [what]: said });
}

/** @param {{ id: string, name: string, nickname: string }} person */
async function block(person) {
	if (await confirmAction(t("discordBlockAsk", person.nickname || person.name))) await choose("block", { user: person.id });
}

/** @typedef {[string, () => Promise<unknown>]} Button */
/** @param {Button[]} wanted */
function buttons(...wanted) {
	const row = element("div", "discord-buttons");
	row.append(...wanted.map(([word, act]) => {
		const button = element("button", "live-action", t(word));
		button.setAttribute("type", "button");
		button.onclick = () => attempt(act);
		return button;
	}));
	return row;
}

/**
 * @param {string} word
 * @param {number} [count]
 */
function section(word, count) {
	const box = element("section");
	box.append(element("h3", "", count ? `${t(word)} (${count})` : t(word)));
	return box;
}

/**
 * @param {string} text
 * @param {string} [name]
 */
const note = (text, name = "live-note") => element("p", name, text);
