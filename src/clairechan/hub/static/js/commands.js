// @ts-check

import { state } from "./state.js";
import { $, PHONE, element } from "./dom.js";
import { t, when } from "./i18n.js";
import { api } from "./hub.js";
import { isBusy, newest, sectionHead, sectionIcon, title } from "./conversations.js";
import { showTasks, stateOf } from "./tasks.js";

// The background commands of every conversation, in the drawer beside the sister sessions. The hub tells how many run in each:
// the commands themselves are asked of the machine only while the drawer shows, again once that number or the turn changes

/** @typedef {{id: string, command: string, description: string, started: number, ended: number, status: string, code: number | null}} Task */
/** @typedef {{key: string, tasks: Task[] | null}} Reading What a machine told, null until it answers or when it does not */

// How many conversations are asked for their ended commands once the section is unfolded, and how many of these it lists
const ASKED = 10;
const LISTED = 20;
const DOTS = { running: "running", completed: "done", failed: "failed" };

/** @type {Map<string, Reading>} */
const readings = new Map();
let unfolded = false;

/** @param {Task} task */
const runs = (task) => task.status === "running";

export function forgetCommands() {
	readings.clear();
}

/** @param {string} id */
async function read(id) {
	const key = `${state.live[id].tasks} ${isBusy(id)}`;
	const before = readings.get(id);
	if (before?.key === key) return;
	/** @type {Reading} */
	const reading = { key, tasks: before?.tasks || null };
	readings.set(id, reading);
	try {
		reading.tasks = (await (await api(`/api/conversations/${encodeURIComponent(id)}/tasks`)).json()).tasks;
	} catch {
		// The count the hub told stays, and opening the conversation's own panel says why
		reading.tasks = null;
	}
	if (readings.get(id) === reading) renderCommands();
}

/** @param {{conversation: Protocol.ToClient.Listed, task: Task}} command */
function commandItem({ conversation, task }) {
	const item = element("button", "item command");
	item.type = "button";
	item.title = `${task.command}\n${stateOf(task)}`;
	const meta = element("span", "meta");
	const dot = element("span", `child-state ${DOTS[task.status] || ""}`);
	dot.setAttribute("aria-label", t(`task_${task.status}`));
	meta.append(element("span", "", when(task.ended || task.started)), dot);
	item.append(element("span", "label", task.description || task.command), meta, element("span", "of", title(conversation)));
	item.onclick = () => showTasks(conversation.id, task.id);
	return item;
}

export function renderCommands() {
	const held = [...state.conversations.values()].filter(({ id, runner }) => state.live[id] && state.runners.includes(runner)).sort(newest);
	// A machine that comes back is asked again, as its commands may have ended with it
	for (const id of readings.keys()) if (!held.some((conversation) => conversation.id === id)) readings.delete(id);
	if (!document.hidden && (!PHONE.matches || $("drawer").classList.contains("open"))) {
		held.forEach(({ id }, place) => {
			if (state.live[id].tasks || readings.get(id)?.tasks?.some(runs) || (unfolded && place < ASKED)) read(id);
		});
	}
	const commands = held.flatMap((conversation) => (readings.get(conversation.id)?.tasks || []).map((task) => ({ conversation, task })));
	const running = commands.filter(({ task }) => runs(task)).sort((a, b) => b.task.started - a.task.started);
	const ended = commands.filter(({ task }) => !runs(task)).sort((a, b) => b.task.ended - a.task.ended).slice(0, LISTED);
	const untold = held.filter(({ id }) => !readings.get(id)?.tasks).reduce((sum, { id }) => sum + state.live[id].tasks, 0);
	const head = sectionHead({
		icon: sectionIcon("M5 5h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2zM7 10l3 2.5L7 15M12.5 15H16"),
		name: t("tasks"), hint: t("commandsTitle"), open: unfolded, running: running.length + untold,
		toggle: () => {
			unfolded = !unfolded;
			renderCommands();
		},
	});
	const rows = [...running, ...(unfolded ? ended : [])].map(commandItem);
	const empty = unfolded && !rows.length ? [element("p", "no-command", t("noEndedCommands"))] : [];
	$("commands").replaceChildren(...(held.length ? [head, ...rows, ...empty] : []));
}
