// @ts-check

import { LIMITS_KEY, save, state } from "./state.js";
import { $, element } from "./dom.js";
import { LOCALE, t } from "./i18n.js";
import { send } from "./hub.js";
import { notice } from "./thread.js";
import { renderQuotas } from "./quotas.js";
import { inUse } from "./rotation.js";

export const compact = new Intl.NumberFormat(LOCALE, { notation: "compact", maximumFractionDigits: 1 });

export function duration(ms) {
	const minutes = Math.round(ms / 60000);
	if (minutes < 60) return `${minutes} min`;
	const hours = Math.floor(minutes / 60);
	const days = hours >= 24 ? t("shortDays", Math.floor(hours / 24)) + " " : "";
	return `${days}${hours % 24}h${String(minutes % 60).padStart(2, "0")}`;
}

const warned = new Set();
export function onUsage(message) {
	if (!message.heavy || warned.has(message.conversation)) return;
	warned.add(message.conversation);
	if (message.conversation === state.current) notice(t("heavyContext", compact.format(message.context)));
}

// The windows of an account's limits, by the names Claude Code gives them; another one shows its name made readable
const WINDOWS = {
	"five_hour": "fiveHours",
	"seven_day": "week",
	"seven_day_opus": "weekOpus",
	"seven_day_sonnet": "weekSonnet",
};
export function windowName(period) {
	if (WINDOWS[period]) return t(WINDOWS[period]);
	const words = period.replaceAll("_", " ");
	return `${words.charAt(0).toUpperCase()}${words.slice(1)}`;
}

function quotaKey(name, plan = state.accounts.labels?.[name]) {
	return plan ? JSON.stringify([plan, name.toLowerCase()]) : name;
}

// An account by its plan, with its own name where another of `names` has the same plan
export function accountLabel(name, names, labels = state.accounts.labels || {}) {
	const plan = Object.hasOwn(labels, name) && labels[name];
	const shared = plan && names.some((other) => other !== name && labels[other] === plan);
	return shared ? `${plan} (${name})` : plan || name;
}

// What an account used of each of its limits, in one line, empty while nothing was told
export function usedOf(name) {
	const used = Object.entries(state.limits[quotaKey(name)]?.used || {});
	return used.map(([period, share]) => `${windowName(period)} ${Math.round(share * 100)} %`).join(" · ");
}

export function rememberLimits(name, limit) {
	const key = quotaKey(name);
	const entry = state.limits[key];
	const resets = { ...entry?.resets };
	for (const period of Object.keys(limit.used)) resets[period] = limit.resets?.[period];
	state.limits[key] = { ...entry, used: { ...entry?.used, ...limit.used }, resets };
	save(LIMITS_KEY, JSON.stringify(state.limits));
}

function quotaMeter(period, used, resetAt) {
	const meter = element("div", "meter");
	const track = element("div", "track");
	const fill = element("div", used >= 0.9 ? "fill high" : "fill");
	fill.style.width = `${100 * (used ?? 0)}%`;
	track.append(fill);
	const label = element("span", "", windowName(period));
	meter.append(label, track);

	if (resetAt) {
		const reset = new Date(resetAt * 1000);
		const clock = element("time");
		clock.dateTime = reset.toISOString();
		meter.title = `${label.textContent} · ${reset.toLocaleString(LOCALE)}`;
		meter.append(clock);
		if (WINDOWS[period]) {
			clock.dataset.period = period;
			label.className = "pace";
		}
	}
	meter.append(element("span", "", used == null ? "?" : `${Math.round(used * 100)} %`));
	return meter;
}

let countdownTimer;
function updateCountdowns() {
	clearTimeout(countdownTimer);
	let next = Infinity;
	for (const clock of document.querySelectorAll("#usage time")) {
		const remaining = Date.parse(clock.getAttribute("datetime")) - Date.now();
		if (remaining <= 0) return renderUsage();
		clock.textContent = t("resetsIn", duration(Math.ceil(remaining / 60000) * 60000));
		next = Math.min(next, remaining % 60000 || 60000);

		const period = clock.getAttribute("data-period");
		if (!period) continue;
		const minutes = period === "five_hour" ? 300 : 7 * 1440;
		const elapsed = Math.max(0, minutes - remaining / 60000);
		const meter = clock.parentElement;
		meter.style.setProperty("--elapsed", String(elapsed / minutes));
		const model = period === "seven_day" ? "" : `${windowName(period)} `;
		meter.querySelector(".pace").textContent = period === "five_hour"
			? `${Math.floor(elapsed / 60)}/${t("fiveHours")}`
			: `${model}${Math.floor(elapsed / 1440) + 1}/${t("shortDays", 7)}`;
	}
	if (Number.isFinite(next)) countdownTimer = setTimeout(updateCountdowns, next);
}
document.addEventListener("visibilitychange", updateCountdowns);

export function renderUsage() {
	const box = $("usage");
	const { names, by_runner = {} } = state.accounts;
	const labels = { ...state.accounts.labels };
	const grouped = new Map();
	for (const name of names) {
		const key = quotaKey(name);
		if (!grouped.has(key) || inUse(name)) grouped.set(key, name);
	}
	const online = grouped.size;
	for (const [key, name] of grouped) {
		const runners = Object.keys(by_runner).filter((runner) => by_runner[runner].some((alias) => quotaKey(alias) === key));
		state.limits[key] = { ...state.limits[key], name, plan: labels[name], runners };
	}
	for (const [key, entry] of Object.entries(state.limits)) {
		for (const [period, reset] of Object.entries(entry.resets || {})) {
			if (reset * 1000 <= Date.now()) {
				entry.used[period] = 0;
				delete entry.resets[period];
			}
		}
		if (!entry.name || grouped.has(key)) continue;
		if (names.includes(entry.name) || entry.runners.every((runner) => Object.hasOwn(by_runner, runner))) {
			delete state.limits[key];
			continue;
		}
		grouped.set(key, entry.name);
		labels[entry.name] = entry.plan;
	}
	save(LIMITS_KEY, JSON.stringify(state.limits));
	const accounts = [...grouped.values()];
	// A click beside an account's name, which picks that account, has the PC read the limits again
	box.onclick = (event) => {
		if ((/** @type {Element} */ (event.target)).closest("button")) return;
		// A tablet's lines of accounts unfold, and fold back
		box.classList.toggle("open");
		send({ kind: "limits" }) || notice(t("noConnection"));
	};
	box.replaceChildren(...accounts.map((name) => {
		const block = element("div", inUse(name) ? "account preferred" : "account");
		// With several accounts, a click on one sends the next new conversations there
		const plan = Object.hasOwn(labels, name) && labels[name];
		const label = accountLabel(name, accounts, labels) || t("account");
		const selectable = online > 1 && names.includes(name);
		const title = element(selectable ? "button" : "div", "account-name", label);
		if (selectable) {
			title.title = t(inUse(name) ? "preferredAccount" : "preferAccount");
			title.onclick = () => send({ kind: "prefer", account: name }) || notice(t("noConnection"));
		}
		block.append(title);
		const entry = state.limits[quotaKey(name, plan)];
		const windows = { five_hour: null, seven_day: null, ...entry?.used };
		for (const [period, used] of Object.entries(windows)) {
			block.append(quotaMeter(period, used, entry?.resets?.[period]));
		}
		return block;
	}));
	renderQuotas();
	updateCountdowns();
}
