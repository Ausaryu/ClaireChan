// @ts-check

import { state, unfolded } from "../state.js";
import { $, element } from "../dom.js";
import { hubText, t, when } from "../i18n.js";
import { EFFORTS } from "../models.js";
import { rich } from "../markdown.js";
import { open } from "../conversations.js";
import { confirmAction } from "../dialog.js";
import { tint } from "../live/cards.js";
import { button, section } from "../live/panel.js";
import { act, answersTo, hueOf, modelName, pointOf, seatOf, seated, view } from "./model.js";
import { doingOf } from "./scene.js";
import { field, voiceForm } from "./voice.js";

// What is beside the table, to read and to decide: its subject and its voices, what they laid and answered, the synthesis,
// or the voice picked

/** @typedef {import("./model.js").Table} Table */
/** @typedef {import("./model.js").Seat} Seat */
/** @typedef {"subject" | "debate" | "synthesis"} Tab */

export const panel = {
	/** @type {Tab | ""} The tab the user picked, none while it follows the debate */
	tab: "",
	// The letter of the voice picked, if any
	seat: "",
	/** @type {{ letter: string } | null} The voice being changed, or a new one with an empty letter */
	editing: null,
	// Whether the user words the question and the facts again
	amending: false,
	/** @type {{ table: string, at: number, decided: string[], word: string }} What the user decides, kept until it is sent */
	draft: { table: "", at: 0, decided: [], word: "" },
	// What it last showed, which it draws again only once it changed
	drawn: "",
};

/** The page draws again, as a press here changed what it shows */
let redraw = () => {};
/** @param {() => void} draw */
export function onPanelChange(draw) {
	redraw = draw;
}

/** @param {string} className @param {(Node | string)[]} children */
function block(className, ...children) {
	const made = element("div", className);
	made.append(...children);
	return made;
}

/** What an act at the table answers shows under the panel
 * @param {import("./model.js").Asked} asked
 */
export async function told(asked) {
	const refused = await act(asked);
	$("table-told").textContent = refused;
	return !refused;
}

/** The tab a table opens on: what the user has to read or decide now
 * @param {Table} table
 * @param {string} stage
 * @returns {Tab}
 */
export function shownTab(table, stage) {
	if (panel.tab) return panel.tab;
	if (stage === "proposed") return "subject";
	return stage === "concluded" && table.conclusion ? "synthesis" : "debate";
}

/** @param {Table} table @param {string} stage */
export function drawPanel(table, stage) {
	const tab = shownTab(table, stage);
	for (const each of $("table-tabs").querySelectorAll("button")) each.setAttribute("aria-pressed", String(!panel.seat && each.dataset.tab === tab));
	const seat = panel.seat ? seated(table).find((each) => each.letter === panel.seat) : null;
	// The form being filled in stays as it is, whatever the table does meanwhile
	const signature = panel.editing || panel.amending
		? `form ${table.id} ${panel.editing?.letter ?? "subject"}`
		: JSON.stringify([table, stage, tab, panel.seat, view.asking, seat && state.busy.has(seat.conversation)]);
	if (signature === panel.drawn) return;
	const moved = JSON.parse(panel.drawn.startsWith("[") ? panel.drawn : "[]");
	panel.drawn = signature;

	const body = $("table-body");
	const { scrollTop } = body;
	if (panel.editing) body.replaceChildren(voiceForm(panel.editing.letter ? seatOf(table, panel.editing.letter) : null, closeForm));
	else if (panel.amending) body.replaceChildren(subjectForm(table));
	else if (seat) body.replaceChildren(...drawSeat(table, seat));
	else body.replaceChildren(...{ subject: drawSubject, debate: drawDebate, synthesis: drawSynthesis }[tab](table, stage));
	// The same page of the panel, read again, stays where the user reads
	body.scrollTop = moved[0]?.id === table.id && moved[2] === tab && moved[3] === panel.seat ? scrollTop : 0;
}

export function closeForm() {
	panel.editing = null;
	panel.amending = false;
	redraw();
}

