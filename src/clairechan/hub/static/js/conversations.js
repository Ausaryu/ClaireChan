// @ts-check

import { CHILDREN_KEY, CURRENT_KEY, save, state } from "./state.js";
import { dayRows, pinnedRows } from "./days.js";
import { $, closeDrawer, element } from "./dom.js";
import { ask, confirmAction } from "./dialog.js";
import { t, when } from "./i18n.js";
import { api, reason, send } from "./hub.js";
import { notice, renderThread, toBottom } from "./thread.js";
import { clearAttachments, renderAttachments } from "./attachments.js";
import { renderUsage } from "./usage.js";
import { accountPicker } from "./accounts.js";
import { contextOpen, placeContext, refreshContext, renderGauge } from "./context.js";
import { chosen, machineBadge, machineMover, machineName, machinePicker, modelPickers, renderRunners } from "./machines.js";
import { listen } from "./voice.js";
import { follow } from "./writing.js";
import { renderCall } from "./call.js";
import { nameTab, visited } from "./address.js";
import { post, settle } from "./outbox.js";
import { renderAwaiting, seen, terminalSection } from "./overview.js";
import { renderCommands } from "./commands.js";
import { showTables } from "./tables/page.js";
import { editRow, editedIn, leaveTitle, secondClick } from "./retitle.js";
import { discordLogo, renderPosts } from "./discord/posts.js";

// A child session Claire started in the background: read only, told by the PC as it runs, then ends or fails
const CHILD_STATES = { running: "childRunning", done: "childDone", failed: "childFailed" };
export const isChild = (id) => Boolean(state.conversations.get(id)?.child);

// The voices of the round tables, which are read at their table and not among the conversations
/** @param {string} id */
export const isVoice = (id) => state.tables.some((table) => table.conversations.includes(id));

// A turn runs: one sent through the hub, or a child session still at work
export function isBusy(id) {
	return state.busy.has(id) || state.conversations.get(id)?.child === "running";
}

function childState(conversation) {
	return element("span", `child-state ${conversation.child}`, t(CHILD_STATES[conversation.child] || "childDone"));
}

/** @param {string} lines The path it draws */
export function sectionIcon(lines) {
	const icon = document.createElementNS("http://www.w3.org/2000/svg", "svg");
	icon.setAttribute("viewBox", "0 0 24 24");
	icon.setAttribute("aria-hidden", "true");
	icon.classList.add("child-icon");
	const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
	path.setAttribute("d", lines);
	icon.append(path);
	return icon;
}

// A branch leaving the main line, the mark of a child session in the list and the bar
const childIcon = () => sectionIcon("M6 3v12M6 15a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM18 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM18 9c0 5-12 4-12 6");

// The conversation the PC's voice talks to, which its push to talk goes to
function voiceBadge() {
	const badge = element("span", "voice", t("assistant"));
	badge.title = t("voiceBadge");
	return badge;
}

export function title(conversation) {
	return conversation?.title || t("newConversation");
}

// Conversations

/**
 * The settings or the consumption take the place of the conversation, until one is opened or the back button pressed
 * @param {string} page
 * @param {"push" | "replace" | "leave"} [how] What becomes of the tab's history, as `visited` has it
 */
export function showPage(page, how) {
	state.page = page;
	for (const id of ["settings", "consumption", "maps", "live", "tables", "plugin", "meetings", "discord"]) $(id).hidden = id !== page;
	document.querySelector("main").hidden = Boolean(page);
	for (const button of $("views").querySelectorAll("button")) {
		if (button.dataset.view === (page === "plugin" ? `p:${state.plugin}` : page)) button.setAttribute("aria-current", "page");
		else button.removeAttribute("aria-current");
	}
	if (page) $(page).append($("call-bar"));
	else $("composer").before($("call-bar"));
	renderCall();
	placeContext();
	closeDrawer();
	visited(how);
}

// The conversation an address or a link names, or the new one, which tells that it is gone once the hub said those it has
export function known(id) {
	state.missing = state.greeted && Boolean(id) && !state.conversations.has(id);
	return state.missing ? "" : id;
}

/** @param {string} id @param {number} [through] @param {"push" | "replace"} [how] */
export async function open(id, through = 0, how) {
	state.current = known(id);
	showPage("", state.missing ? "replace" : how);
	await show(state.current, through);
}

