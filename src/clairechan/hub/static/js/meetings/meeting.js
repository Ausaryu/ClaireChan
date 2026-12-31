// @ts-check

import { state } from "../state.js";
import { $, element } from "../dom.js";
import { hubText, moment, t } from "../i18n.js";
import { api, reason } from "../hub.js";
import { ask } from "../dialog.js";
import { copyButton, rich } from "../markdown.js";
import { button } from "../live/panel.js";
import { tint } from "../live/cards.js";
import { lasting } from "../live/model.js";
import { hueOf } from "../tables/model.js";
import { finish, lasted, record, recorded, recorder, recording } from "./recorder.js";

// One meeting: how its recording goes, then its report and what was said, by voice, with the sound to hear a passage again

/** @typedef {Required<Protocol.Meetings.Meeting>} Meeting */
/** @typedef {{ at: number, who: string, text: string }} Turn What a voice said without another one in between */

// A voice that talks for long is cut in turns that each have their time, as any passage is heard from it
const TURN_S = 45;
const PERSON = /\bPersonn?e? (\d+)\b/g;

export const view = {
	/** @type {Meeting | null} */
	meeting: null,
	/** When its sound is erased, in seconds since 1970, 0 without any to hear */
	soundUntil: 0,
	tab: "",
	/** What the page does once something here changed it */
	changed: () => {},
};
/** The meeting whose sound is in the player, and the address of that sound in the page */
let playing = { meeting: "", address: "" };
/** @type {{ key: string, node: HTMLElement }[]} */
let drawn = [];
let reported = "";

export function wireMeeting() {
	recorder.changed = () => view.changed();
	recorder.level = (level) => {
		$("meeting-level").style.scale = `${level} 1`;
		$("meeting-clock").textContent = clock(lasted());
	};
	$("meeting-tabs").onclick = (event) => {
		const { tab } = /** @type {HTMLElement} */ (event.target).dataset;
		if (!tab) return;
		view.tab = tab;
		view.changed();
	};
	const player = /** @type {HTMLAudioElement} */ ($("meeting-sound"));
	player.ontimeupdate = () => {
		const at = turnsOf(view.meeting).filter((turn) => turn.at <= player.currentTime).length - 1;
		drawn.forEach(({ node }, index) => node.classList.toggle("playing", index === at && !player.paused));
	};
}

/** @param {string} id */
export function closeSound(id) {
	if (!playing.meeting || playing.meeting === id) return;
	const player = /** @type {HTMLAudioElement} */ ($("meeting-sound"));
	player.removeAttribute("src");
	player.load();
	URL.revokeObjectURL(playing.address);
	playing = { meeting: "", address: "" };
}

/** Draws the meeting of `view`, whose recording shows its end */
export function drawMeeting() {
	const { meeting } = view;
	const live = meeting.stage === "recording";
	const area = $("meeting-area");
	const atEnd = area.scrollHeight - area.scrollTop - area.clientHeight < 80;
	const tab = meeting.report && !live ? view.tab || "report" : "said";

	$("meeting-facts").textContent = factsOf(meeting).join(", ");
	drawProgress();
	$("meeting-failed").textContent = meeting.failed && whyOf(meeting.failed);
	$("meeting-tabs").hidden = !meeting.report || live;
	for (const each of $("meeting-tabs").querySelectorAll("button")) each.setAttribute("aria-pressed", String(each.dataset.tab === tab));
	$("meeting-report").hidden = tab !== "report";
	$("meeting-said").hidden = tab !== "said";
	drawReport();
	drawVoices();
	drawTurns();
	drawTools(tab);
	if (live && atEnd) area.scrollTop = area.scrollHeight;
}

/** @param {{ started: number, length: number, source: string }} meeting */
export function factsOf({ started, length, source }) {
	return [moment(started), length ? lasting(length) : "", t(source === "pc" ? "meetingByPc" : "meetingByDevice")].filter(Boolean);
}

/** What the hub says went wrong, each sentence of it worded in the page's language
 * @param {string} failed
 */