/** @param {string} letter */
function edit(letter) {
	panel.editing = { letter };
	redraw();
}

/** @param {Seat} seat */
async function remove(seat) {
	if (!await confirmAction(t("tableRemoveConfirm", seat.name))) return;
	if (await told({ kind: "remove", seat: seat.letter })) panel.seat = "";
	redraw();
}

/** @param {string} letter */
function letterMark(letter) {
	const mark = element("span", "table-letter", letter);
	tint(mark, hueOf(letter));
	return mark;
}

/** @param {Table} table @param {string} stage */
function drawSubject(table, stage) {
	const proposed = stage === "proposed";
	const voices = seated(table).map((seat) => {
		const card = element("article", "table-voice");
		const head = element("button", "table-voice-head");
		head.type = "button";
		head.append(letterMark(seat.letter), element("strong", "", seat.name), element("span", "", `${modelName(seat.model, table)}, ${t(EFFORTS[seat.effort]).toLowerCase()}`));
		head.onclick = () => pick(seat.letter);
		card.append(head, element("p", "", seat.knows), block("table-defends", element("span", "", t("tableDefends")), ` ${seat.defends}`));
		if (proposed) card.append(block("table-buttons", button(t("tableChange"), () => edit(seat.letter)), button(t("tableRemove"), () => remove(seat))));
		return card;
	});
	const made = [section(t("tableQuestion"), rich(element("div", "table-text"), table.question))];
	if (proposed) made.push(element("p", "live-note", t("tableProposedNote")));
	made.push(section(t("tableVoices"), ...voices, button(t("tableAdd"), () => edit(""), "live-action table-add")));
	made.push(section(t("tableFacts"), rich(element("div", "table-text"), table.facts)));
	if (table.new_facts) made.push(section(t("tableNewFacts"), rich(element("div", "table-text"), table.new_facts)));
	if (proposed) made.push(button(t("tableAmend"), () => {
		panel.amending = true;
		redraw();
	}));
	return made;
}

/** @param {Table} table */
function subjectForm(table) {
	const form = element("form", "table-voice-form");
	const question = element("textarea");
	const facts = element("textarea");
	question.required = true;
	question.rows = 5;
	facts.rows = 12;
	question.value = table.question;
	facts.value = table.facts;
	const save = element("button", "new", t("tableSave"));
	save.type = "submit";
	form.append(field(t("tableQuestion"), question), field(t("tableFacts"), facts), block("table-buttons", button(t("cancel"), closeForm), save));
	form.onsubmit = async (event) => {
		event.preventDefault();
		if (await told({ kind: "amend", question: question.value, facts: facts.value })) closeForm();
	};
	return form;
}

/** @param {string} letter */
export function pick(letter) {
	panel.seat = panel.seat === letter ? "" : letter;
	panel.editing = null;
	redraw();
}

/** Shows a point where all are, unfolded and under the eye
 * @param {string} id
 */
export function showPoint(id) {
	Object.assign(panel, { tab: "debate", seat: "", editing: null, amending: false });
	unfolded.set(`${view.table.id} ${id}`, true);
	panel.drawn = "";
	redraw();
	const card = $("table-body").querySelector(`[data-point="${id}"]`);
	card?.scrollIntoView({ block: "start" });
	card?.classList.add("match");
}

/** What a voice says of a point or a remark
 * @param {Seat} seat
 * @param {Protocol.RoundTables.Answer} answer
 * @param {string} [about] What it answers, where the answer is not under it
 */
function answerRow(seat, answer, about = "") {
	const row = element("div", "table-answer");
	row.dataset.verdict = answer.verdict;
	const head = element("div", "table-answer-head");
	head.append(letterMark(seat.letter), element("strong", "", t(`tableVerdict_${answer.verdict}`)), element("span", "", about || seat.name));
	row.append(head, rich(element("div", "table-text"), answer.text));
	return row;
}

/**
 * @param {Table} table
 * @param {Protocol.RoundTables.Point} point
 */
