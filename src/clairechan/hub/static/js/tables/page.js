// @ts-check

import { state } from "../state.js";
import { $, PHONE, element, sendOnEnter } from "../dom.js";
import { t, when } from "../i18n.js";
import { api, reason } from "../hub.js";
import { open, showPage } from "../conversations.js";
import { confirmAction } from "../dialog.js";
import { nameTab } from "../address.js";
import { button } from "../live/panel.js";
import { BIN, action, binnedCard } from "../maps/list.js";
import { HOST, USER, entryOf, follow, read, seated, view, words } from "./model.js";
import { drawPanel, onPanelChange, panel, pick, showPoint, told } from "./panel.js";
import { drawScene, presses, replay, replaying } from "./scene.js";

// The round tables page: the list of them with a box to prepare one, or one of them, the voices around it and what they say

const STEPS = ["proposed", "first", "second", "concluded"];
// The step each stage is at, those without one of their own waiting for the next
/** @type {Record<string, string>} */
const STEP_OF = { proposed: "proposed", first: "first", between: "second", second: "second", debated: "concluded", concluded: "concluded" };

// The conversation that prepares the table asked for last on this page, until that table is there
let preparing = "";

export function wireTables() {
	view.changed = draw;
	onPanelChange(draw);
	Object.assign(presses, {
		seat: pressSeat, point: showPoint,
		add: () => {
			panel.editing = { letter: "" };
			draw();
		},
	});
	$("close-tables").onclick = () => (state.table ? showTables() : showPage("", "leave"));
	$("new-table").onclick = newTable;
	$("table-replay").onclick = replay;
	$("table-delete").onclick = () => remove(view.table);
	$("table-tabs").onclick = (event) => {
		const { tab } = /** @type {HTMLElement} */ (event.target).dataset;
		if (tab !== "subject" && tab !== "debate" && tab !== "synthesis") return;
		Object.assign(panel, { tab, seat: "", editing: null, amending: false });
		draw();
	};

	const subject = /** @type {HTMLTextAreaElement} */ ($("table-subject"));
	sendOnEnter(subject);
	/** @type {HTMLFormElement} */ ($("table-new")).onsubmit = (event) => {
		event.preventDefault();
		if (subject.value.trim()) prepare(subject);
	};
	const text = /** @type {HTMLTextAreaElement} */ ($("table-text"));
	sendOnEnter(text);
	/** @type {HTMLFormElement} */ ($("table-say")).onsubmit = async (event) => {
		event.preventDefault();
		const said = text.value.trim();
		if (!said) return;
		text.value = "";
		const { value } = /** @type {HTMLSelectElement} */ ($("table-to"));
		if (await told({ kind: "say", text: said, to: value })) return;
		text.value ||= said;
	};
}

/**
 * Shows the page on a table, or on the list without one
 * @param {string} [id]
 */
export function showTables(id = "") {
	if (state.table !== id) {
		Object.assign(panel, { tab: "", seat: "", editing: null, amending: false, drawn: "" });
		Object.assign(view, { table: null, error: "" });
		view.doing.clear();
	}
	state.table = id;
	showPage("tables");
	draw();
	if (id) read();
}

/** The list, ready to be told the subject of a new table */
export function newTable() {
	showTables();
	if (!PHONE.matches) $("table-subject").focus();
}

/** @param {HTMLTextAreaElement} subject */
async function prepare(subject) {
	const asked = subject.value.trim();
	subject.value = "";
	$("table-refused").textContent = "";
	try {
		const body = JSON.stringify({ subject: asked, runner: state.picked || "" });
		preparing = (await (await api("/api/tables", { method: "POST", body })).json()).conversation;
	} catch (error) {
		subject.value ||= asked;
		$("table-refused").textContent = reason(error);
	}
	draw();
}

/** @param {string} letter */
function pressSeat(letter) {
	const { table } = view;
	if (letter === USER) $("table-text").focus();
	else if (letter === HOST && table?.conclusion) {
		Object.assign(panel, { tab: "synthesis", seat: "", editing: null });
		draw();
	} else if (letter === HOST) open(table?.convener || "");
	else if (letter) pick(letter);
}

/** Puts a table in the bin, once the user confirmed it
 * @param {{ id: string, title: string }} table
 */
async function remove({ id, title }) {
	if (await confirmAction(t("tableDeleteConfirm", title), "tableDelete")) await change(id, "", "DELETE");
}

/** Puts a table in the bin or takes it out, the hub then telling the list
 * @param {string} id @param {string} path @param {string} method
 */
async function change(id, path, method) {
	const refused = $(state.table ? "table-told" : "table-refused");
	refused.textContent = "";
	await api(`/api/tables/${encodeURIComponent(id)}${path}`, { method }).catch((error) => { refused.textContent = reason(error); });
}

/** The tables as the hub tells them each time one changes, and as the page connects
 * @param {Protocol.ToClient.TableEntry[]} tables
 */
export function onTables(tables) {
	state.tables = tables;
	if (state.page !== "tables") return;
	const made = preparing && tables.find((entry) => entry.convener === preparing);
	if (made && !state.table) {
		preparing = "";
		showTables(made.id);
		return;
	}
	const entry = entryOf(state.table);
	if (view.table && (!entry || entry.deleted)) showTables();
	else if (entry && entry.revision !== view.table?.revision) read();
	draw();
}

/**
 * Follows a step of a conversation, which the page shows when it is one of those at its table
 * @param {string} id
 * @param {Record<string, any>} event
 */
