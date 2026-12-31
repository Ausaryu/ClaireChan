// @ts-check

import { state } from "../state.js";
import { $, element } from "../dom.js";
import { t } from "../i18n.js";

// What the user's bot does now, as the PC tells it: a dot on the Discord buttons and beside each conversation it works in,
// and a line under the one being read

const LINES = {
	writes: "discordWrites", waits: "discordWaits", transcribes: "discordTranscribes",
};

/** @type {Protocol.ToClient.BotActs["rooms"]} by the id of the conversation */
let acts = {};

/** @param {typeof acts} rooms */
export function setActs(rooms) {
	acts = rooms;
	showActs();
}

/** Marks what is on the page, whose rows are not drawn again so that the dots already there go on beating */
export function showActs() {
	const works = Object.keys(acts).length > 0;
	const buttons = document.querySelectorAll('#open-discord, #views [data-view="discord"]');
	for (const button of /** @type {NodeListOf<HTMLElement>} */ (buttons)) {
		button.classList.toggle("bot-works", works);
		button.title = t(works ? "discordWorks" : "discord");
		button.setAttribute("aria-label", button.title);
	}
	for (const row of /** @type {NodeListOf<HTMLElement>} */ (document.querySelectorAll("#discord .discord-room"))) {
		const act = acts[row.dataset.room];
		const dot = row.querySelector(".discord-act");
		if (!act) dot?.remove();
		else if (!dot) row.firstElementChild.after(element("i", "discord-act"));
		row.title = [row.firstElementChild.textContent, act && t(LINES[act])].filter(Boolean).join("\n");
	}
	const act = acts[state.discord];
	const body = $("discord-body");
	const ended = body.scrollHeight - body.scrollTop - body.clientHeight < 2;
	$("discord-doing").textContent = act ? t(LINES[act]) : "";
	// The line takes its room from the messages, whose last one stays in sight
	if (ended) body.scrollTop = body.scrollHeight;
}