function pointCard(table, point) {
	const card = element("details", "table-point");
	const key = `${table.id} ${point.id}`;
	card.open = unfolded.get(key) ?? false;
	card.ontoggle = () => unfolded.set(key, card.open);
	card.dataset.point = point.id;
	card.dataset.fate = point.fate || "";
	const answers = answersTo(table, point.id);
	const head = element("summary");
	const counts = element("span", "table-counts");
	for (const verdict of ["objects", "completes", "concedes"]) {
		const count = answers.filter(({ answer }) => answer.verdict === verdict).length;
		if (!count) continue;
		const mark = element("span", "", String(count));
		mark.dataset.verdict = verdict;
		mark.title = t(`tableCount_${verdict}`, count);
		counts.append(mark);
	}
	const id = element("span", "table-id", point.id);
	tint(id, hueOf(point.id[0]));
	head.append(id, element("span", "table-title", point.title), counts);
	card.append(head, rich(element("div", "table-text"), point.text));
	if (point.fate) {
		const fate = block("table-fate", element("strong", "", t(`tableFate_${point.fate}`)));
		if (point.revised) fate.append(rich(element("div", "table-text"), point.revised));
		card.append(fate);
	}
	card.append(...answers.map(({ seat, answer }) => answerRow(seat, answer)));
	return card;
}

/** @param {Table} table @param {string} stage */
function drawDebate(table, stage) {
	const made = [];
	if (stage === "proposed") return [element("p", "live-note", t("tableNotYet"))];
	for (const remark of table.remarks || []) {
		const card = element("div", "table-remark");
		card.append(
			element("strong", "", remark.to ? t("tableTells", t("tableYou"), seatOf(table, remark.to)?.name || remark.to) : t("tableSpeaks", t("tableYou"))),
			element("p", "", remark.text), ...answersTo(table, remark.id).map(({ seat, answer }) => answerRow(seat, answer)),
		);
		made.push(card);
	}
	for (const seat of seated(table)) {
		const head = element("button", "table-voice-head");
		head.type = "button";
		head.append(letterMark(seat.letter), element("strong", "", seat.name), element("span", "", stateOf(table, seat)));
		head.onclick = () => pick(seat.letter);
		made.push(block("table-group", head, ...(seat.points || []).map((point) => pointCard(table, point))));
	}
	return made;
}

/** @param {Table} table @param {Seat} seat */
function stateOf(table, seat) {
	const { status } = doingOf(table, seat);
	if (status === "writing") return t(seat.running === 1 ? "tableWritesFirst" : "tableWritesSecond");
	return status ? t({ asking: "tableAsks", failed: "tableFailed", done: "tableWrote" }[status]) : "";
}

/** @param {Table} table @param {Seat} seat */
function drawSeat(table, seat) {
	const head = element("header", "table-seat-head");
	const titles = element("div");
	titles.append(element("h2", "", seat.name), element("p", "live-panel-sub", [modelName(seat.model, table), t(EFFORTS[seat.effort]).toLowerCase(), stateOf(table, seat)].filter(Boolean).join(", ")));
	const all = button(t("tableAll"), () => pick(seat.letter));
	head.append(letterMark(seat.letter), titles, all);
	const made = [head];
	if (view.asking.includes(seat.letter)) made.push(block("live-ask", element("strong", "", t("tableAsks")), button(t("liveAnswer"), () => open(seat.conversation), "new")));
	if (seat.failed) made.push(block("table-failed", element("strong", "", t("tableFailed")), element("p", "", hubText(seat.failed))));
	made.push(section(t("tableKnows"), element("p", "", seat.knows)), section(t("tableDefends"), element("p", "", seat.defends)));
	if (seat.priorities?.length) {
		const list = element("ol", "table-priorities");
		list.append(...seat.priorities.map((each) => element("li", "", each)));
		made.push(section(t("tablePriorities"), list));
	}
	if (seat.points?.length) made.push(section(t("tablePoints"), ...seat.points.map((point) => pointCard(table, point))));
	if (seat.answers?.length) {
		made.push(section(t("tableAnswers"), ...seat.answers.map((answer) => {
			const about = pointOf(table, answer.to)?.point.title || table.remarks?.find((each) => each.id === answer.to)?.text || "";
			return answerRow(seat, answer, `${answer.to}. ${about}`);
		})));
	}
	const actions = [button(t("tableChange"), () => edit(seat.letter))];
	if (table.round && !table.stopped) actions.push(button(t("tableRelaunch"), () => told({ kind: "relaunch", seat: seat.letter })));
	if (seat.conversation) actions.push(button(t("liveOpen"), () => open(seat.conversation)));
	actions.push(button(t("tableRemove"), () => remove(seat)));
	made.push(block("table-buttons", ...actions));
	return made;
}

