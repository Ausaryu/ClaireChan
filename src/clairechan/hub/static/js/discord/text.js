// @ts-check

import { moment, t } from "../i18n.js";
import { CODE_BLOCK, inline, rich } from "../markdown.js";

// The Markdown of a Discord message, drawn by what draws that of the conversations, which builds elements and text nodes only.
// Strangers wrote it: no picture loads, and a link tells where it really goes

/** @typedef {{ people: Map<string, string>, rooms: Map<string, string> }} Names the people and the channels, by their ids */

/** A character no one types, put where a mark must not be read as Markdown, then taken out */
const MARK = "\uE000";
const CODE = `${CODE_BLOCK.source}|\`[^\`\\n]+\``;
const LONG_QUOTE = new RegExp(`${CODE}|(?<!.)>>> ((?:(?!\`\`\`)[\\s\\S])*)`, "g");
const LOOSE = new RegExp(`${CODE}|!\\[|<(https?://[^\\s>]+)>|(?<!.)>(?! )`, "g");

/**
 * @param {HTMLElement} node
 * @param {string} text
 * @param {Names} names
 */
export function drawText(node, text, names) {
	return settle(rich(node, ready(text)), names);
}

/**
 * The start of a message on one line, for one that replies to it
 * @param {HTMLElement} node
 * @param {string} text
 * @param {Names} names
 */
export function drawLine(node, text, names) {
	return settle(inline(node, ready(text).replace(/\s+/g, " ")), names);
}

/**
 * What Discord writes otherwise than the conversations: a quote to the end, a link without its preview, and no picture
 * @param {string} text
 */
function ready(text) {
	return text.replaceAll(MARK, "")
		.replace(LONG_QUOTE, (whole, _marks, _code, quote) => (quote === undefined ? whole : `> ${quote.replaceAll("\n", "\n> ")}`))
		.replace(LOOSE, (whole, _marks, _code, address) => {
			if (address) return address;
			if (whole === "![") return `!${MARK}[`;
			return whole === ">" ? MARK + whole : whole;
		});
}

/**
 * Puts the names in once the Markdown is drawn, so that none of them is read as Markdown
 * @param {HTMLElement} node
 * @param {Names} names
 */
function settle(node, names) {
	for (const link of node.querySelectorAll("a")) {
		const address = link.getAttribute("href").replaceAll(MARK, "");
		link.href = link.title = address;
		if (link.textContent.replaceAll(MARK, "") !== address || link.username) link.after(` (${link.hostname || address})`);
	}
	const texts = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
	while (texts.nextNode()) {
		const text = /** @type {Text} */ (texts.currentNode);
		const clean = text.data.replaceAll(MARK, "");
		const told = text.parentElement.closest("code, pre, button") ? clean : named(clean, names);
		if (told !== text.data) text.data = told;
	}
	return node;
}

/**
 * The text with the names of what Discord writes by its id
 * @param {string} text
 * @param {Names} names
 */
function named(text, { people, rooms }) {
	return text
		.replace(/<a?:(\w+):\d+>/g, ":$1:")
		.replace(/<@!?(\d+)>/g, (_whole, id) => `@${people.get(id) || t("discordSomeone")}`)
		.replace(/<#(\d+)>/g, (_whole, id) => `#${rooms.get(id) || t("discordSomewhere")}`)
		.replace(/<t:(\d{1,11})(?::\w)?>/g, (_whole, seconds) => moment(Number(seconds)));
}
