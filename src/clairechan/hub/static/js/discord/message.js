// @ts-check

import { element } from "../dom.js";
import { moment, t } from "../i18n.js";
import { api, reason } from "../hub.js";
import { drawFace, watchFaces } from "./faces.js";
import { drawName } from "./people.js";
import { drawLine, drawText } from "./text.js";

// A message of a Discord server as the page draws it. Strangers wrote its text, its names and its files:
// they only ever enter the page as text, or as a picture of a type that holds no script

/** @typedef {{ id: string, name: string, size: number, type: string }} File */
/** @typedef {{ name: string, text: string }} Quoted */
/**
 * @typedef {{
 *   id: string, room: string, author: string, name: string, bot: boolean, text: string, at: number, edited: boolean, reply_to: string, files: File[],
 *   quoted?: Quoted | null,
 * }} Message
 */

const PICTURES = ["image/png", "image/jpeg", "image/gif", "image/webp"];

/**
 * @param {Message} message
 * @param {import("./text.js").Names} names
 * @param {Quoted | undefined} answered the message it answers, when it is known
 * @param {boolean} follows whether it goes under the name of the message above it
 */
export function drawMessage(message, names, answered, follows) {
	const node = element("article", "discord-message");
	const said = element("div");
	node.dataset.message = message.id;
	if (message.reply_to !== "0") said.append(drawQuote(answered, names));
	if (follows) node.title = moment(message.at);
	else {
		const header = element("header");
		const face = drawFace(message.author, message.name);
		const who = { id: message.author, name: message.name, bot: message.bot };
		header.append(drawName(who, face, "discord-author"));
		if (message.bot) header.append(element("span", "discord-bot", t("discordBot")));
		header.append(element("time", "", moment(message.at)));
		node.append(face);
		said.append(header);
	}
	if (message.text) said.append(drawText(element("div", "msg discord-text"), message.text, names));
	if (message.edited) said.append(element("small", "", t("discordEdited")));
	said.append(...message.files.map((file) => drawFile(message.id, file)));
	node.append(said);
	return node;
}

/** The messages one person writes within this time of one another go under one name */
const TOGETHER_S = 420;

/**
 * Draws a message among those shown with it, or gives the one already drawn alike, so that a picture opened in it stays there
 * @param {Map<string, HTMLElement>} drawn
 * @param {{ messages: Message[], listing: import("./rooms.js").Listing | null }} shown
 * @param {Message} message
 * @param {Message} [previous] the one shown just above it
 * @param {boolean} [aimed]
 */
export function drawAmong(drawn, { messages, listing }, message, previous, aimed = false) {
	const people = new Map(messages.map(({ author, name }) => [author, name]));
	const rooms = new Map(listing?.rooms.map(({ id, name }) => [id, name]));
	const answered = message.quoted || messages.find(({ id }) => id === message.reply_to);
	const follows = previous?.author === message.author && message.at - previous.at < TOGETHER_S && message.reply_to === "0";
	const fresh = drawMessage(message, { people, rooms }, answered, follows);
	fresh.classList.toggle("aimed", aimed);
	const key = fresh.outerHTML;
	const node = drawn.get(key) || fresh;
	drawn.set(key, node);
	if (listing?.members) watchFaces(node);
	return node;
}

/**
 * @param {Quoted | undefined} answered
 * @param {import("./text.js").Names} names
 */
function drawQuote(answered, names) {
	const quote = element("p", "discord-reply");
	if (!answered) quote.textContent = t("discordReplyLost");
	else quote.append(element("span", "", t("discordReply", answered.name)), " ", drawLine(element("span"), answered.text, names));
	return quote;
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