export function followTables(id, event) {
	const { table } = view;
	const here = id === preparing || Boolean(table && (table.convener === id || table.conversations?.includes(id)));
	if (state.page !== "tables" || !here) return;
	if (["asked", "answered", "expired"].includes(event.kind)) read();
	// Whether it works is known once the page took the event
	else if (follow(id, event)) queueMicrotask(draw);
}

function draw() {
	if (state.page !== "tables") return;
	const { table } = view;
	const entry = entryOf(state.table);
	$("tables-list").hidden = Boolean(state.table);
	$("table-area").hidden = !state.table || !table;
	$("table-lost").hidden = !view.error;
	$("table-lost").textContent = view.error;
	$("tables-title").textContent = state.table ? table?.title || entry?.title || "" : t("tables");
	$("table-delete").hidden = !table;
	$("table-replay").hidden = !table || !words(table).length;
	nameTab();
	if (!state.table) {
		drawList();
		$("table-actions").replaceChildren();
		return;
	}
	if (!table) return;

	const stage = entry?.stage || "proposed";
	drawSteps(stage);
	drawActions(stage);
	$("table-replay").setAttribute("aria-pressed", String(replaying()));
	drawScene(table, panel.seat);
	drawPanel(table, stage);
	drawSay(table, stage);
}

/** How far the debate is
 * @param {string} stage
 */
function drawSteps(stage) {
	const at = stage === "decided" ? STEPS.length : STEPS.indexOf(STEP_OF[stage] || "");
	$("table-steps").dataset.stage = stage;
	$("table-steps").replaceChildren(...STEPS.map((step, index) => {
		const line = element("li", "", t(`tableStep_${step}`));
		if (index === at) line.setAttribute("aria-current", "step");
		line.classList.toggle("past", index < at);
		return line;
	}));
	$("table-stage").textContent = t(`tableStage_${stage}`);
}

/** @param {string} stage */
function drawActions(stage) {
	const { table } = view;
	const launch = (/** @type {string} */ text, /** @type {string} */ className) => button(text, () => told({ kind: "start" }), className);
	const synthesis = button(t("tableAskSynthesis"), () => told({ kind: "synthesis" }));
	const stop = button(t("tableStop"), () => told({ kind: "stop" }), "live-action table-stop");
	const concluded = table.stopped ? [launch(t("tableResume"), "live-action")] : [];
	/** @type {Record<string, HTMLButtonElement[]>} */
	const actions = {
		proposed: [launch(t("tableLaunch"), "new")],
		first: [stop], second: [stop],
		between: [launch(t("tableSecond"), "live-action"), stop],
		debated: [synthesis],
		stopped: [launch(t("tableResume"), "new"), ...(words(table).length ? [synthesis] : [])],
		concluded, decided: concluded,
	};
	const signature = `${table.id} ${stage} ${table.stopped} ${words(table).length > 0}`;
	const holder = $("table-actions");
	// A button under the finger is not replaced by a table that changed elsewhere
	if (holder.dataset.for === signature && holder.childElementCount) return;
	holder.dataset.for = signature;
	holder.replaceChildren(...actions[stage]);
}

/** Where the user speaks, once the debate goes on
 * @param {import("./model.js").Table} table
 * @param {string} stage
 */
function drawSay(table, stage) {
	const form = $("table-say");
	form.hidden = stage === "proposed" || Boolean(table.stopped);
	const to = /** @type {HTMLSelectElement} */ ($("table-to"));
	const voices = [["", t("tableEveryone")], ...seated(table).map((seat) => [seat.letter, seat.name])];
	const signature = JSON.stringify(voices);
	if (to.dataset.for !== signature) {
		const { value } = to;
		to.dataset.for = signature;
		to.replaceChildren(...voices.map(([letter, name]) => new Option(name, letter)));
		to.value = voices.some(([letter]) => letter === value) ? value : "";
	}
	$("table-heard").hidden = table.round !== 1;
}

function drawList() {
	const here = preparing && state.conversations.get(preparing);
	$("table-preparing").hidden = !here;
	if (here) {
		const working = state.busy.has(preparing);
		$("table-preparing").replaceChildren(
			element("strong", "", t(working ? "tablePreparing" : "tablePrepared", $("her-name").textContent)),
			element("p", "", working ? view.doing.get(preparing) || t("tableThinks") : ""),
			button(t("liveOpen"), () => open(preparing)),
		);
	}
	const inUse = state.tables.filter((entry) => !entry.deleted);
	const binned = state.tables.filter((entry) => entry.deleted);
	$("tables-none").hidden = inUse.length > 0 || Boolean(here);
	$("tables-cards").replaceChildren(...inUse.map(cardOf));
	$("tables-bin").hidden = !binned.length;
	$("tables-bin-cards").replaceChildren(...binned.map(({ id, title, deleted }) => (
		binnedCard(title, deleted, t("tableRestore"), () => change(id, "/restore", "POST"))
	)));
}

/** @param {Protocol.ToClient.TableEntry} entry */
function cardOf(entry) {
	const card = element("div", "table-card");
	const opening = element("button", "table-open");
	opening.type = "button";
	const stage = element("span", "table-stage", t(`tableStage_${entry.stage}`));
	stage.dataset.stage = entry.stage;
	opening.append(element("strong", "", entry.title), stage, element("span", "table-names", entry.seats.join(", ")), element("time", "", when(entry.updated)));
	opening.onclick = () => showTables(entry.id);
	card.append(opening, action(t("tableDelete"), BIN, () => remove(entry)));
	return card;
}
