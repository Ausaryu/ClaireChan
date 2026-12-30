// @ts-check

import { state } from "./state.js";
import { element } from "./dom.js";
import { t } from "./i18n.js";
import { api, send } from "./hub.js";
import { isBusy } from "./conversations.js";
import { describe } from "./steps.js";
import { showTasks } from "./tasks.js";
import { notice, renderThread } from "./thread.js";
import { compact } from "./usage.js";
import { written } from "./writing.js";

// The line under a working conversation: the time since the request, the tokens written, its steps, the background commands
// and sister sessions running, what it does now

/** @param {number} seconds */
export function clock(seconds) {
	const total = Math.max(0, Math.floor(seconds));
	if (total < 60) return `${total}s`;
	if (total < 3600) return `${Math.floor(total / 60)}m ${total % 60}s`;
	return `${Math.floor(total / 3600)}h ${Math.floor((total % 3600) / 60)}m`;
}

// The tools of Claude Code whose call it can leave to run in the background, which Codex's `shell` is not
const BACKGROUND_TOOLS = new Set(["Bash", "PowerShell", "Agent", "Task"]);
// A shorter call ends before its button could be pressed
const BACKGROUND_AFTER_S = 3;

// The call the turn waits for, when it may go on in the background
/** @param {string} id */
function waited(id) {
	const last = state.events.get(id)?.at(-1);
	const able = last?.kind === "tool" && BACKGROUND_TOOLS.has(last.tool) && !last.input?.run_in_background;
	return able && last.id !== state.backgrounded && Date.now() / 1000 - last.at >= BACKGROUND_AFTER_S ? last : null;
}

// The model takes a few seconds to answer, more with a long conversation
const QUIET_AFTER_S = 30;

/** @param {string} id */
const isQuiet = (id) => !isResting(id) && (state.live[id]?.quiet || 0) >= QUIET_AFTER_S;

/** @param {Record<string, any>} last */
function activity(last) {
	if (written()) return t("progressWriting");
	if (last.kind === "tool" && last.id !== state.backgrounded) return describe(last.tool, last.input);
	return t(last.kind === "prompt" && last.text?.startsWith("/compact") ? "progressCompacting" : "progressThinking");
}

// What ends a turn
const ENDED = new Set(["reply", "failed", "died"]);

// The message that opens the turn of a sister session at rest, until its steps tell it
/** @param {string} id */
export function opening(id) {
	const last = state.events.get(id)?.at(-1);
	const rests = !last || ENDED.has(last.kind) || !isBusy(id);
	return rests ? (state.queues[id] || []).find((item) => item.state === "sent" || item.state === "taken") : undefined;
}

// Whether the turn ended while background commands run on, whose end starts another
/** @param {string | null} id */
export const isResting = (id) => Boolean(id && state.live[id]?.tasks) && !isBusy(id) && !opening(id);

// The machine tells the commands with the steps of a turn only: at rest, the page asks it whether they still run
const RESTING_CHECK_MS = 10_000;
/** @type {{ id: string, at: number, task?: { started: number, description: string, command: string } }} */
let checked = { id: "", at: 0 };

/** @param {string} id */
async function checkResting(id) {
	if (document.hidden || (checked.id === id && Date.now() - checked.at < RESTING_CHECK_MS)) return;
	checked = { id, at: Date.now(), task: checked.id === id ? checked.task : undefined };
	const asked = checked;
	try {
		const told = await (await api(`/api/conversations/${encodeURIComponent(id)}/tasks?task=`)).json();
		if (asked !== checked || !isResting(id)) return;
		const running = told.tasks.filter((task) => task.status === "running");
		checked.task = running.at(-1);
		state.live[id] = { ...state.live[id], tasks: running.length };
		if (!running.length && id === state.current) renderThread(true);
	} catch {
		// Its machine is away: the line stays as last told
	}
}

/** @param {string} id */
function restingLine(id) {
	const { tasks } = state.live[id];
	const task = checked.id === id ? checked.task : undefined;
	return [
		t(tasks > 1 ? "restingTasks" : "restingTask", tasks), task && clock(Date.now() / 1000 - task.started), task && (task.description || task.command),
	].filter(Boolean).join(" \u00b7 ");
}

/** @param {string} id */
function line(id) {
	if (isResting(id)) return restingLine(id);
	const events = state.events.get(id) || [];
	const message = opening(id);
	const turn = message ? [{ ...message, kind: "prompt" }] : events.slice(events.map((event) => event.kind).lastIndexOf("prompt"));
	if (!turn.length) return "";
	const since = clock(Date.now() / 1000 - turn[0].at);
	const { tokens, tasks, quiet } = state.live[id] || { tokens: 0, tasks: 0 };
	// Alone with the time, as a phone cuts the end of a longer line
	if (isQuiet(id)) return `${since} \u00b7 ${t("progressQuiet", clock(quiet || 0))}`;
	const steps = turn.filter((event) => event.kind === "tool").length;
	const sisters = [...state.conversations.values()].filter((conversation) => conversation.child === "running").length;
	return [
		since,
		// Until its first step, the tokens told are those of the turn before, unless its terminal counts them
		(turn.length > 1 || quiet !== undefined) && tokens && t("progressTokens", compact.format(tokens)),
		steps && t(steps > 1 ? "progressSteps" : "progressStep", steps),
		tasks && t(tasks > 1 ? "progressTasks" : "progressTask", tasks),
		sisters && t(sisters > 1 ? "progressSisters" : "progressSister", sisters),
		activity(turn.at(-1)),
	].filter(Boolean).join(" \u00b7 ");
}

// A press on it lists the background commands
/** @param {string} id */
export function progress(id) {
	const button = element("button", isQuiet(id) ? "progress quiet" : "progress", line(id));
	button.onclick = () => showTasks(id);
	return button;
}

// Beside it, leaves the call the turn waits for running in the background: the turn goes on, with the messages that waited for it
/** @param {string} id */
export function backgroundButton(id) {
	const button = element("button", "to-background", t("runInBackground"));
	button.type = "button";
	button.title = t("runInBackgroundTitle");
	button.hidden = !waited(id);
	button.onclick = () => {
		if (!send({ kind: "background", conversation: id })) return notice(t("noConnection"));
		state.backgrounded = waited(id)?.id;
		tick();
	};
	return button;
}

function tick() {
	const node = document.querySelector(".typing .progress");
	if (!node || !state.current) return;
	if (isResting(state.current)) checkResting(state.current);
	node.textContent = line(state.current);
	node.classList.toggle("quiet", isQuiet(state.current));
	/** @type {HTMLButtonElement} */
	const button = document.querySelector(".typing .to-background");
	button.hidden = !waited(state.current);
}
setInterval(tick, 1000);
