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
	if (answering || STILL.matches) unroll.from = unroll.shown = unroll.text.length;
	answering = false;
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
}

// What the open conversation is writing, empty when it writes nothing
export const written = () => (state.writing.conversation === state.current ? state.writing.text : "");

const unrolling = () => unroll.conversation === state.current && unroll.shown < unroll.text.length;

// Whether the last message of the thread, already told whole, is still unrolling
export function ending() {
	const last = state.events.get(state.current)?.at(-1);
	return !written() && unrolling() && ["said", "reply"].includes(last?.kind) && last.text.startsWith(unroll.text);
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
	// A character of two halves shows once both are there
	const text = unroll.text.slice(0, unroll.shown).replace(/[\uD800-\uDBFF]$/, "");
	const fresh = [...rich(element("div"), whole(text)).children];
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
