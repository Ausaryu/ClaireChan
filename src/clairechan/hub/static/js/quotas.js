// @ts-check

import { state } from "./state.js";
import { element } from "./dom.js";
import { dayName, hour, t } from "./i18n.js";
import { accountLabel, windowName } from "./usage.js";

// What is left of all the accounts together, and when each window resets, from what each account last told of its limits

const WINDOWS = ["five_hour", "seven_day"];

// A Max plan holds as many times a Pro one as its name says, so that it counts for as much in the whole
export const weight = (/** @type {string | undefined} */ plan) => Number(/(\d+)\s*x/i.exec(plan || "")?.[1] || 1);

/** @typedef {{ name: string, plan?: string, used: Record<string, number>, resets?: Record<string, number> }} Entry */
/** @returns {Entry[]} */
const entries = () => Object.values(state.limits).filter((entry) => entry.name && entry.used);

// The share left of a window over accounts, by the weight of their plans. A week used up leaves nothing of the 5 hours
/** @param {Entry[]} accounts @param {string} window */
export function left(accounts, window) {
	const known = accounts.filter((entry) => entry.used[window] !== undefined);
	const all = known.reduce((sum, entry) => sum + weight(entry.plan), 0);
	const free = known.reduce((sum, entry) => {
		const used = Math.max(entry.used[window], (entry.used.seven_day ?? 0) >= 1 ? 1 : 0);
		return sum + weight(entry.plan) * Math.max(0, 1 - used);
	}, 0);
	return all ? free / all : null;
}

export function quotaCards() {
	const accounts = entries();
	if (!accounts.length) return [];
	const names = accounts.map((entry) => entry.name);
	const labels = Object.fromEntries(accounts.map((entry) => [entry.name, entry.plan || ""]));
	const codex = (/** @type {Entry} */ entry) => Object.hasOwn(state.accounts.models || {}, entry.name);

	const total = card(t("roomLeft"));
	for (const [engine, held] of [["Claude", accounts.filter((entry) => !codex(entry))], ["ChatGPT", accounts.filter(codex)]]) {
		for (const window of WINDOWS) {
			const share = left(/** @type {Entry[]} */ (held), window);
			if (share === null) continue;
			const percent = `${Math.round(share * 100)} %`;
			const row = element("div", "figure");
			row.append(element("span", "", `${engine} \u00b7 ${windowName(window)}`), element("strong", "", percent));
			const track = element("div", "track");
			const fill = element("div", share <= 0.1 ? "fill high" : "fill");
			fill.style.width = percent.replace(" ", "");
			track.append(fill);
			total.append(row, track);
		}
	}
	total.append(element("p", "card-note", t("roomLeftNote", accounts.length)));

	const resets = accounts.flatMap((entry) => Object.entries(entry.resets || {}).map(([window, at]) => ({ entry, window, at })))
		.filter(({ at }) => at * 1000 > Date.now()).sort((a, b) => a.at - b.at);
	const calendar = card(t("resetCalendar"));
	let day = "";
	for (const { entry, window, at } of resets) {
		if (dayName(at) !== day) calendar.append(element("div", "reset-day", day = dayName(at)));
		const row = element("div", "figure");
		const freed = Math.round((entry.used[window] ?? 0) * 100);
		row.append(
			element("span", "", `${accountLabel(entry.name, names, labels) || entry.name} \u00b7 ${windowName(window)}`),
			element("strong", "", t("resetAt", hour(at), freed)),
		);
		calendar.append(row);
	}
	if (!resets.length) calendar.append(element("p", "card-note", t("noResets")));
	return [total, calendar];
}

function card(heading) {
	const section = element("section", "card quota-card");
	section.append(element("h3", "", heading));
	return section;
}

// Drawn again as an account tells its limits, while the page shows them
export function renderQuotas() {
	const shown = [...document.querySelectorAll("#consumption-body .quota-card")];
	const cards = shown.length ? quotaCards() : [];
	if (cards.length) shown[0].before(...cards);
	if (cards.length) for (const old of shown) old.remove();
}
