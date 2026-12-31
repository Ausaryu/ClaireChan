// @ts-check

// The panel a plugin shows beside the conversations it names, in the place of the context

import { state } from "./state.js";
import { $, element } from "./dom.js";
import { hideShell } from "./shell.js";
import { hideDiscord } from "./discord/beside.js";
import { ROOMY, placeContext } from "./context.js";
import { drawn, loaded, plugins } from "./plugins.js";
import { notice } from "./thread.js";
import { reason } from "./hub.js";

/** @type {Map<string, string>} The plugin the user opened beside each conversation, empty once closed */
const chosen = new Map();
/** @type {Map<string, Promise<{show: (conversation: string) => void}>>} The panels made, by plugin */
const made = new Map();
let drawnFor = "";

const offered = () => [...plugins.values()].filter((plugin) => plugin.beside.includes(state.current));

// Where the page is wide the first one is open until its person closes it
function shown() {
	const name = chosen.get(state.current) ?? (ROOMY.matches ? offered()[0]?.name : "");
	return offered().find((plugin) => plugin.name === name);
}

/** @param {boolean} covered Whether the terminal stands there */
export function placeBeside(covered) {
	const plugin = covered ? undefined : shown();
	$("beside-buttons").replaceChildren(...offered().map((each) => {
		const button = element("button", "icon small");
		button.type = "button";
		button.title = each.title;
		button.setAttribute("aria-label", each.title);
		button.setAttribute("aria-pressed", String(each === plugin));
		button.append(drawn(each), element("span", "", each.title));
		button.onclick = () => choose(each === plugin ? "" : each.name);
		return button;
	}));
	$("plugin-panel").hidden = !plugin || Boolean(state.page);
	const showing = plugin && !state.page ? `${plugin.name} ${state.current}` : "";
	if (showing !== drawnFor) {
		drawnFor = showing;
		refreshBeside();
	}
	return Boolean(plugin);
}

// Says whether it showed, the context then taking its place
export function hideBeside() {
	const showed = Boolean(shown());
	if (showed) chosen.set(state.current, "");
	return showed;
}

/** @param {string} name */
function choose(name) {
	if (name) {
		hideShell();
		hideDiscord();
	}
	chosen.set(state.current, name);
	placeContext();
}

export async function refreshBeside() {
	const plugin = shown();
	if (!plugin || $("plugin-panel").hidden) return;
	const conversation = state.current;
	$("plugin-panel-title").textContent = plugin.title;
	if (!made.has(plugin.name)) made.set(plugin.name, make(plugin.name));
	for (const root of $("plugin-panel-body").children) /** @type {HTMLElement} */ (root).hidden = root.id !== `beside-${plugin.name}`;
	try {
		const panel = await made.get(plugin.name);
		if (conversation === state.current) panel.show(conversation);
	} catch (error) {
		made.delete(plugin.name);
		$(`beside-${plugin.name}`)?.remove();
		notice(reason(error));
	}
}

/** @param {string} name */
async function make(name) {
	const root = element("div");
	root.id = `beside-${name}`;
	$("plugin-panel-body").append(root);
	const { module, claire } = await loaded(name);
	return module.beside(root, claire);
}

export function wireBeside() {
	$("close-plugin-panel").onclick = () => choose("");
}
