// @ts-check

import { state } from "../state.js";
import { api, reason } from "../hub.js";
import { chosen } from "../machines.js";
import { describe } from "../steps.js";

// The round table the page shows, read again from the hub each time its revision rises, and all that was said at it as one list
// in the order it came, which the scene plays

/** @typedef {Protocol.RoundTables.RoundTable} Table */
/** @typedef {Protocol.RoundTables.Seat} Seat */
/** @typedef {Protocol.RoundTables.Voice} Voice */
/** @typedef {Protocol.RoundTables.Act["do"]} Asked */
/**
 * Something said at the table. `from` and `to` are the letters of voices, "U" the user and "@" the one who convened it, `to` being
 * empty for the whole table. `about` is the id of the point laid or answered
 * @typedef {{ key: string, at: number, kind: "point" | "objects" | "concedes" | "completes" | "remark" | "conclusion", from: string, to: string, about: string, title: string, text: string }} Word
 */

export const USER = "U";
// No letter, as a voice may have any other than the user's
export const HOST = "@";
// The colors of the voices, in the order of their letters, as the mind maps name them
const HUES = ["blue", "orange", "green", "purple", "teal", "pink", "yellow", "sky"];

export const view = {
	/** @type {Table | null} */
	table: null,
	/** @type {string[]} The letters of the voices that wait for the user in their conversation */
	asking: [],
	/** @type {string[]} The models at hand for its voices */
	models: [],
	// Why the hub gave no table, empty when it did
	error: "",
	/** @type {Map<string, string>} What each conversation of the table does, as its last tool call says it */
	doing: new Map(),
	/** What the page does once a table is read or a step of its voices came */
	changed: () => {},
};

/** @param {string} letter */
export const hueOf = (letter) => HUES[(letter.charCodeAt(0) - 65) % HUES.length];

/** @param {Table} table */
export const seated = (table) => table.seats.filter((seat) => !seat.gone);

/** @param {Table} table @param {string} letter */
export const seatOf = (table, letter) => table.seats.find((seat) => seat.letter === letter);

/** @param {string} id @returns {Protocol.ToClient.TableEntry | undefined} */
export const entryOf = (id) => state.tables.find((entry) => entry.id === id);

/** @param {string} model @param {Table} table */
export const modelName = (model, table) => chosen({ id: "", runner: table.runner, model, effort: "" }).modelLabel;

/**
 * A point by its id, with the voice that laid it
 * @param {Table} table
 * @param {string} id
 */
export function pointOf(table, id) {
	for (const seat of table.seats) {
		const point = seat.points?.find((each) => each.id === id);
		if (point) return { seat, point };
	}
	return null;
}

/** @param {Table} table @returns {Word[]} */
export function words(table) {
	/** @type {Word[]} */
	const said = [];
	for (const seat of table.seats) {
		for (const point of seat.points || []) {
			said.push({ key: point.id, at: point.at, kind: "point", from: seat.letter, to: "", about: point.id, title: point.title, text: point.text });
		}
		for (const answer of seat.answers || []) {
			const found = pointOf(table, answer.to);
			const about = found?.point.title || table.remarks?.find((each) => each.id === answer.to)?.text || "";
			said.push({
				key: `${seat.id} ${answer.to} ${answer.at}`, at: answer.at, kind: answer.verdict, from: seat.letter,
				to: found?.seat.letter || USER, about: answer.to, title: about, text: answer.text,
			});
		}
	}
	for (const remark of table.remarks || []) {
		said.push({ key: remark.id, at: remark.at, kind: "remark", from: USER, to: remark.to || "", about: remark.id, title: remark.text, text: remark.text });
	}
	const { conclusion } = table;
	if (conclusion) {
		said.push({
			key: `conclusion ${conclusion.at}`, at: conclusion.at, kind: "conclusion", from: HOST, to: USER, about: "",
			title: conclusion.recommendation, text: conclusion.recommendation,
		});
	}
	return said.sort((a, b) => a.at - b.at);
}

/** What the others and the user's remarks got back: the answers to a point or a remark, each with its voice
 * @param {Table} table
 * @param {string} id
 */
export const answersTo = (table, id) => seated(table).flatMap((seat) => (
	(seat.answers || []).filter((answer) => answer.to === id).map((answer) => ({ seat, answer }))
));

// One reading at a time, and one more after it when the table changed meanwhile
let reading = false;
let again = false;

/** Reads the table the page is on again, which another one the user went to since replaces */
export async function read() {
	if (reading) {
		again = true;
		return;
	}
	reading = true;
	const id = state.table;
	try {
		/** @type {Protocol.RoundTables.Shown} */
		const shown = await (await api(`/api/tables/${encodeURIComponent(id)}`)).json();
		if (id === state.table) Object.assign(view, { ...shown, error: "" });
	} catch (error) {
		if (id === state.table) view.error = reason(error);
	}
	reading = false;
	if (again) {
		again = false;
		await read();
	} else view.changed();
}

/**
 * What the user does at the table
 * @param {Asked} asked
 * @returns {Promise<string>} Why the hub refused it, empty once done
 */
export async function act(asked) {
	try {
		const body = JSON.stringify({ do: asked });
		await api(`/api/tables/${encodeURIComponent(state.table)}`, { method: "POST", body });
		return "";
	} catch (error) {
		return reason(error);
	}
}

/**
 * Keeps what a conversation does now, told once its table is on screen
 * @param {string} id
 * @param {Record<string, any>} event
 * @returns {boolean} Whether it changed what the page may show of it
 */
export function follow(id, event) {
	if (event.kind === "tool") view.doing.set(id, describe(event.tool, event.input));
	else if (["prompt", "reply", "failed", "died"].includes(event.kind)) view.doing.delete(id);
	else return false;
	return true;
}