// The same behind the page or the drawer that is open
export async function show(id, through = 0) {
	leaveTitle(id);
	state.current = id;
	state.opening = "";
	save(CURRENT_KEY, id);
	listen();
	follow();
	state.unread.delete(id);
	state.stick = true;
	renderAll();
	seen();
	if (contextOpen() || isChild(id)) refreshContext();
	// The gauge of the header shows what the panel would, asked once: measuring costs the conversation's machine a process
	else if (id && !state.contexts[id]) send({ kind: "context", conversation: id });
	if (through && !state.events.get(id)?.some((event) => event.id === through)) await loadHistory(id, through);
	else if (id && !state.loaded.has(id) && !state.loading.has(id)) await loadHistory(id);
	if (through && state.current === id) {
		const match = $("thread").querySelector(`[data-event="${through}"]`);
		if (!match) return;
		match.classList.add("match");
		if (match instanceof HTMLDetailsElement) match.open = true;
		/** @type {HTMLButtonElement | null} */
		const unfold = match.querySelector(".unfold");
		if (match.classList.contains("folded")) unfold?.click();
		state.stick = false;
		match.scrollIntoView({ block: "center" });
	}
}

// A conversation's history, and the events that came while it was fetched, which a new hello or its deletion drops
export async function loadHistory(id, through = 0) {
	const arrived = [];
	state.loaded.delete(id);
	state.loading.set(id, arrived);
	state.unreachable.delete(id);
	try {
		const response = await api(`/api/conversations/${encodeURIComponent(id)}/events?recent=1&through=${through}`);
		const events = await response.json();
		if (state.loading.get(id) !== arrived) return;
		if (response.headers.get("X-Earlier") === "1") state.earlier.add(id);
		else state.earlier.delete(id);
		const known = new Set(events.map((event) => event.id));
		const history = [...events, ...arrived.filter((event) => !event.id || !known.has(event.id))];
		state.events.set(id, history);
		state.loaded.add(id);
		settle(id);
	} catch (error) {
		if (state.loading.get(id) !== arrived) return;
		state.unreachable.set(id, reason(error));
	}
	state.loading.delete(id);
	if (id === state.current) renderThread();
}

export async function earlier() {
	const id = state.current;
	const history = state.events.get(id);
	const thread = $("thread");
	try {
		const response = await api(`/api/conversations/${encodeURIComponent(id)}/events?recent=1&before=${history[0].id}`);
		const previous = await response.json();
		if (history !== state.events.get(id)) return;
		if (response.headers.get("X-Earlier") !== "1") state.earlier.delete(id);
		state.events.set(id, previous.concat(history));
		if (id !== state.current) return;
		const offset = thread.scrollHeight - thread.scrollTop;
		state.stick = false;
		renderThread();
		thread.scrollTop = thread.scrollHeight - offset;
	} catch (error) {
		if (id === state.current) notice(reason(error));
	}
}

let pendingSearch;
let searching;
const normalized = (text) => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();

export function search() {
	clearTimeout(pendingSearch);
	searching?.abort();
	const query = /** @type {HTMLInputElement} */ ($("search")).value.trim();
	const results = $("matches");
	results.hidden = !query;
	$("list").hidden = $("posts").hidden = $("children").hidden = $("commands").hidden = Boolean(query);
	results.replaceChildren();
	renderAwaiting();
	if (!query) return;

	const words = normalized(query).split(/\s+/);
	for (const conversation of state.conversations.values()) {
		const label = normalized(title(conversation));
		if (words.every((word) => label.includes(word))) results.append(conversationItem(conversation));
	}
	const controller = new AbortController();
	searching = controller;
	pendingSearch = setTimeout(async () => {
		try {
			const response = await api(`/api/search?q=${encodeURIComponent(query)}`, { signal: controller.signal });
			const matches = await response.json();
			if (controller.signal.aborted) return;
			for (const { conversation, id, excerpt } of matches) {
				const item = state.conversations.get(conversation);
				if (!item) continue;
				const button = conversationItem(item);
				button.append(element("span", "excerpt", excerpt));
				button.onclick = () => open(conversation, id);
				results.append(button);
			}
			if (!results.childElementCount) results.textContent = t("noMatches");
		} catch (error) {
			if (!controller.signal.aborted) results.append(element("div", "alert", reason(error)));
		}
	}, 180);
}

/** Sends `text` to the open conversation, with `pictures`, or else the ones waiting in the composer. */
export function prompt(text, pictures) {
	text = text.trim();
	const images = pictures || state.attachments.map(({ type, data }) => ({ type, data }));
	if (!text && !images.length) return false;
	const first = state.current ? {} : { runner: state.picked || "", ...state.draft };
	post({ kind: "prompt", conversation: state.current, text, images, ...first });
	if (images.length && !pictures) clearAttachments();
	renderThread(true);
	toBottom();
	return true;
}

