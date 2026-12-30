// @ts-check

import { state } from "./state.js";
import { $, element } from "./dom.js";
import { t } from "./i18n.js";
import { send } from "./hub.js";
import { notice } from "./thread.js";

const DEFAULTS = { on: true, at: 90, next: "room", terminals: false };
const LEAST = 40;
const MOST = 99;

export const rotation = () => ({ ...DEFAULTS, ...state.accounts.rotation });

// The accounts the next turns go to: those in use, else the one picked for new conversations
export function inUse(name) {
	const seats = rotation().on ? [state.accounts.in_use, state.accounts.codex_in_use].flatMap((seats) => Object.values(seats || {})) : [];
	return seats.length ? seats.includes(name) : name === state.accounts.preferred;
}

// When and how the turns change accounts by themselves, for all the machines
export function renderRotation() {
	const box = $("rotation");
	// Not under the user's fingers
	if (box.contains(document.activeElement) && document.activeElement.matches("input[type=number]")) return;
	const current = rotation();
	const change = (changes) => {
		if (!send({ kind: "rotate", rotation: { ...current, ...changes } })) {
			notice(t("noConnection"));
			renderRotation();
		}
	};

	const toggle = element("label", "toggle");
	const on = element("input");
	on.type = "checkbox";
	on.checked = current.on;
	on.onchange = () => change({ on: on.checked });
	toggle.append(on, element("span", "", t("rotation")));

	const line = element("label", "field");
	const at = element("input");
	at.type = "number";
	at.min = String(LEAST);
	at.max = String(MOST);
	at.inputMode = "numeric";
	at.value = String(current.at);
	at.disabled = !current.on;
	at.onchange = () => {
		const picked = Math.min(MOST, Math.max(LEAST, Math.round(Number(at.value)) || current.at));
		at.value = String(picked);
		at.blur();
		change({ at: picked });
	};
	line.append(element("span", "", t("rotationAt")), at);

	const choice = element("label", "field");
	const next = element("select");
	for (const [value, label] of [["room", t("rotationRoom")], ["weekly", t("rotationWeekly")]]) {
		const option = element("option", "", label);
		option.value = value;
		next.append(option);
	}
	next.value = current.next;
	next.disabled = !current.on;
	next.onchange = () => change({ next: next.value });
	choice.append(element("span", "", t("rotationNext")), next);

	const machine = element("label", "toggle");
	const terminals = element("input");
	terminals.type = "checkbox";
	terminals.checked = current.terminals;
	terminals.disabled = !current.on;
	terminals.onchange = () => change({ terminals: terminals.checked });
	machine.append(terminals, element("span", "", t("rotationTerminals")));

	const hint = !current.on ? "rotationOffHint" : current.next === "weekly" ? "rotationWeeklyHint" : "rotationRoomHint";
	box.replaceChildren(toggle, line, choice, element("p", "muted", t(hint, current.at)), machine, element("p", "muted", t("rotationTerminalsHint")));
}
