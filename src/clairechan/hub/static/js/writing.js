// @ts-check

import { state } from "./state.js";
import { element } from "./dom.js";
import { send } from "./hub.js";
import { CODE_BLOCK, rich } from "./markdown.js";
import { renderThread, toBottom } from "./thread.js";
import { STILL } from "./live/cards.js";

// The text the open conversation is writing: one message at the end of its thread, which grows until the step that tells it whole

const node = element("div", "msg interim writing");
// A screen reader says the message once it is whole, not each piece of it
node.ariaLive = "off";
let drawing = 0;

// Claude Code gives its texts a paragraph at a time, each of which unrolls until about when the next one comes
const UNROLL_MS = 1500;
const STEP_MS = 50;
// The last text of the open conversation, of which the `shown` first characters show, `from` being how many did `at` its last piece
let unroll = { conversation: "", text: "", from: 0, at: 0, shown: 0 };

// How long what just showed takes to fade in, as `.fresh` of style.css
const FADE_MS = 500;
/**
 * The characters on screen that still fade in, as they came, out of the `seen` first ones: null when what shows next does so at once
 * @type {{ from: number, to: number, at: number }[]}
 */
let fading = [];
/** @type {number | null} */
let seen = 0;

// What the hub answers a page that opens a conversation was written before: it shows at once
let answering = false;

// The hub tells a text as it is written only to a page that shows its conversation, and that someone looks at
export function follow() {
	answering = send({ kind: "follow", conversation: document.hidden ? "" : state.current });
}

/** @param {Protocol.ToClient.Writing} message */
export function onWriting({ conversation, text, more }) {
	if (conversation !== state.current) return;
	take(conversation, more ? state.writing.text + text : text);
	if (answering || STILL.matches) {
		unroll.from = unroll.shown = unroll.text.length;
		seen = null;
	}
	answering = false;
	drawing ||= requestAnimationFrame(draw);
}

// A text told whole unrolls too, from where its pieces left it when some came before
/** @param {string} conversation @param {{ kind: string, text?: string }} event */
export function arrive(conversation, { kind, text }) {
	if (!["said", "reply"].includes(kind) || !text || conversation !== state.current || written() || document.hidden || STILL.matches) return;
	const same = unroll.conversation === conversation && text.startsWith(unroll.text);
	// The last text of a turn comes again as its reply
	const said = state.events.get(conversation)?.findLast((event) => event.kind === "said")?.text;
	if (same ? text === unroll.text : said && text.includes(said.split("\n", 1)[0])) return;
	take(conversation, text);
	state.writing.text = "";
	drawing ||= requestAnimationFrame(draw);
}

// Takes what the conversation is writing now. Once it is empty, the text that ended goes on unrolling
/** @param {string} conversation @param {string} text */
export function take(conversation, text) {
	state.writing = { conversation, text };
	if (!text) return;
	const before = unroll.conversation === conversation ? unroll : { text: "", shown: 0 };
	// The step that told a text whole leaves the one that follows it
	const gone = before.text.endsWith(text) ? before.text.length - text.length : 0;
	const from = gone || (before.text && text.startsWith(before.text)) ? Math.max(0, before.shown - gone) : 0;
	unroll = { conversation, text, from, at: performance.now(), shown: from };
	if (from && !gone) return;
	fading = [];
	seen = from ? null : 0;
}

// What the open conversation is writing, empty when it writes nothing
export const written = () => (state.writing.conversation === state.current ? state.writing.text : "");

const unrolling = () => unroll.conversation === state.current
	&& (unroll.shown < unroll.text.length || fading.some((step) => performance.now() - step.at < FADE_MS));

// The message already told whole that is still unrolling, whatever the turn did since
export function ending() {
	if (written() || !unrolling()) return null;
	const last = state.events.get(state.current)?.findLast((event) => ["said", "reply"].includes(event.kind));
	return last?.text.startsWith(unroll.text) ? last : null;
}

