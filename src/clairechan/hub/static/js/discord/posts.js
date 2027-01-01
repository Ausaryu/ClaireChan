// @ts-check

import { POSTS_KEY, save, state } from "../state.js";
import { $, element } from "../dom.js";
import { t } from "../i18n.js";
import { rich } from "../markdown.js";
import { watchFaces } from "./faces.js";
import { drawMessage } from "./message.js";

// The conversations of the posts of Discord, a list of their own above the sister sessions, and what each is given:
// the messages of the post, framed with who wrote them, apart from what the user types there

const NAMES = { people: new Map(), rooms: new Map() };

/** @returns {SVGElement} */
export function discordLogo() {
	const logo = document.createElementNS("http://www.w3.org/2000/svg", "svg");
	const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
	logo.setAttribute("viewBox", "0 0 24 24");
	logo.setAttribute("aria-hidden", "true");
	logo.classList.add("child-icon", "discord-logo");
	use.setAttribute("href", "#discord-logo");
	logo.append(use);
	return logo;
}

/**
 * The last used first. Folded, the section keeps those that work and the one being read.
 * @param {(conversation: any) => HTMLElement} draw
 */
export function renderPosts(draw) {
	const posts = [...state.conversations.values()].filter((item) => item.post && !item.top_at).sort((a, b) => b.updated - a.updated);
	const shown = posts.filter((item) => state.postsOpen || state.busy.has(item.id) || item.id === state.current);
	const head = element("button", `section-head${state.postsOpen ? " open" : ""}`);
	head.setAttribute("type", "button");
	head.title = t("discordPostsTitle");
	head.setAttribute("aria-expanded", String(state.postsOpen));
	head.append(discordLogo(), element("span", "section-name", t("discord")));
	const hidden = posts.filter((item) => !shown.includes(item));
	if (hidden.length) head.append(element("span", "count", t("childHidden", hidden.length)));
	if (hidden.some((item) => state.unread.has(item.id))) head.append(element("span", "unread", t("fresh")));
	head.onclick = () => {
		state.postsOpen = !state.postsOpen;
		save(POSTS_KEY, state.postsOpen ? "" : "0");
		renderPosts(draw);
	};
	$("posts").replaceChildren(...(posts.length ? [head, ...shown.map(draw)] : []));
}

/**
 * A prompt of a post, as the messages it holds
 * @param {string} prompt
 */
export function drawCall(prompt) {
	const node = element("div", "discord-call");
	const given = read(prompt);
	const messages = Array.isArray(given?.asked) ? given.asked : given?.messages;
	// One told again after a cut comes with what the app says of it
	if (!Array.isArray(messages)) return rich(element("div", "msg written"), prompt);
	const label = element("div", "from");
	const place = [given.forum, given.title].filter((part) => typeof part === "string" && part).join(" · ");
	label.append(discordLogo(), element("span", "", place || t("discordOwnerCalls")));
	node.append(label, ...messages.map((message) => drawMessage(shown(message), NAMES, undefined, false)));
	watchFaces(node);
	return node;
}

/** @param {string} prompt */
function read(prompt) {
	try {
		return JSON.parse(prompt);
	} catch {
		return null;
	}
}

/**
 * @param {Record<string, any>} message as `reading.written` gives it to the session, without what it does not have
 * @returns {import("./message.js").Message}
 */
function shown(message) {
	return {
		id: String(message.id), room: "", author: String(message.author_id), name: String(message.author || "?"), bot: Boolean(message.bot),
		text: String(message.text || ""), at: Date.parse(message.at) / 1000, edited: Boolean(message.edited), reply_to: "0",
		files: Array.isArray(message.attachments) ? message.attachments : [],
	};
}
