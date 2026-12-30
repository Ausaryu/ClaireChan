// @ts-check

import { state } from "./state.js";
import { $, element } from "./dom.js";
import { LOCALE, t } from "./i18n.js";
import { api, reason } from "./hub.js";
import { machineName } from "./machines.js";
import { quotaCards } from "./quotas.js";
import { compact, duration } from "./usage.js";
import { open, showPage } from "./conversations.js";

// The consumption page, from what is left to what was used, then to its detail. Its two menus choose the days and the machine

const dollars = new Intl.NumberFormat(LOCALE, { style: "currency", currency: "USD", maximumFractionDigits: 2 });
const read = (row) => row.input + row.cache_read + row.cache_write;
const cached = (row) => `${Math.round((100 * row.cache_read) / Math.max(1, read(row)))} %`;

let asked = 0;

export async function showConsumption() {
	showPage("consumption");
	const days = /** @type {HTMLSelectElement} */ ($("usage-span")).value;
	const machine = /** @type {HTMLSelectElement} */ ($("usage-machine")).value;
	const request = ++asked;
	try {
		const data = await (await api(`/api/usage?days=${days}&machine=${encodeURIComponent(machine)}`)).json();
		// Another choice was made since
		if (request !== asked) return;
		renderMachines(data.machines || [], machine);
		renderConsumption(data, machine);
	} catch (error) {
		if (request === asked) $("consumption-body").replaceChildren(element("div", "alert", t("usageFailed", reason(error))));
	}
}

// The machines that used something over these days, with the one picked even when it did not
function renderMachines(machines, picked) {
	const names = [...new Set([...machines, picked].filter(Boolean))];
	const menu = /** @type {HTMLSelectElement} */ ($("usage-machine"));
	menu.replaceChildren(...["", ...names].map((name) => {
		const option = element("option", "", name ? machineName(name) : t("everyMachine"));
		option.value = name;
		return option;
	}));
	menu.value = picked;
	menu.hidden = names.length < 2 && !picked;
}

function renderConsumption(data, machine) {
	const parts = [
		...section(t("accountsLeft"), quotaCards()),
		...(data.tokens?.total.answers > 0 ? section(t("everySession"), tokenCards(data.tokens, data.days_shown, machine)) : []),
		...(data.total.turns > 0 ? section(t("claireSessions"), turnCards(data)) : []),
		...(data.agents.total.agents > 0 ? section(t("backgroundAgents"), agentCards(data.agents, data.days_shown)) : []),
	];
	const used = [data.tokens?.total.answers, data.total.turns, data.agents.total.agents].some((count) => count > 0);
	$("consumption-body").replaceChildren(...parts, ...(used ? [] : [element("div", "empty-note", t("noUsage"))]));
}

function section(heading, cards) {
	return cards.length ? [element("h2", "usage-heading", heading), ...cards] : [];
}

function card(heading, ...children) {
	const box = element("section", "card");
	box.append(element("h3", "", heading), ...children);
	return box;
}

function wide(box) {
	box.classList.add("wide");
	return box;
}

// The totals of a section, side by side, with a line under them
function tiles(totals, note) {
	const box = wide(element("section", "card"));
	const row = element("div", "tiles");
	row.append(...totals.map(([label, value]) => {
		const tile = element("div", "tile");
		tile.append(element("strong", "", value), element("span", "", label));
		return tile;
	}));
	box.append(row);
	if (note) box.append(element("p", "card-note", note));
	return box;
}

const dayName = (iso) => new Date(`${iso}T12:00:00`).toLocaleDateString(LOCALE, { weekday: "short", day: "numeric", month: "short" });

// A column per day of the last `span`, days without use included, the hovered one saying its tokens read
function dayChart(rows, span) {
	const used = new Map(rows.map((row) => [row.day, read(row)]));
	const noon = new Date();
	noon.setHours(12, 0, 0, 0);
	const days = Array.from({ length: span }, (_, index) => new Date(noon.getTime() - (span - 1 - index) * 86400000).toLocaleDateString("en-CA"));
	const top = Math.max(1, ...used.values());
	const columns = element("div", "day-columns");
	columns.append(...days.map((iso) => {
		const column = element("div", "day-column");
		const fill = element("div", "fill");
		fill.style.height = `${(100 * (used.get(iso) ?? 0)) / top}%`;
		column.title = `${dayName(iso)} \u00b7 ${compact.format(used.get(iso) ?? 0)}`;
		column.append(fill);
		return column;
	}));
	const axis = element("div", "day-axis");
	axis.append(element("span", "", dayName(days[0])), element("span", "", dayName(days.at(-1))));
	const peak = rows.reduce((best, row) => (read(row) > read(best) ? row : best), rows[0]);
	return [columns, axis, element("p", "card-note", t("peakDay", compact.format(read(peak)), dayName(peak.day)))];
}