function draw() {
	const part = Math.min(1, (performance.now() - unroll.at) / UNROLL_MS);
	unroll.shown = Math.floor(unroll.from + (unroll.text.length - unroll.from) * part);
	drawing = unrolling() ? setTimeout(draw, STEP_MS) : 0;
	// The thread is drawn once its history came
	if (state.loading.has(state.current)) return;
	if (!node.isConnected || !(written() || ending())) renderThread(true);
	else if (writingNode() && state.stick) toBottom();
}

// The message as far as it went, null when nothing is being written. Only the blocks that changed are replaced,
// so that a selection or a block scrolled sideways stays
export function writingNode() {
	if (!written() && !ending()) return null;
	// A character of two halves shows once both are there, and marks once what follows them is
	const cut = unroll.shown < unroll.text.length ? /([\uD800-\uDBFF]|[*~`]+)$/ : /[\uD800-\uDBFF]$/;
	const text = unroll.text.slice(0, unroll.shown).replace(cut, "");
	const drawn = rich(element("div"), whole(text));
	fade(drawn);
	const fresh = [...drawn.children];
	fresh.forEach((block, index) => {
		const shown = node.children[index];
		// Only a block on screen knows whether its lines are longer than it is
		block.classList.toggle("long", Boolean(shown?.classList.contains("long")));
		if (!shown) node.append(block);
		else if (!shown.isEqualNode(block)) shown.replaceWith(block);
	});
	while (node.childElementCount > fresh.length) node.lastElementChild.remove();
	return node;
}

// Each step of the unrolling fades in from when it came, though its blocks are drawn again at the next ones
/** @param {HTMLElement} drawn */
function fade(drawn) {
	const now = performance.now();
	const texts = [];
	let length = 0;
	const walker = document.createTreeWalker(drawn, NodeFilter.SHOW_TEXT);
	while (walker.nextNode()) {
		const text = /** @type {Text} */ (walker.currentNode);
		// The buttons of a code block follow what is written in it
		if (text.parentElement.closest("button")) continue;
		texts.push({ text, start: length });
		length += text.length;
	}

	seen ??= length;
	if (length > seen) fading.push({ from: seen, to: length, at: now });
	seen = Math.max(seen, length);
	fading = fading.filter((step) => now - step.at < FADE_MS);

	for (const { text, start } of texts) {
		// From the last one, as each cut leaves in `text` what comes before it
		for (const { from, to, at } of [...fading].reverse()) {
			const range = document.createRange();
			range.setStart(text, Math.min(Math.max(from - start, 0), text.length));
			range.setEnd(text, Math.min(Math.max(to - start, 0), text.length));
			if (range.collapsed) continue;
			const step = element("span", "fresh");
			step.style.animationDelay = `${Math.round(at - now)}ms`;
			range.surroundContents(step);
		}
	}
}

// A mark alone on the last line, whose text or language is still to come
const LONE_MARK = /(^|\n)\s*([-*+]|\d+[.)]|#{1,6}|>|`{1,2})$/;
// A picture of the machine that writes, which only a reply brings, and a link or a picture whose address is still to come
const NO_PICTURE = /!\[([^\]\n]*)\]\((?!https?:|\/api\/)[^)\n]*\)|!?\[([^\]\n]*)\]\([^)\n]*$/g;

// The text with its last line as it shows once it is whole: its marks closed, and a table from its header on
function whole(text) {
	const prose = text.split(CODE_BLOCK).at(-1);
	const start = text.slice(0, text.length - prose.length);
	const lines = prose.replace(NO_PICTURE, "$1$2").replace(LONE_MARK, "").split("\n");
	const last = lines.length - 1;

	const header = last && /^[\s|:-]+$/.test(lines[last]) ? last - 1 : last;
	if (/^\s*\|/.test(lines[header]) && !lines[header - 1]?.includes("|")) return start + [...lines.slice(0, header + 1), "| --- |"].join("\n");

	for (const mark of ["`", "**", "~~"]) {
		const open = () => lines[last].split(mark).length % 2 === 0;
		if (open()) lines[last] = lines[last].replace(/[*~`]+$/, "");
		if (open()) lines[last] += mark;
	}
	return start + lines.join("\n");
}
