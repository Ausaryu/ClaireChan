// @ts-check

import { state } from "./state.js";
import { $ } from "./dom.js";
import { t } from "./i18n.js";
import { title } from "./conversations.js";

// The address of what the page shows, so that a reload, a bookmark or the browser's history comes back to it:
// /c/<conversation>, /maps/<map>, /tables/<round table>, /meetings/<meeting>, /discord/<channel>,
// a page by its name, or / for a new conversation

function path() {
	if (state.page === "maps" && state.map) return `/maps/${state.map}`;
	if (state.page === "tables" && state.table) return `/tables/${state.table}`;
	if (state.page === "plugin") return `/p/${state.plugin}${state.pluginPath}`;
	if (state.page === "meetings" && state.meeting) return `/meetings/${state.meeting}`;
	if (state.page === "discord" && state.discord) return `/discord/${state.discord}`;
	if (state.page) return `/${state.page}`;
	return state.current ? `/c/${state.current}` : "/";
}

// The tab, and its line in the browser's history, tell what it shows
export function nameTab() {
	let shown = state.current && title(state.conversations.get(state.current));
	const titled = { maps: "map-title", tables: "tables-title", meetings: "meetings-title", discord: "discord-title", plugin: "plugin-title" }[state.page];
	if (state.page) shown = titled ? $(titled).textContent : t(state.page);
	document.title = [shown, $("her-name").textContent].filter(Boolean).join(" · ");
}

/**
 * Gives the tab the address of what it now shows: a new entry of its history, or the current one when it is replaced.
 * To leave a page goes back when what it covered is the entry before, so that closing pages never adds up entries
 * that Android's back button would open again
 * @param {"push" | "replace" | "leave"} how
 */
export function visited(how = "push") {
	const { pathname, search } = location;
	const to = path();
	if (to !== pathname) {
		if (how === "leave" && window.history.state?.from === to) window.history.back();
		else if (how === "push") window.history.pushState({ from: pathname }, "", to + search);
		else window.history.replaceState(window.history.state, "", to + search);
	}
	nameTab();
}
