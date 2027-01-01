// @ts-check

import { $, element } from "../dom.js";
import { t } from "../i18n.js";
import { api, reason } from "../hub.js";
import { drawFace, watchFaces } from "./faces.js";
import { drawName } from "./people.js";

// Who can read the conversation on the screen, on its right, as the PC works it out when asked

/** @typedef {{ id: string, name: string, bot: boolean, status: string }} Member */
/** @typedef {{ kind: "role" | "online" | "offline" | "members", name: string, count: number, members: Member[] }} Group */

const TITLES = { online: "discordOnline", offline: "discordAway", members: "discordMembers" };
const STATUSES = { online: "discordOnline", idle: "discordIdle", dnd: "discordBusy" };
/** The conversation whose members are asked for or shown */
let room = "";
let asks = 0;

/**
 * @param {string} wanted
 * @param {boolean} again whether to ask the PC even for the conversation already shown
 */
export async function showMembers(wanted, again) {
	if (wanted === room && !again) return;
	const panel = $("discord-members");
	if (wanted !== room) panel.replaceChildren();
	room = wanted;
	if (!wanted) return;
	const asked = ++asks;
	try {
		/** @type {{ groups: Group[] }} */
		const { groups } = await (await api(`/api/discord/members?room=${wanted}`)).json();
		if (asked !== asks) return;
		const place = panel.scrollTop;
		panel.replaceChildren(...groups.flatMap(drawGroup));
		panel.scrollTop = place;
		watchFaces(panel);
	} catch (failure) {
		if (asked === asks) panel.replaceChildren(element("p", "live-note", reason(failure)));
	}
}

/** @param {Group} group */
function drawGroup({ kind, name, count, members }) {
	const list = element("ul");
	list.append(...members.map(drawMember));
	const nodes = [element("h2", "", `${kind === "role" ? name : t(TITLES[kind])} (${count})`), list];
	if (count > members.length) nodes.push(element("p", "live-note", t("discordUnnamed", count - members.length)));
	return nodes;
}

/** @param {Member} member */
function drawMember({ id, name, bot, status }) {
	const row = element("li");
	const dot = element("span", "discord-status");
	dot.dataset.status = status;
	dot.setAttribute("role", "img");
	dot.setAttribute("aria-label", t(STATUSES[status] || "discordAway"));
	dot.title = dot.getAttribute("aria-label");
	const face = drawFace(id, name);
	const person = drawName({ id, name, bot }, face, "discord-name");
	row.append(face, ...(status ? [dot] : []), person);
	if (bot) row.append(element("span", "discord-bot", t("discordBot")));
	return row;
}