export async function rename(conversation) {
	const name = conversation && await ask(t("renamePrompt"), conversation.title || "");
	if (name?.trim()) send({ kind: "rename", conversation: conversation.id, title: name.trim() });
}

export function pin(conversation) {
	if (!send({ kind: "pin", conversation: conversation.id, on: !conversation.top_at })) notice(t("noConnection"));
}

export async function remove(conversation) {
	if (conversation && await confirmAction(t("deleteConfirm", title(conversation)), "delete")) send({ kind: "delete", conversation: conversation.id });
}

// Rendering

export function renderAll() {
	renderRunners();
	renderList();
	renderBar();
	renderThread();
	renderUsage();
}

// The folder and git branch the conversation works in, as its runner told them at the end of its last turn

function renderPlace(conversation) {
	const place = conversation && (state.places[conversation.id] || { cwd: conversation.cwd, branch: "" });
	$("place").hidden = !place || !(place.cwd || place.branch);
	if ($("place").hidden) return;
	$("place").replaceChildren();
	if (place.cwd) {
		// A narrow screen wraps the folder after one of its separators rather than inside a name
		const folder = element("span", "folder");
		folder.append(...place.cwd.split(/(?<=[\\/])/).flatMap((part) => [part, document.createElement("wbr")]));
		$("place").append(folder);
	}
	if (place.branch) $("place").append(element("span", "branch", place.branch));
}

function conversationItem(conversation) {
	const child = conversation.child ? ` child ${conversation.child}` : "";
	const item = element("button", `item${child}${conversation.id === state.current ? " current" : ""}`);
	item.type = "button";
	item.append(element("span", "label", title(conversation)));
	const meta = element("span", "meta");
	meta.append(element("span", "", when(conversation.updated)));
	if (conversation.child) {
		const status = t(CHILD_STATES[conversation.child] || "childDone");
		const dot = element("span", `child-state ${conversation.child}`);
		dot.setAttribute("aria-label", status);
		meta.append(dot);
		item.title = `${status} · ${machineName(conversation.runner || "pc")}`;
	} else {
		if (conversation.runner) meta.append(machineBadge(conversation.runner));
		if (conversation.runner) item.title = machineName(conversation.runner);
		if (conversation.id === state.voice) meta.append(voiceBadge());
		if (state.busy.has(conversation.id)) meta.append(element("span", "busy", t("working")));
	}
	if (state.unread.has(conversation.id)) meta.append(element("span", "unread", t("fresh")));
	item.append(meta);
	item.onclick = (event) => (secondClick(conversation.id, event) ? editRow(conversation, item) : open(conversation.id));
	return item;
}

// The child sessions that stay unfolded: those running or open, those ended (even unread) only once the section is unfolded
function childShown(child, open, current) {
	return open || child.child === "running" || child.id === current;
}

/**
 * The head of a section at the foot of the drawer, which folds what ended
 * @param {{icon: SVGElement, name: string, hint: string, open: boolean, running: number, toggle: () => void}} section
 */
export function sectionHead({ icon, name, hint, open, running, toggle }) {
	const head = element("button", `section-head${open ? " open" : ""}`);
	head.type = "button";
	head.title = hint;
	head.setAttribute("aria-expanded", String(open));
	head.append(icon, element("span", "section-name", name));
	if (running) head.append(element("span", "busy", t("childCount", running)));
	head.onclick = toggle;
	return head;
}

// The child sessions sit under the conversations, at the foot of the drawer: those running or open always, those ended once unfolded
function childSection(children) {
	const running = children.filter((child) => child.child === "running").length;
	const shown = (child) => childShown(child, state.childrenOpen, state.current);
	const folded = children.filter((child) => !shown(child));
	const hidden = folded.length;
	const toggle = () => {
		state.childrenOpen = !state.childrenOpen;
		save(CHILDREN_KEY, state.childrenOpen ? "1" : "");
		renderChildren();
	};
	const head = sectionHead({
		icon: childIcon(), name: t("childSessions"), hint: t("childSessionTitle"), open: state.childrenOpen, running, toggle,
	});
	if (hidden) head.append(element("span", "count", t("childHidden", hidden)));
	if (folded.some((child) => state.unread.has(child.id))) head.append(element("span", "unread", t("fresh")));
	return [head, ...children.filter(shown).map(conversationItem)];
}

export const newest = (a, b) => b.updated - a.updated;

function renderChildren() {
	if (editedIn($("children"))) return;
	const children = [...state.conversations.values()].filter((item) => item.child && !item.plugin && !item.top_at).sort(newest);
	$("children").replaceChildren(...(children.length ? childSection(children) : []), ...terminalSection());
}

