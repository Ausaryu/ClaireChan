// @ts-check

import { element } from "../dom.js";
import { t } from "../i18n.js";
import { reason } from "../hub.js";
import { ask, confirmAction } from "../dialog.js";
import { bot, choose, readBot } from "./bot.js";
import { drawFace, watchFaces } from "./faces.js";
import { showDiscord } from "./page.js";

// What the user does with someone of Discord, a person or a bot: the address book, the two lists and a private message.
// The gear of the page offers it on each of its rows, and a menu wherever their name or their face shows

/** @typedef {import("./bot.js").Known} Known */
/** @typedef {[string, () => Promise<unknown>]} Button */
/** @typedef {{ id: string, name: string, bot: boolean }} Seen */

/** @type {Known} */
export const NOBODY = { id: "", name: "", username: "", nickname: "", note: "", allowed: false, blocked: false, kept: false, bot: false, room: "" };

/**
 * Whether someone is in the address book, which gives no right: the two lists alone do
 * @param {Known} person
 */
export const booked = (person) => Boolean(person.kept || person.nickname || person.note || (person.allowed && !person.blocked));

/**
 * @param {Known} person
 * @param {(room: string) => void} go opens a conversation of the page
 * @returns {Button[]}
 */
export function described(person, go) {
	/** @type {Button[]} */
	const acts = [];
	if (!booked(person)) acts.push(["discordBookIn", () => choose("keep", { user: person.id })]);
	acts.push(["discordNickname", () => describe(person, "nickname")], ["discordNote", () => describe(person, "note")]);
	if (!person.blocked && !person.bot) acts.push(["discordWriteTo", async () => go((await choose("open", { user: person.id })).room)]);
	if (!person.blocked && bot.allowlist) {
		acts.push([person.allowed ? "discordListOut" : "discordListIn", () => choose("allow", { user: person.id, on: !person.allowed })]);
	}
	// The allowlist keeps those it holds in the address book
	if (booked(person) && (person.blocked || !person.allowed)) acts.push(["discordBookOut", () => forget(person)]);
	return acts;
}

/**
 * Has the face and the name of someone open what the user may do with them
 * @param {Seen} seen
 * @param {HTMLElement} face
 * @param {string} name the class of the name
 */
export function drawName(seen, face, name) {
	const button = element("button", name, seen.name);
	button.type = "button";
	button.title = seen.name;
	button.ariaHasPopup = "menu";
	button.onclick = face.onclick = (event) => openPerson(seen, event);
	return button;
}

/**
 * @param {Seen} seen
 * @param {MouseEvent} event a press of a finger opens a sheet at the bottom, and one of the mouse a menu under it
 */
async function openPerson(seen, event) {
	const byMouse = /** @type {PointerEvent} */ (event).pointerType === "mouse";
	const sheet = element("dialog", byMouse ? "sheet at-pointer" : "sheet");
	sheet.tabIndex = -1;
	const told = element("p", "live-note");
	told.setAttribute("role", "status");
	try {
		if (!bot) await readBot();
		const person = bot.people.find(({ id }) => id === seen.id) || { ...NOBODY, ...seen };
		const shown = drawPerson(person);
		sheet.ariaLabel = person.nickname || person.name;
		sheet.append(shown, ...offered(person).map(([word, act]) => {
			const row = element("button", "menu-item", t(word));
			row.type = "button";
			row.onclick = async () => {
				try {
					await act();
					sheet.close();
				} catch (error) {
					told.textContent = reason(error);
				}
			};
			return row;
		}), told);
		if (bot.where !== "server") told.textContent = t("discordListsOnServer");
		else if (person.id === bot.me) told.textContent = t("discordSelf");
	} catch (error) {
		told.textContent = reason(error);
		sheet.append(told);
	}
	sheet.classList.add("discord-menu");
	sheet.onclose = () => sheet.remove();
	sheet.onclick = ({ target }) => target === sheet && sheet.close();
	document.body.append(sheet);
	sheet.showModal();
	watchFaces(sheet);
	if (!byMouse) return;
	sheet.focus();
	sheet.style.left = `${Math.max(8, Math.min(event.clientX, innerWidth - sheet.offsetWidth - 8))}px`;
	sheet.style.top = `${Math.max(8, Math.min(event.clientY, innerHeight - sheet.offsetHeight - 8))}px`;
}

/** @param {Known} person @returns {Button[]} */
function offered(person) {
	if (bot.where !== "server" || person.id === bot.me) return [];
	return [
		...described(person, (room) => showDiscord(room)),
		person.blocked ? ["discordUnblock", () => choose("block", { user: person.id, on: false })] : ["discordBlock", () => block(person)],
	];
}

/** @param {{ id: string, name: string, username: string, nickname: string, bot: boolean }} person */
export function drawPerson({ id, name, username, nickname, bot: robot }) {
	const line = element("div", "discord-who-line");
	const told = element("span");
	told.append(element("strong", "", nickname || name), " ", element("small", "", [nickname && name, username && `@${username}`].filter(Boolean).join(" · ")));
	if (robot) told.append(" ", element("span", "discord-bot", t("discordBot")));
	line.append(drawFace(id, nickname || name), told);
	return line;
}

/**
 * @param {{ id: string, name: string, nickname: string, note: string }} person
 * @param {"nickname" | "note"} what
 */
async function describe(person, what) {
	const said = await ask(t(what === "note" ? "discordNoteAsk" : "discordNicknameAsk", person.nickname || person.name), person[what]);
	if (said !== null) await choose("describe", { user: person.id, [what]: said });
}

/** @param {Known} person */
async function forget(person) {
	const loses = person.nickname || person.note;
	if (!loses || await confirmAction(t("discordBookOutAsk", person.nickname || person.name))) await choose("keep", { user: person.id, on: false });
}

/** @param {{ id: string, name: string, nickname: string }} person */
export async function block(person) {
	if (await confirmAction(t("discordBlockAsk", person.nickname || person.name))) await choose("block", { user: person.id });
}
