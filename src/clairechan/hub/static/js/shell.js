// @ts-check

import { FitAddon } from "../xterm/addon-fit.mjs";
import { Terminal } from "../xterm/xterm.mjs";
import { $, element } from "./dom.js";
import { send } from "./hub.js";
import { t } from "./i18n.js";
import { load, save, state } from "./state.js";
import { placeContext } from "./context.js";

// The terminal of a conversation, on the machine that holds it, where the user types what only they can, such as a sudo password,
// in a panel beside it. Its cross ends it. Hidden by its button of the header, it goes on: shown again, it has all it printed

const WIDTH = "claire.shellWidth";
// A panel being dragged asks once it settles: each asking has all the terminal printed told again
const SETTLE_MS = 150;
// The keys a phone's keyboard lacks
const KEYS = { "Ctrl+C": "\x03", Tab: "\t", Esc: "\x1b", "\u2191": "\x1b[A", "\u2193": "\x1b[B" };

/** @type {{ conversation: string, terminal: Terminal, fit: FitAddon } | null} */
let shown = null;
/** The conversations whose terminal is open, each showing its own once the user is on it */
const opened = new Set();
/** Those the user, or their session, asked for: one starts if there is none, which nothing else does */
const asked = new Set();
let settling = 0;

const visible = () => opened.has(state.current);

// The terminal stands where the context does, one of the two at a time
export function placeShell() {
	if (visible() && shown?.conversation !== state.current) start(state.current);
	$("shell-panel").hidden = !visible() || Boolean(state.page);
	$("shell").setAttribute("aria-pressed", String(visible()));
	return visible();
}

// Says whether it showed, the context then taking its place
export function hideShell() {
	return opened.delete(state.current);
}

export function toggleShell() {
	if (!opened.delete(state.current)) {
		opened.add(state.current);
		asked.add(state.current);
	}
	placeContext();
	if (visible()) shown.terminal.focus();
}

/** @param {Protocol.FromClient.Shell["asked"]} what */
const ask = (what) => shown && send({ kind: "shell", conversation: shown.conversation, asked: what });

function start(conversation) {
	shown?.terminal.dispose();
	const terminal = new Terminal({ cursorBlink: true, fontSize: 13 });
	const fit = new FitAddon();
	terminal.loadAddon(fit);
	terminal.onData((text) => ask({ kind: "type", text }));
	shown = { conversation, terminal, fit };
	terminal.open($("shell-screen"));
	// The panel keeps its size from a conversation to the next
	settle();
}

// Closes the panel of a terminal that ended, for the next one to start anew
function drop(conversation) {
	opened.delete(conversation);
	if (shown?.conversation === conversation) {
		shown.terminal.dispose();
		shown = null;
	}
	if (conversation === state.current) placeContext();
}

function settle() {
	clearTimeout(settling);
	settling = setTimeout(openShell, SETTLE_MS);
}

export function wireShell() {
	const panel = $("shell-panel");
	const grip = $("shell-grip");
	$("shell").onclick = toggleShell;
	$("close-shell").onclick = () => {
		ask({ kind: "close" });
		drop(state.current);
	};
	for (const [name, text] of Object.entries(KEYS)) {
		const key = element("button", "", name);
		key.onclick = () => {
			ask({ kind: "type", text });
			shown.terminal.focus();
		};
		$("shell-keys").append(key);
	}
	new ResizeObserver(settle).observe($("shell-screen"));

	panel.style.setProperty("--shell-width", load(WIDTH));
	grip.onpointerdown = (event) => {
		if (event.button !== 0 || !event.isPrimary) return;
		grip.setPointerCapture(event.pointerId);
		const right = event.clientX + panel.offsetWidth;
		grip.onpointermove = (move) => panel.style.setProperty("--shell-width", `${right - move.clientX}px`);
	};
	grip.onlostpointercapture = () => {
		grip.onpointermove = null;
		save(WIDTH, `${panel.offsetWidth}px`);
	};
}

// Asked at each change of size, and again once the connection is back: the hub then tells all the terminal printed
export function openShell() {
	if (!shown || $("shell-panel").hidden) return;
	shown.fit.fit();
	const { conversation, terminal } = shown;
	if (ask({ kind: "open", lines: terminal.rows, columns: terminal.cols, new: asked.has(conversation) })) asked.delete(conversation);
}

/** @param {Protocol.ToClient.Shown} message */
export function onShellAsked(message) {
	opened.add(message.conversation);
	if (message.new) asked.add(message.conversation);
	if (message.conversation !== state.current) return;
	placeContext();
	// Its machine may have started again since the panel opened
	settle();
	// What is being written to her goes on
	if (!/** @type {HTMLTextAreaElement} */ ($("text")).value) shown.terminal.focus();
}

/** @param {Protocol.ToClient.Printed} message */
export function onShell(message) {
	// All it printed comes with the end only when its machine is away, which it then says
	if (message.ended && !message.reset) return drop(message.conversation);
	if (message.conversation !== shown?.conversation) return;
	if (message.reset) shown.terminal.reset();
	shown.terminal.write(message.text);
	if (message.ended) shown.terminal.write(`\r\n[${t("shellEnded")}]\r\n`);
}