export function renderList() {
	// Those a plugin started are listed in its tab, unless the user pinned one
	const items = [...state.conversations.values()].filter((item) => !isVoice(item.id) && (!item.plugin || item.top_at));
	// In the order they were pinned, so that each keeps its place, sister sessions among them
	const pinned = items.filter((item) => item.top_at).sort((a, b) => a.top_at - b.top_at);
	const others = items.filter((item) => !item.top_at && !item.child && !item.post).sort(newest);
	// A row under the finger or being renamed is not replaced: the list is drawn again afterwards
	if (!$("list").querySelector(".swipe-row.dragging") && !editedIn($("list"))) {
		$("list").replaceChildren(...pinnedRows(pinned, conversationItem), ...dayRows(others, conversationItem));
	}
	renderPosts(conversationItem);
	renderChildren();
	renderPluginTalks();
	renderAwaiting();
	renderCommands();
}

// The conversations the plugin shown started, folded above its tab
export function renderPluginTalks() {
	const talks = [...state.conversations.values()].filter((item) => item.plugin === state.plugin).sort(newest);
	const box = $("plugin-talks");
	box.hidden = !talks.length;
	const head = element("summary", "", `${t("conversations")} (${talks.length})`);
	const list = element("div", "plugin-talk-list");
	list.append(...talks.map(conversationItem));
	box.replaceChildren(head, list);
}

export function renderBar() {
	const conversation = state.conversations.get(state.current);
	$("title").textContent = title(conversation);
	nameTab();
	for (const id of ["call", "tasks", "shell", "session-messages", "pin", "rename", "delete", "more", "toggle-context"]) $(id).hidden = !conversation;
	$("pin").setAttribute("aria-pressed", String(Boolean(conversation?.top_at)));
	$("pin").title = $("pin").ariaLabel = $("pin").querySelector("span").textContent = t(conversation?.top_at ? "unpin" : "pin");
	renderCall();
	placeContext();
	renderGauge();
	const child = Boolean(conversation?.child);
	// Either way round: a sister session becomes a conversation, and a conversation of a Claude account a sister session
	const swap = $("promote");
	swap.hidden = !conversation || Boolean(conversation.post) || isBusy(conversation.id) || (!child && (!conversation.account || chosen(conversation).chatgpt));
	swap.title = swap.ariaLabel = swap.querySelector("span").textContent = t(child ? "promote" : "makeSister");
	const pc = Boolean(conversation) && !child && state.runners.includes("pc");
	const assistant = /** @type {HTMLButtonElement} */ ($("listen"));
	const attached = pc && conversation.id === state.voice;
	assistant.hidden = !pc;
	assistant.disabled = pc && !attached && conversation.runner !== "pc" && isBusy(conversation.id);
	assistant.setAttribute("aria-pressed", String(attached));
	assistant.title = t(attached ? "unlisten" : "listen");
	/** @type {HTMLTextAreaElement} */ ($("text")).placeholder = t(child ? "writeToChild" : "writeTo");
	const runner = conversation?.runner;
	const away = Boolean(runner) && !state.runners.includes(runner);
	$("away").hidden = !away;
	$("away").textContent = away ? t("awayNote", machineName(runner)) : "";
	// News of the hub must not take the model menu from under the finger: the bar is drawn again once it closes
	if ($("where").querySelector(".model-menu:popover-open")?.getAttribute("data-conversation") === state.current) return;
	$("where").replaceChildren();
	renderAttachments();
	if (child) {
		const tag = element("span", "info child-tag", t("childSession"));
		tag.title = t("childSessionTitle");
		tag.prepend(childIcon());
		$("where").append(tag, childState(conversation));
	}
	if (conversation?.post) {
		const tag = element("span", "info discord-tag", t("discord"));
		tag.title = t("discordPostsTitle");
		tag.prepend(discordLogo());
		$("where").append(tag, machineBadge(conversation.runner));
	} else if (!conversation) $("where").append(machinePicker());
	else $("where").append(machineMover(conversation));
	// A sister session started before its machine told its account still takes another one
	if (runner && (conversation.account || child)) $("where").append(...accountPicker(conversation));
	$("where").append(...modelPickers(conversation || state.draft));
	if (conversation && state.busy.has(conversation.id)) $("where").append(element("span", "busy", t("working")));
	const table = state.tables.find((each) => !each.deleted && (each.convener === state.current || each.conversations.includes(state.current)));
	if (conversation && table) {
		const seen = element("button", "info model-button", t("table"));
		seen.type = "button";
		seen.title = table.title;
		seen.onclick = () => showTables(table.id);
		$("where").append(seen);
	}
	renderPlace(conversation);
	$("stop").hidden = !conversation || !isBusy(conversation.id);
}
