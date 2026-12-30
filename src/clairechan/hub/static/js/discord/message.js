// @ts-check

import { element } from "../dom.js";
import { moment, t } from "../i18n.js";
import { api, reason } from "../hub.js";

// A message of a Discord server as the page draws it. Strangers wrote its text, its names and its files:
// they only ever enter the page as text, or as a picture of a type that holds no script

/** @typedef {{ id: string, name: string, size: number, type: string }} File */
/**
 * @typedef {{
 *   id: string, room: string, author: string, name: string, bot: boolean, text: string, at: number, edited: boolean, reply_to: string, files: File[],
 * }} Message
 */

const PICTURES = ["image/png", "image/jpeg", "image/gif", "image/webp"];

/**
 * @param {Message} message
 * @param {{ people: Map<string, string>, rooms: Map<string, string>, answered: string }} names the people and channels
 * by their ids, and who wrote the message it answers
 */
export function drawMessage(message, { people, rooms, answered }) {
	const node = element("article", "discord-message");
	node.dataset.message = message.id;
	const header = element("header");
	header.append(element("strong", "", message.name));
	if (message.bot) header.append(element("span", "discord-bot", t("discordBot")));
	header.append(element("time", "", moment(message.at)));
	if (message.edited) header.append(element("span", "", t("discordEdited")));
	if (answered) node.append(element("p", "discord-reply", t("discordReply", answered)));
	node.append(header);
	if (message.text) node.append(element("p", "discord-text", plain(message.text, people, rooms)));
	node.append(...message.files.map((file) => drawFile(message.id, file)));
	return node;
}

/**
 * The text with the names of what Discord writes by its id
 * @param {string} text
 * @param {Map<string, string>} people
 * @param {Map<string, string>} rooms
 */
function plain(text, people, rooms) {
	return text
		.replace(/<a?:(\w+):\d+>/g, ":$1:")
		.replace(/<@!?(\d+)>/g, (_whole, id) => `@${people.get(id) || t("discordSomeone")}`)
		.replace(/<#(\d+)>/g, (_whole, id) => `#${rooms.get(id) || t("discordSomewhere")}`)
		.replace(/<t:(\d{1,11})(?::\w)?>/g, (_whole, seconds) => moment(Number(seconds)));
}

/**
 * A file, which the PC fetches from Discord once it is pressed: a picture shows there, any other is saved
 * @param {string} message
 * @param {File} file
 */
function drawFile(message, file) {
	const box = element("div", "discord-file");
	const button = /** @type {HTMLButtonElement} */ (element("button", "live-action", `${file.name} (${weight(file.size)})`));
	const told = element("p", "live-note");
	button.type = "button";
	told.setAttribute("role", "status");
	button.onclick = async () => {
		button.disabled = true;
		told.textContent = t("discordLoads");
		try {
			const data = await (await api(`/api/discord/file?message=${message}&file=${file.id}`)).blob();
			const address = URL.createObjectURL(data);
			const picture = PICTURES.includes(data.type);
			if (picture) box.replaceChildren(drawPicture(address, file.name));
			else save(address, file.name);
			told.textContent = "";
		} catch (error) {
			told.textContent = reason(error);
		}
		button.disabled = false;
	};
	box.append(button, told);
	return box;
}

/**
 * @param {string} address
 * @param {string} name
 */
function drawPicture(address, name) {
	const picture = document.createElement("img");
	picture.alt = name;
	picture.onload = picture.onerror = () => URL.revokeObjectURL(address);
	picture.src = address;
	return picture;
}

/**
 * @param {string} address
 * @param {string} name
 */
function save(address, name) {
	const link = document.createElement("a");
	link.href = address;
	link.download = name;
	link.click();
	setTimeout(() => URL.revokeObjectURL(address), 60_000);
}

/** @param {number} bytes */
function weight(bytes) {
	return bytes < 1e6 ? t("discordKb", Math.max(1, Math.round(bytes / 1e3))) : t("discordMb", (bytes / 1e6).toFixed(1));
}