/** @param {Table} table */
function drawSynthesis(table) {
	const { conclusion } = table;
	if (!conclusion) return [element("p", "live-note", t("tableNoSynthesis"))];
	const { draft } = panel;
	if (draft.table !== table.id || draft.at !== conclusion.at) {
		panel.draft = { table: table.id, at: conclusion.at, decided: conclusion.disagreements.map((each) => each.decided || ""), word: conclusion.word || "" };
	}
	const agreed = element("ul", "table-agreed");
	agreed.append(...conclusion.agreed.map((each) => {
		const line = element("li");
		return rich(line, each);
	}));
	const made = [section(t("tableRecommends"), rich(element("div", "table-text"), conclusion.recommendation))];

	const form = element("form", "table-decisions");
	conclusion.disagreements.forEach((each, index) => form.append(decision(table, each, index)));
	const word = element("textarea");
	word.rows = 2;
	word.placeholder = t("tableWord");
	word.ariaLabel = t("tableWord");
	word.value = panel.draft.word;
	word.oninput = () => { panel.draft.word = word.value; };
	const settled = conclusion.disagreements.some((each) => each.decided) || Boolean(conclusion.word);
	const send = element("button", "new", t(settled ? "tableDecideAgain" : "tableDecide"));
	send.type = "submit";
	form.append(word, send);
	form.onsubmit = async (event) => {
		event.preventDefault();
		if (await told({ kind: "decide", decided: panel.draft.decided, word: panel.draft.word })) $("table-told").textContent = t("tableDecided");
	};
	made.push(section(t(conclusion.disagreements.length ? "tableDisagreements" : "tableYourWord"), form));
	if (conclusion.agreed.length) made.push(section(t("tableAgreed"), agreed));
	made.push(element("p", "live-note", t("tableConcludedAt", when(conclusion.at))));
	return made;
}

/** A disagreement the user settles: one of its positions, their own words, or the recommendation as it stands
 * @param {Table} table
 * @param {Protocol.RoundTables.Disagreement} each
 * @param {number} index
 */
function decision(table, each, index) {
	const { decided } = panel.draft;
	const box = element("fieldset", "table-decision");
	box.append(element("legend", "", each.question));
	const own = element("input");
	const claims = each.positions.map((position) => position.claim);
	const option = (/** @type {string} */ value, /** @type {string} */ label, /** @type {string[]} */ voices = []) => {
		const row = element("label", "table-option");
		const radio = element("input");
		radio.type = "radio";
		radio.name = `decision-${index}`;
		radio.checked = decided[index] === value;
		radio.onchange = () => {
			decided[index] = value;
			own.value = "";
		};
		const names = element("span", "table-holders");
		names.append(...voices.filter((letter) => seatOf(table, letter)).map((letter) => {
			const mark = letterMark(letter);
			mark.title = seatOf(table, letter).name;
			return mark;
		}));
		row.append(radio, element("span", "", label), names);
		box.append(row);
	};
	for (const position of each.positions) option(position.claim, position.claim, position.voices);
	option("", t("tableFollow"));
	own.placeholder = own.ariaLabel = t("tableOwn");
	own.value = decided[index] && !claims.includes(decided[index]) ? decided[index] : "";
	own.oninput = () => {
		decided[index] = own.value.trim();
		for (const radio of box.querySelectorAll("input")) if (radio.type === "radio") radio.checked = false;
	};
	box.append(own);
	return box;
}
