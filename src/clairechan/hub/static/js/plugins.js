// @ts-check

// The tabs of the plugins the hub lists: each fills a page from its own `tab.js`, and tells what of it waits for the user

import { state } from "./state.js";
import { $, element } from "./dom.js";
import { api, reason } from "./hub.js";
import { nameTab, visited } from "./address.js";
import { open, renderPluginTalks, showPage } from "./conversations.js";
import { notice } from "./thread.js";
import { placeContext } from "./context.js";
import { refreshBeside } from "./beside.js";

const REFRESH_MS = 30_000;

/** @typedef {{title: string, detail: string, path: string}} Waiting */
/** @typedef {{name: string, title: string, icon: string, waiting: Waiting[], beside: string[]}} Plugin */

/** @type {Map<string, Plugin>} */
export const plugins = new Map();
/** @type {Map<string, Promise<{show?: (path: string) => void, hide?: () => void}>>} The tabs mounted, by name */
const mounted = new Map();
/** @type {PromiseWithResolvers<void>} Resolved once the hub listed its plugins */
const listed = Promise.withResolvers();
let timer = 0;

/** @param {string} name */
export const pluginTitle = (name) => plugins.get(name)?.title || name;

export async function loadPlugins() {
	try {
		/** @type {Plugin[]} */
		const told = await (await api("/api/plugins")).json();
		for (const plugin of told) {
			if (!plugins.has(plugin.name)) addButton(plugin);
			plugins.set(plugin.name, plugin);
		}
		listed.resolve();
		render();
		placeContext();
		refreshBeside();
	} catch { /* asked again at the next refresh */ }
	clearTimeout(timer);
	timer = setTimeout(() => { if (!document.hidden) loadPlugins(); else timer = setTimeout(loadPlugins, REFRESH_MS); }, REFRESH_MS);
}

/** @param {Plugin} plugin */
export function drawn(plugin) {
	const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
	svg.setAttribute("viewBox", "0 0 24 24");
	svg.setAttribute("aria-hidden", "true");
	const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
	path.setAttribute("d", plugin.icon);
	svg.append(path);
	return svg;
}

/** @param {Plugin} plugin */
function addButton(plugin) {
	const button = element("button", "plugin-view");
	button.type = "button";
	button.dataset.view = `p:${plugin.name}`;
	button.title = plugin.title;
	button.setAttribute("aria-label", plugin.title);
	const svg = drawn(plugin);
	button.append(svg, element("span", "plugin-badge"));
	button.onclick = () => showPlugin(plugin.name);
	$("views").querySelector('[data-view="consumption"]').before(button);
	// The bar of the views is hidden on a phone, whose drawer has them
	const phone = element("button", "icon small gear plugin-open");
	phone.type = "button";
	phone.title = plugin.title;
	phone.setAttribute("aria-label", plugin.title);
	phone.append(/** @type {Node} */ (svg.cloneNode(true)));
	phone.onclick = () => showPlugin(plugin.name);
	$("open-consumption").before(phone);
}

function render() {
	const rows = [];
	for (const plugin of plugins.values()) {
		const badge = $("views").querySelector(`[data-view="p:${plugin.name}"] .plugin-badge`);
		badge.textContent = plugin.waiting.length ? String(plugin.waiting.length) : "";
		for (const waiting of plugin.waiting) {
			const row = element("button", "plugin-waiting");
			row.type = "button";
			row.append(element("strong", "", waiting.title), element("span", "", `${plugin.title} · ${waiting.detail}`));
			row.onclick = () => showPlugin(plugin.name, waiting.path);
			rows.push(row);
		}
	}
	const box = $("plugin-waiting");
	box.hidden = !rows.length;
	box.replaceChildren(...rows);
}

/**
 * @param {string} name
 * @param {string} [path] What of the plugin to show, the rest of the page's address
 * @param {"push" | "replace" | "leave"} [how]
 */
export async function showPlugin(name, path = "", how) {
	mounted.get(state.plugin)?.then((tab) => tab.hide?.());
	state.plugin = name;
	state.pluginPath = path;
	showPage("plugin", how);
	renderPluginTalks();
	await listed.promise;
	if (!plugins.has(name)) {
		showPage("", "replace");
		return;
	}
	$("plugin-title").textContent = plugins.get(name).title;
	nameTab();
	for (const root of $("plugin-body").children) /** @type {HTMLElement} */ (root).hidden = root.id !== `plugin-${name}`;
	try {
		const tab = await (mounted.get(name) || mount(name));
		if (state.page === "plugin" && state.plugin === name) tab.show?.(state.pluginPath);
	} catch (error) {
		mounted.delete(name);
		$(`plugin-${name}`)?.remove();
		notice(reason(error));
	}
}

/** @param {string} name */
function mount(name) {
	const root = element("div", "plugin-root");
	root.id = `plugin-${name}`;
	$("plugin-body").append(root);
	const made = loaded(name).then(({ module, claire }) => module.mount(root, claire) || {});
	mounted.set(name, made);
	return made;
}

// The module of a plugin, with what the page gives it
/** @param {string} name */
export async function loaded(name) {
	const href = `/plugins/${name}/tab.css`;
	if (!document.querySelector(`link[href="${href}"]`)) {
		const style = element("link");
		style.rel = "stylesheet";
		style.href = href;
		document.head.append(style);
	}
	const claire = {
		/** @type {(path: string, init?: RequestInit) => Promise<Response>} */
		api: (path, init) => api(`/api/plugins/${name}${path}`, init),
		/** @param {string} conversation */
		open: (conversation) => open(conversation),
		/** @param {string} path @param {"push" | "replace"} [how] */
		go: (path, how) => {
			state.pluginPath = path;
			visited(how);
		},
		french: navigator.language.toLowerCase().startsWith("fr"),
		notice,
		reason,
		changed: loadPlugins,
	};
	return { module: await import(`/plugins/${name}/tab.js`), claire };
}

export function leavePlugin() {
	mounted.get(state.plugin)?.then((tab) => tab.hide?.());
}

/** @param {string} path An address of the page, as a notification gives it */
export function openPath(path) {
	const [, page, name, ...rest] = path.split("/");
	if (page === "p") showPlugin(name, rest.length ? `/${rest.join("/")}` : "");
}
