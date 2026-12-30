// @ts-check

import { state } from "../state.js";
import { $, element } from "../dom.js";
import { moment, t } from "../i18n.js";
import { api, reason } from "../hub.js";
import { showPage } from "../conversations.js";
import { ask, confirmAction } from "../dialog.js";
import { nameTab } from "../address.js";
import { BIN, action } from "../maps/list.js";
import { closeSound, drawMeeting, factsOf, onPc, told, view, wireMeeting } from "./meeting.js";
import { record, recorded, recording } from "./recorder.js";

// The meetings page: the list of them with what starts one, or one of them.
// The list is asked of the hub as the page is shown, then the hub tells each change

/** @type {Protocol.ToClient.MeetingEntry[]} */
let listed = [];
let listKnown = false;
let listLost = false;
let reading = false;
let error = "";

export function wireMeetings() {
	view.changed = draw;
	wireMeeting();
	$("open-meetings").onclick = () => showMeetings();
	$("close-meetings").onclick = () => (state.meeting ? showMeetings() : showPage("", "leave"));
	$("meeting-here").onclick = here;
	$("meeting-pc").onclick = () => told(() => onPc(!onPcNow()));
	$("meeting-rename").onclick = rename;
	$("meeting-delete").onclick = () => remove(view.meeting);
	document.addEventListener("visibilitychange", () => { if (!document.hidden && state.page === "meetings") read(); });
	mark();
}

/**
 * Shows the page on a meeting, or on the list without one
 * @param {string} [id]
 */
export function showMeetings(id = "") {
	if (state.meeting !== id) {
		Object.assign(view, { meeting: null, soundUntil: 0, tab: "" });
		error = "";
		closeSound("");
	}
	state.meeting = id;
	showPage("meetings");
	draw();
	refresh();
}

/** What the page shows is asked again, as when the hub greets it after a time apart */
export function refresh() {
	if (state.page !== "meetings") return;
	list();
	read();
}

/** @param {Omit<Protocol.ToClient.MeetingChanged, "kind">} changed */
export function onMeeting({ meeting, entry }) {
	listed = listed.filter(({ id }) => id !== meeting);
	if (entry) listed = [...listed, entry].sort((a, b) => b.started - a.started);
	if (state.page !== "meetings") return;
	if (!entry && state.meeting === meeting) showMeetings();
	else if (state.meeting === meeting) read();
	draw();
}

async function list() {
	try {
		listed = await (await api("/api/meetings")).json();
		listKnown = true;
		// Why a recording was refused stays there
		if (listLost) $("meetings-refused").textContent = "";
		listLost = false;
	} catch (failure) {
		listLost = true;
		$("meetings-refused").textContent = reason(failure);
	}
	draw();
}

// Reads the meeting shown when the hub has a later one, only the lines the page lacks while they only add up
async function read() {
	const id = state.meeting;
	if (!id || reading || document.hidden) return;
	reading = true;
	const { meeting } = view;
	const known = meeting?.stage === "recording" ? meeting.lines : [];
	try {
		/** @type {{ meeting: import("./meeting.js").Meeting, sound_until: number }} */
		const shown = await (await api(`/api/meetings/${id}?after=${known.length}`)).json();
		if (state.meeting === id) {
			const more = shown.meeting.stage === "recording";
			// Its voices were told apart since: every line changed
			if (known.length && !more) view.meeting = null;
			else {
				shown.meeting.lines = [...known, ...shown.meeting.lines];
				Object.assign(view, { meeting: shown.meeting, soundUntil: shown.sound_until });
				error = "";
			}
		}
	} catch (failure) {
		if (state.meeting === id) error = failure.status === 404 ? t("meetingLost") : reason(failure);
	}
	reading = false;
	const latest = listed.find((entry) => entry.id === state.meeting);
	if (!error && (view.meeting?.id !== state.meeting || (latest && latest.revision > view.meeting.revision))) await read();
	draw();
}

const onPcNow = () => listed.some(({ source, stage }) => source === "pc" && stage === "recording");

/** Records a meeting with this device, or shows the one it records */
async function here() {
	if (recording()) return showMeetings(recorded());
	/** @type {HTMLButtonElement} */
	const start = $("meeting-here");
	start.disabled = true;
	await told(async () => {
		await record();
		if (state.page === "meetings") showMeetings(recorded());
	});
	start.disabled = false;
}

async function rename() {
	const { id, title } = view.meeting;
	const name = await ask(t("meetingRenamePrompt"), title);
	if (name !== null) await told(async () => void await api(`/api/meetings/${id}`, { method: "PATCH", body: JSON.stringify({ title: name }) }));
}

/** @param {{ id: string, title: string, started: number }} meeting */
async function remove(meeting) {
	if (!await confirmAction(t("meetingDeleteConfirm", titleOf(meeting)), "meetingDelete")) return;
	await told(async () => void await api(`/api/meetings/${meeting.id}`, { method: "DELETE" }));
}

/** @param {{ title: string, started: number }} meeting */
const titleOf = ({ title, started }) => title || t("meetingUntitled", moment(started));

/** The buttons that open the page tell that this device records, whatever page is shown */
function mark() {
	const here = Boolean(recording());
	for (const each of [$("open-meetings"), $("views").querySelector('[data-view="meetings"]'), $("menu")]) each.classList.toggle("recording", here);
}

export function draw() {
	mark();
	if (state.page !== "meetings") return;
	const { meeting } = view;
	const entry = listed.find(({ id }) => id === state.meeting);
	$("meetings-list").hidden = Boolean(state.meeting);
	$("meeting-area").hidden = !meeting;
	$("meeting-lost").hidden = !error || Boolean(meeting);
	$("meeting-lost").textContent = error;
	const named = meeting || entry;
	$("meetings-title").textContent = state.meeting ? (named ? titleOf(named) : "") : t("meetings");
	$("meeting-rename").hidden = !meeting;
	$("meeting-delete").hidden = meeting?.stage !== "done";
	nameTab();
	if (meeting) drawMeeting();
	if (!state.meeting) drawList();
}

function drawList() {
	const pc = state.runners.includes("pc");
	$("meeting-here").lastElementChild.textContent = t(recording() ? "meetingShowRecorded" : "meetingRecordHere");
	/** @type {HTMLButtonElement} */
	const onPcButton = $("meeting-pc");
	onPcButton.disabled = !pc;
	onPcButton.textContent = t(onPcNow() ? "meetingStopPc" : "meetingRecordPc");
	onPcButton.title = pc ? "" : t("meetingPcOff");
	$("meetings-none").hidden = !listKnown || listed.length > 0;
	$("meetings-cards").replaceChildren(...listed.map(cardOf));
}

/** @param {Protocol.ToClient.MeetingEntry} entry */
function cardOf(entry) {
	const card = element("div", "table-card");
	const opening = element("button", "table-open");
	opening.type = "button";
	const stage = element("span", "table-stage meeting-stage", entry.stage === "done" ? "" : t(`meetingStage_${entry.stage}`));
	stage.dataset.stage = entry.stage;
	opening.append(element("strong", "", titleOf(entry)), stage, element("span", "table-names", factsOf(entry).join(", ")));
	opening.onclick = () => showMeetings(entry.id);
	card.append(opening);
	if (entry.stage === "done") card.append(action(t("meetingDelete"), BIN, () => remove(entry)));
	return card;
}
