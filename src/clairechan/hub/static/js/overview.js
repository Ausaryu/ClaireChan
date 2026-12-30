// @ts-check

import { TERMINALS_KEY, save, state } from "./state.js";
import { $, element } from "./dom.js";
import { ago, t, when } from "./i18n.js";
import { send } from "./hub.js";
import { machineBadge, machineHue, machineName } from "./machines.js";
import { accountLabel, windowName } from "./usage.js";
import { notice } from "./thread.js";
import { open, renderList, title } from "./conversations.js";
import { showSession } from "./own-sessions.js";
import { loadPlugins } from "./plugins.js";

// What the hub tells at a glance: the conversations that wait for the user, the sessions run by hand, and what they chose

const WHY = { asked: "waitsAsked", reply: "waitsReply", failed: "waitsFailed" };
const DOING = { busy: "terminalBusy", waiting: "terminalWaiting", idle: "terminalIdle", ended: "terminalEnded" };
/** @type {Record<string, string>} The dots of the sister sessions, which say the same */
const DOTS = { busy: "running", waiting: "failed", idle: "done", ended: "" };

/** @param {Protocol.ToClient.Overview} [told] */
export function onOverview(told) {
	state.sessions = told?.sessions || {};
	state.awaiting = told?.awaiting || {};
	state.choices = { tell_account: true, tell_quota: true, resume: false, ...told?.choices };
	seen();
	renderList();
	renderChoices();
	// A plugin tells that what it waits for changed this way too
	loadPlugins();
}

// The open conversation is read while it shows, what it asks still waiting for its answer
export function seen() {
	const waiting = state.awaiting[state.current];
	if (waiting && waiting.why !== "asked" && !state.page && document.visibilityState === "visible") send({ kind: "seen", conversation: state.current });
}
document.addEventListener("visibilitychange", seen);

/** @returns {{ runner: string, session: Protocol.ToClient.OwnSession }[]} */
const terminals = () => Object.entries(state.sessions).flatMap(([runner, sessions]) => sessions.map((session) => ({ runner, session })));

// Everything that waits for the user, whatever the machine, the longest waiting first
export function renderAwaiting() {
	const conversations = Object.entries(state.awaiting).flatMap(([id, { why, since }]) => {
		const conversation = state.conversations.get(id);
		return conversation ? [{ since, why: t(WHY[why]), asked: why !== "reply", name: title(conversation), where: conversation.runner, show: () => open(id) }] : [];
	});
	const waiting = terminals().filter(({ session }) => session.state === "waiting").map(({ runner, session }) => ({
		since: session.since, why: t("terminalWaiting"), asked: true, name: session.title, where: runner, show: () => showSession(runner, session.id),
	}));
	const rows = [...conversations, ...waiting].sort((a, b) => a.since - b.since);
	const box = $("awaiting");
	box.hidden = !rows.length || Boolean(/** @type {HTMLInputElement} */ ($("search")).value.trim());
	const head = element("div", "day");
	head.append(element("span", "", t("awaiting", rows.length)));
	box.replaceChildren(head, ...rows.map((row) => {
		const item = element("button", row.asked ? "item awaits" : "item");
		item.type = "button";
		item.title = [row.where && machineName(row.where), ago(row.since)].filter(Boolean).join(" \u00b7 ");
		item.append(element("span", "label", row.name), element("span", "why", row.why));
		item.onclick = row.show;
		return item;
	}));
}

// The sessions of the terminals sit under the sister sessions, machine by machine: those that run always, those that
// ended once unfolded
export function terminalSection() {
	const all = terminals().sort((a, b) => machineName(a.runner).localeCompare(machineName(b.runner))
		|| Number(a.session.state === "ended") - Number(b.session.state === "ended") || b.session.since - a.session.since);
	if (!all.length) return [];
	const shown = all.filter(({ session }) => state.terminalsOpen || session.state !== "ended");
	const head = element("button", `section-head${state.terminalsOpen ? " open" : ""}`);
	head.type = "button";
	head.title = t("terminalsTitle");
	head.setAttribute("aria-expanded", String(state.terminalsOpen));
	head.append(element("span", "section-name", t("terminalSessions")));
	const busy = all.filter(({ session }) => session.state === "busy").length;
	if (busy) head.append(element("span", "busy", String(busy)));
	if (shown.length < all.length) head.append(element("span", "count", t("childHidden", all.length - shown.length)));
	head.onclick = () => {
		state.terminalsOpen = !state.terminalsOpen;
		save(TERMINALS_KEY, state.terminalsOpen ? "1" : "");
		renderList();
		// Its sessions come into view, those of the section above giving way
		const first = $("children").querySelector(".terminal");
		if (state.terminalsOpen && first instanceof HTMLElement) $("children").scrollTop = first.offsetTop - 2 * first.offsetHeight;
	};
	return [head, ...shown.flatMap(({ runner, session }, index) => {
		const item = element("button", "item child terminal");
		item.type = "button";
		item.title = [doing(session), machineName(runner), session.cwd].filter(Boolean).join(" \u00b7 ");
		const dot = element("span", `child-state ${DOTS[session.state]}`);
		dot.setAttribute("aria-label", t(DOING[session.state]));
		const meta = element("span", "meta");
		meta.append(element("span", "", when(session.since)), dot);
		item.append(element("span", "label", session.title || session.id.slice(0, 8)), meta);
		item.onclick = () => showSession(runner, session.id);
		item.style.setProperty("--hue", machineHue(runner));
		if (shown[index - 1]?.runner === runner) return [item];
		const machine = element("div", "terminal-machine");
		machine.append(machineBadge(runner));
		return [machine, item];
	})];
}

/** @param {Protocol.ToClient.OwnSession} session */
export const doing = (session) => `${session.engine === "codex" ? "Codex" : "Claude"} \u00b7 ${t(DOING[session.state])}`;

// Over whichever page is open, as it is about none of the conversations, until it is pressed or was there long enough
const TOAST_MS = 12_000;
function toast(text) {
	const node = element("button", "toast", text);
	node.type = "button";
	node.setAttribute("role", "status");
	node.onclick = () => node.remove();
	setTimeout(() => node.remove(), TOAST_MS);
	document.querySelector(".toast")?.remove();
	document.body.append(node);
}

/** @param {Protocol.ToClient.Alert} alert */
export function onAlert(alert) {
	const label = (name) => accountLabel(name, state.accounts.names);
	if (alert.what === "account") toast(t("accountChanged", alert.machine, label(alert.left), label(alert.account)));
	else toast(t(alert.what === "full" ? "quotaFull" : "quotaFree", label(alert.account), windowName(alert.window), Math.round((alert.used || 0) * 100)));
}

// What is done for every machine: what is told, and whether a conversation its limits stopped goes on by itself
export function renderChoices() {
	const row = (key, label) => {
		const toggle = element("label", "toggle");
		const box = element("input");
		box.type = "checkbox";
		box.checked = state.choices[key];
		box.onchange = () => {
			if (send({ kind: "choose", choices: { ...state.choices, [key]: box.checked } })) return;
			box.checked = !box.checked;
			notice(t("noConnection"));
		};
		toggle.append(element("span", "", t(label)), box);
		return toggle;
	};
	$("choices").replaceChildren(
		element("h3", "", t("choices")), row("resume", "choiceResume"), row("tell_account", "choiceAccount"), row("tell_quota", "choiceQuota"),
		element("p", "card-note", t("choicesHint")),
	);
}