const whyOf = (failed) => failed.split(/(?<=\.) (?=The )/).map((each) => {
	const [, why] = each.match(/^The report could not be written: (.*)$/s) || [];
	return why ? t("meetingReportRefused", why) : hubText(each);
}).join(" ");

/** The recording, or what is done of it since */
function drawProgress() {
	const { id, stage, source, length } = view.meeting;
	const here = recorded() === id ? recording() : "";
	const bar = $("meeting-live");
	bar.hidden = stage === "done" && here !== "ending";
	if (bar.hidden) return;

	const step = stage === "recording" ? here || (source === "pc" ? "pc" : "elsewhere") : stage;
	bar.dataset.step = step;
	$("meeting-state").textContent = t(`meetingStep_${step}`);
	const shown = here === "on" || here === "offline" ? lasted() : length;
	$("meeting-clock").textContent = stage === "recording" && shown ? clock(shown) : "";
	const end = button(t("meetingEnd"), () => told(async () => (here ? finish() : void await api(`/api/meetings/${id}/end`, { method: "POST" }))), "new");
	const stopPc = button(t("meetingStopPc"), () => told(() => onPc(false)), "new");
	const go = button(t("meetingGoOn"), () => told(() => record(id)), "new");
	/** @type {Record<string, HTMLButtonElement[]>} */
	const actions = { on: [end], offline: [end], elsewhere: [end], cut: [go, end], pc: state.runners.includes("pc") ? [stopPc] : [] };
	$("meeting-actions").replaceChildren(...(actions[step] || []));
}

/** Has the PC transcribe a meeting, or stop
 * @param {boolean} on
 */
export async function onPc(on) {
	await api("/api/meetings", { method: "POST", body: JSON.stringify({ source: "pc", on }) });
}

/** Does something the user asked, saying why when it fails
 * @param {() => Promise<void>} act
 */
export async function told(act) {
	const says = $(state.meeting ? "meeting-told" : "meetings-refused");
	says.textContent = "";
	try {
		await act();
	} catch (error) {
		says.textContent = error instanceof DOMException ? t("micRefused") : reason(error);
	}
}

function drawReport() {
	const report = reportOf(view.meeting);
	if (report === reported) return;
	reported = report;
	$("meeting-report").className = "msg";
	$("meeting-report").replaceChildren();
	rich($("meeting-report"), report);
}

/** The report, with the names the user gave
 * @param {Meeting} meeting
 */
function reportOf(meeting) {
	const known = new Map(voicesOf(meeting).map((who) => [who.match(/\d+$/)?.[0], who]));
	return meeting.report.replace(PERSON, (person, number) => nameOf(meeting, known.get(number) || person));
}

/** @param {Meeting} meeting @returns {string[]} The voices of a meeting, the first to speak first */
const voicesOf = (meeting) => [...new Set(meeting.lines.map(({ who }) => who))].filter(Boolean);

/** @param {Meeting} meeting @param {string} who */
const nameOf = (meeting, who) => meeting.names[who] || who.replace(PERSON, (_, number) => t("meetingPerson", number));

/** @param {HTMLElement} node @param {string} who */
function paint(node, who) {
	const at = voicesOf(view.meeting).indexOf(who);
	if (at >= 0) tint(node, hueOf(String.fromCharCode(65 + at)));
	return node;
}

function drawVoices() {
	const { meeting } = view;
	const voices = voicesOf(meeting);
	$("meeting-voices").hidden = !voices.length;
	$("meeting-to-name").hidden = !voices.some((who) => nameOf(meeting, who).search(PERSON) >= 0);
	$("meeting-voices").replaceChildren(...voices.map((who) => {
		const chip = button(nameOf(meeting, who), () => nameVoice(who), "meeting-voice");
		chip.title = t("meetingNameVoice", nameOf(meeting, who));
		return paint(chip, who);
	}));
}