// Every session, terminals included, as the transcripts of the machines tell it: Claire's own are among them
function tokenCards(tokens, span, machine) {
	const total = tokens.total;
	const heads = [t("answers"), t("tokensRead"), t("cacheShare"), t("tokensWritten")];
	const columns = (row) => [compact.format(row.answers), compact.format(read(row)), cached(row), compact.format(row.output)];
	const models = card(t("perModel"), dataTable([t("modelName"), ...heads], tokens.models.map((row) => [row.model || "?", ...columns(row)])));
	const machines = tokens.machines.map((row) => [machineName(row.runner), ...columns(row)]);
	const several = !machine && machines.length > 1;
	return [
		tiles([
			[t("answers"), compact.format(total.answers)], [t("tokensRead"), compact.format(read(total))],
			[t("readFromCache"), cached(total)], [t("tokensWritten"), compact.format(total.output)],
		], t("everySessionNote")),
		wide(card(t("byDay"), ...dayChart(tokens.days, span))),
		several ? models : wide(models),
		...(several ? [card(t("byMachine"), dataTable([t("machine"), ...heads], machines))] : []),
	];
}

function turnCards(data) {
	const total = data.total;
	const heavy = (row) => row.context > data.heavy_context;
	const conversations = data.conversations.map((row) => {
		const line = element("div", `usage-row${heavy(row) ? " heavy" : ""}`);
		const name = element("button", "usage-name", row.title || t("removedConversation"));
		name.type = "button";
		if (state.conversations.has(row.id)) name.onclick = () => open(row.id);
		else name.disabled = true;
		const context = `${t("context")} ${compact.format(row.context)}${heavy(row) ? ` \u00b7 ${t("heavy")}` : ""}`;
		const details = [
			`${row.turns} ${t("turns").toLowerCase()}`, `${compact.format(read(row))} ${t("tokensRead").toLowerCase()}`, dollars.format(row.cost), context,
		];
		line.append(name, element("span", "usage-details", details.join(" \u00b7 ")));
		return line;
	});
	const models = data.models.map((row) => [
		[row.model || "?", row.account].filter(Boolean).join(" \u00b7 "), machineName(row.runner), compact.format(read(row)), dollars.format(row.cost),
	]);
	return [
		tiles([
			[t("turns"), String(total.turns)], [t("tokensRead"), compact.format(read(total))], [t("tokensWritten"), compact.format(total.output)],
			[t("apiCost"), dollars.format(total.cost)], [t("workTime"), duration(total.duration_ms)],
		], t("apiCostNote")),
		// Told already by day with the other sessions, unless no machine told its tokens
		...(data.tokens?.total.answers > 0 ? [] : [wide(card(t("byDay"), ...dayChart(data.days, data.days_shown)))]),
		card(t("byConversation"), ...conversations, element("p", "card-note", t("heavyNote", compact.format(data.heavy_context)))),
		card(t("byModel"), dataTable([t("modelName"), t("machine"), t("tokensRead"), t("apiCost")], models)),
	];
}

// A table of numbers, its first column naming the row, which scrolls sideways where the screen is narrow
function dataTable(heads, rows) {
	const line = (tag, cells) => {
		const row = element("tr");
		row.append(...cells.map((cell) => (cell instanceof Node ? cell : element(tag, "", String(cell)))));
		return row;
	};
	const head = element("thead");
	head.append(line("th", heads));
	const body = element("tbody");
	body.append(...rows.map((cells) => line("td", cells)));
	const grid = element("table", "data-table");
	grid.append(head, body);
	const wrap = element("div", "table-wrap");
	wrap.append(grid);
	return wrap;
}

function agentCards(agents, span) {
	const total = agents.total;
	const heads = [t("agentCount"), t("turns"), t("largestContext"), t("tokensRead"), t("tokensWritten")];
	const columns = (row) => [row.agents, row.turns, compact.format(row.peak_context), compact.format(read(row)), compact.format(row.output)];
	const conversations = agents.conversations.map((row) => {
		const link = element("button", "usage-name", row.title || (row.session ? row.session.slice(0, 8) : t("earlierAgents")));
		link.type = "button";
		if (row.id && state.conversations.has(row.id)) link.onclick = () => open(row.id);
		else link.disabled = true;
		const name = element("td");
		name.append(link);
		return [name, ...columns(row)];
	});
	return [
		tiles([
			[t("agentCount"), String(total.agents)], [t("turns"), String(total.turns)], [t("largestContext"), compact.format(total.peak_context)],
			[t("tokensRead"), compact.format(read(total))], [t("readFromCache"), cached(total)], [t("tokensWritten"), compact.format(total.output)],
		]),
		wide(card(t("byDay"), ...dayChart(agents.days, span))),
		card(t("perModel"), dataTable([t("modelName"), ...heads], agents.models.map((row) => [row.model || "?", ...columns(row)]))),
		card(t("agentsByConversation"), dataTable([t("conversation"), ...heads], conversations)),
	];
}
