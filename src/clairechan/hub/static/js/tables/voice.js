// @ts-check

import { element } from "../dom.js";
import { t } from "../i18n.js";
import { EFFORTS } from "../models.js";
import { act, modelName, view } from "./model.js";

// The form of a voice of the table: a guest the user adds, or one they change

/** @param {string} label @param {HTMLElement} input */
export function field(label, input) {
	const made = element("label", "table-field");
	made.append(element("span", "", label), input);
	return made;
}

/** @param {string[]} values @param {string} picked @param {(value: string) => string} named */
function select(values, picked, named) {
	const made = element("select");
	made.append(...values.map((value) => new Option(named(value), value, false, value === picked)));
	return made;
}

/**
 * @param {import("./model.js").Seat | null} seat The voice to change, none for a new guest
 * @param {() => void} close
 */
export function voiceForm(seat, close) {
	const form = element("form", "table-voice-form");
	const name = element("input");
	name.required = true;
	name.maxLength = 40;
	name.placeholder = t("tableNameExample");
	const knows = element("textarea");
	knows.placeholder = t("tableKnowsExample");
	const defends = element("textarea");
	defends.placeholder = t("tableDefendsExample");
	knows.required = defends.required = true;
	knows.rows = defends.rows = 2;
	name.value = seat?.name || "";
	knows.value = seat?.knows || "";
	defends.value = seat?.defends || "";
	const model = select(view.models, seat?.model || view.models[0], (value) => modelName(value, view.table));
	const effort = select(Object.keys(EFFORTS), seat?.effort || "high", (value) => t(EFFORTS[value]));

	const pair = element("div", "table-pair");
	pair.append(field(t("modelName"), model), field(t("effortName"), effort));
	const says = element("p", "table-says");
	says.setAttribute("role", "status");
	const cancel = element("button", "live-action", t("cancel"));
	cancel.type = "button";
	cancel.onclick = close;
	const save = element("button", "new", t(seat ? "tableSave" : "tableSeat"));
	save.type = "submit";
	const buttons = element("div", "table-buttons");
	buttons.append(cancel, save);
	form.append(
		element("h2", "", t(seat ? "tableChange" : "tableAdd")),
		field(t("tableName"), name), field(t("tableKnows"), knows), field(t("tableDefends"), defends), pair,
	);
	// What the change costs is said before it is made
	if (seat?.conversation) form.append(element("p", "live-note", t("tableRewrites")));
	else if (view.table.round) form.append(element("p", "live-note", t("tableLate")));
	form.append(says, buttons);
	form.onsubmit = async (event) => {
		event.preventDefault();
		save.disabled = true;
		const voice = { name: name.value.trim(), knows: knows.value.trim(), defends: defends.value.trim(), model: model.value, effort: effort.value };
		const refused = await act(seat ? { kind: "change", seat: seat.letter, voice } : { kind: "add", voice });
		save.disabled = false;
		says.textContent = refused;
		if (!refused) close();
	};
	return form;
}