/** @param {string} who */
async function nameVoice(who) {
	const { id, names } = view.meeting;
	const name = await ask(t("meetingNameVoice", nameOf(view.meeting, who)), names[who] || "");
	if (name === null) return;
	const body = JSON.stringify({ names: { ...names, [who]: name } });
	await told(async () => void await api(`/api/meetings/${id}`, { method: "PATCH", body }));
}

/** @param {Meeting | null} meeting */
function turnsOf(meeting) {
	/** @type {Turn[]} */
	const turns = [];
	for (const { at, who, text } of meeting?.lines || []) {
		const last = turns.at(-1);
		if (last && last.who === who && at - last.at < TURN_S) last.text += ` ${text}`;
		else turns.push({ at, who, text });
	}
	return turns;
}

// Only what changed is drawn again, so that what the user selects stays selected as the meeting goes on
function drawTurns() {
	const { meeting, soundUntil } = view;
	const holder = $("meeting-turns");
	const turns = turnsOf(meeting);
	turns.forEach((turn, index) => {
		const name = turn.who && nameOf(meeting, turn.who);
		const key = JSON.stringify([turn, name, Boolean(soundUntil)]);
		if (drawn[index]?.key === key) return;
		const node = paint(element("article", "meeting-turn"), turn.who);
		const head = element("header");
		const from = button(clock(turn.at), () => told(() => play(turn.at)), "meeting-at");
		from.disabled = !soundUntil;
		from.title = soundUntil ? t("meetingHear") : "";
		if (name) {
			const who = button(name, () => nameVoice(turn.who), "meeting-who");
			who.title = t("meetingNameVoice", name);
			head.append(who);
		}
		head.append(from);
		node.append(head, element("p", "", turn.text));
		if (drawn[index]) drawn[index].node.replaceWith(node);
		else holder.append(node);
		drawn[index] = { key, node };
	});
	for (const { node } of drawn.splice(turns.length)) node.remove();
	$("meeting-nothing").hidden = turns.length > 0;
	$("meeting-nothing").textContent = t(meeting.stage === "recording" ? "meetingListening" : "meetingNothing");
}

/** @param {number} at In seconds from the start of the meeting */
async function play(at) {
	const { id } = view.meeting;
	const player = /** @type {HTMLAudioElement} */ ($("meeting-sound"));
	if (playing.meeting !== id) {
		$("meeting-told").textContent = t("meetingLoadsSound");
		const sound = await (await api(`/api/meetings/${id}/sound`)).blob();
		$("meeting-told").textContent = "";
		// Another meeting may be shown by now
		if (view.meeting?.id !== id) return;
		playing = { meeting: id, address: URL.createObjectURL(sound) };
		player.src = playing.address;
		player.hidden = false;
	}
	player.currentTime = at;
	await player.play();
	view.changed();
}

/** What is done of the text shown
 * @param {string} tab
 */
function drawTools(tab) {
	const { meeting, soundUntil } = view;
	const { id, stage, report, lines } = meeting;
	const said = () => lines.map(({ at, who, text }) => `[${clock(at)}] ${who ? `${nameOf(meeting, who)}: ` : ""}${text}`).join("\n");
	const tools = lines.length ? [copyButton(tab === "report" ? () => reportOf(meeting) : said)] : [];
	if (tab === "said" && soundUntil && playing.meeting !== id) tools.push(button(t("meetingHearAll"), () => told(() => play(0))));
	if (stage === "done" && lines.length) {
		tools.push(button(t(report ? "meetingReportAgain" : "meetingReport"), () => told(async () => void await api(`/api/meetings/${id}/report`, { method: "POST" }))));
	}
	$("meeting-tools").replaceChildren(...tools);
	$("meeting-sound").hidden = playing.meeting !== id;
	$("meeting-kept").textContent = soundUntil ? t("meetingSoundUntil", moment(soundUntil)) : "";
}

/** @param {number} seconds */
function clock(seconds) {
	const parts = [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, Math.floor(seconds) % 60];
	return parts.slice(parts[0] ? 0 : 1).map((part) => String(part).padStart(2, "0")).join(":");
}
