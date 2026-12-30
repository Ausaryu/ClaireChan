// @ts-check

import { state } from "./state.js";
import { element } from "./dom.js";
import { stamp, t } from "./i18n.js";
import { api, reason } from "./hub.js";
import { FOREIGN, foreign, rich } from "./markdown.js";
import { steps } from "./steps.js";
import { machineName } from "./machines.js";
import { open } from "./conversations.js";
import { doing } from "./overview.js";

// A session the user runs or ran in a terminal, read on its machine when it is opened and never kept: the last steps of it,
// read again while it runs, and a button that goes on with it here

const REFRESH_MS = 4000;

/** @param {string} runner @param {string} id */
export function showSession(runner, id) {
	const address = `/api/sessions/${encodeURIComponent(runner)}/${encodeURIComponent(id)}`;
	const dialog = element("dialog", "tasks-dialog session-dialog");
	const heading = element("h1", "", t("terminalSessions"));
	const note = element("p", "", t("loading"));
	const list = element("div", "session-steps");
	const close = element("button", "", t("close"));
	close.onclick = () => dialog.close();
	const go = /** @type {HTMLButtonElement} */ (element("button", "primary", t("continueHere")));
	go.disabled = true;
	const buttons = element("div", "buttons");
	buttons.append(close, go);
	const warning = element("p", "card-note");
	dialog.append(heading, note, list, warning, buttons);
	let timer = 0;
	let drawn = "";

	const refresh = async () => {
		clearTimeout(timer);
		try {
			const told = await (await api(address)).json();
			if (!dialog.isConnected) return;
			const { session, events } = told;
			dialog.ariaLabel = heading.textContent = session.title;
			note.textContent = [doing(session), machineName(runner), session.cwd].filter(Boolean).join(" \u00b7 ");
			// Codex tells nowhere that a terminal holds a session, so that one just written to is left to it
			go.disabled = !told.account || (session.engine === "codex" && session.state === "busy");
			warning.textContent = !told.account ? t("codexSignedOut") : session.state === "ended" ? "" : t(session.engine === "codex" ? "codexStillOpen" : "terminalStillOpen");
			const now = JSON.stringify([events.length, events.at(-1), session.state]);
			if (now !== drawn) {
				const atEnd = !drawn || list.scrollHeight - list.scrollTop - list.clientHeight < 40;
				list.replaceChildren(...(told.cut ? [element("p", "card-note", t("sessionCut"))] : []), ...drawnSteps(id, events, session.state === "busy"));
				if (atEnd) list.scrollTop = list.scrollHeight;
				drawn = now;
			}
			if (session.state !== "ended") timer = setTimeout(refresh, REFRESH_MS);
		} catch (error) {
			note.textContent = reason(error);
			go.disabled = true;
		}
	};
	go.onclick = async () => {
		go.disabled = true;
		try {
			const { conversation } = await (await api(address, { method: "POST" })).json();
			// The hub tells it to every page before it answers, on another connection
			for (let tries = 0; tries < 20 && !state.conversations.has(conversation); tries++) await new Promise((done) => setTimeout(done, 100));
			dialog.close();
			open(conversation);
		} catch (error) {
			note.textContent = reason(error);
			go.disabled = false;
		}
	};
	dialog.onclose = () => {
		clearTimeout(timer);
		dialog.remove();
	};
	document.body.append(dialog);
	dialog.showModal();
	refresh();
}

function drawnSteps(id, events, busy) {
	const results = new Map(events.filter((event) => event.kind === "result").map((event) => [event.use, event]));
	const nodes = [];
	let tools = [];
	const flush = (live) => {
		if (tools.length) nodes.push(steps(tools, results, live));
		tools = [];
	};
	events.forEach((event, index) => {
		if (["tool", "thought"].includes(event.kind)) {
			// What a run is known by, so that one unfolded stays so as the session goes on
			tools.push({ id: `${id}:${event.use || event.at}`, ...event });
			return;
		}
		const next = events.slice(index + 1).find((each) => each.kind !== "thought");
		// The last text of a turn comes again as its reply
		if (!event.text || (event.kind === "said" && next?.kind === "reply" && next.text === event.text)) return;
		if (!["prompt", "said", "reply", "failed"].includes(event.kind)) return;
		flush(false);
		const node = event.kind === "failed" ? element("div", "alert", event.text)
			: event.kind === "prompt" && FOREIGN.test(event.text) ? foreign(event.text)
			: rich(element("div", `msg ${{ prompt: "mine", said: "interim", reply: "hers" }[event.kind]}`), event.text);
		node.append(stamp(event.at));
		nodes.push(node);
	});
	flush(busy);
	return nodes;
}
