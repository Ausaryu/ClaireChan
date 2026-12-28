// @ts-check

import { state } from "../state.js";
import { $, element } from "../dom.js";
import { faceImage, t } from "../i18n.js";
import { STILL, tint } from "../live/cards.js";
import { svgIcon } from "../machines.js";
import { HOST, USER, hueOf, modelName, pointOf, seatOf, seated, view, words } from "./model.js";

// The table seen from above: the voices around it with the user and the one who convened them, their points laid before them,
// a line from each voice to those it answered, and what is said flying from one to the other as it comes

/** @typedef {import("./model.js").Word} Word */
/** @typedef {import("./model.js").Table} Table */

const SVG = "http://www.w3.org/2000/svg";
const PLUS = "M12 5v14M5 12h14";
const PERSON = "M12 11.5a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4.5 20.5a7.5 7.5 0 0 1 15 0";
const FLIGHT_MS = 1100;
// How long each thing said stays at the center of the table while the next one waits, and when many of them do
const STAY_MS = 2300;
const HURRY_MS = 700;
const MANY = 6;
// The most seats the hub takes at a table, `SEATS` in `hub/store/round_tables.py`
const SEATS = 8;
// How many voices may lay papers that read their number. With more, the papers are dots.
const ROOMY = 4;
// Half the width and height of the ring of seats, in percent of the scene, and the middle of it, above which the names leave room
const RING = { x: 40, y: 36, middle: 46 };

/** @type {Map<string, HTMLElement>} The nodes of those who sit, by letter */
const nodes = new Map();
/** @type {Map<string, { x: number, y: number }>} Where each sits, in percent of the scene */
const places = new Map();

const played = {
	// The table drawn last
	id: "",
	/** @type {Set<string>} What was said and already shows, by key */
	shown: new Set(),
	/** @type {Word[]} What waits to be played */
	waiting: [],
	/** @type {Word | null} What the center of the table shows */
	word: null,
	timer: 0,
	replaying: false,
};

/** What a press on the scene does, which the page sets */
export const presses = {
	/** @param {string} _letter */
	seat: (_letter) => {},
	/** @param {string} _point */
	point: (_point) => {},
	add: () => {},
};

/** @param {string} letter @param {number} depth How far toward the center, from 0 at the seat to 1 */
function toward(letter, depth) {
	const { x, y } = places.get(letter) || { x: 50, y: RING.middle };
	return { x: x + (50 - x) * depth, y: y + (RING.middle - y) * depth };
}

/** The user sits at the bottom, the voices after them clockwise, then the free chair and the one who convened the table
 * @param {string[]} order
 */
function sit(order) {
	places.clear();
	order.forEach((letter, index) => {
		const angle = Math.PI / 2 + (index / order.length) * 2 * Math.PI;
		places.set(letter, { x: 50 + RING.x * Math.cos(angle), y: RING.middle + RING.y * Math.sin(angle) });
	});
}

/**
 * @param {string} letter
 * @param {Node | string} disc
 * @param {string} name
 */
function build(letter, disc, name) {
	const node = element("button", "seat");
	node.type = "button";
	node.dataset.letter = letter;
	const round = element("span", "seat-disc");
	round.append(disc);
	node.append(round, element("span", "seat-name", name), element("span", "seat-model"), element("span", "seat-doing"));
	node.onclick = () => (letter === "+" ? presses.add() : presses.seat(letter));
	return node;
}

/** @param {string} letter @param {{ name: string, model?: string, status?: string, doing?: string }} told */
function update(letter, { name, model = "", status = "", doing = "" }) {
	const node = nodes.get(letter);
	const { x, y } = places.get(letter);
	node.style.left = `${x}%`;
	node.style.top = `${y}%`;
	node.dataset.status = status;
	for (const [part, text] of Object.entries({ ".seat-name": name, ".seat-model": model, ".seat-doing": doing })) {
		const line = node.querySelector(part);
		if (line.textContent !== text) line.textContent = text;
	}
}

/** What a voice does now, in a word for its color and in a line
 * @param {Table} table
 * @param {import("./model.js").Seat} seat
 */
export function doingOf(table, seat) {
	if (view.asking.includes(seat.letter)) return { status: "asking", doing: t("tableAsks") };
	if (seat.failed) return { status: "failed", doing: t("tableFailed") };
	if (seat.running) return { status: "writing", doing: view.doing.get(seat.conversation) || t("tableThinks") };
	const over = (seat.done || 0) >= (table.round || 0) && Boolean(table.round);
	return { status: over ? "done" : "", doing: "" };
}

/**
 * @param {Table} table
 * @param {string} selected The letter of the voice picked, if any
 */
export function drawScene(table, selected) {
	const voices = seated(table);
	const order = [USER, ...voices.map((seat) => seat.letter), ...(voices.length < SEATS ? ["+"] : []), HOST];
	if (played.id !== table.id) {
		stopPlaying();
		nodes.clear();
		$("table-seats").replaceChildren();
		Object.assign(played, { id: table.id, shown: new Set(words(table).map((word) => word.key)), word: words(table).at(-1) || null });
	}
	sit(order);

	for (const [letter, node] of nodes) {
		if (order.includes(letter)) continue;
		node.remove();
		nodes.delete(letter);
	}
	for (const letter of order) {
		if (nodes.has(letter)) continue;
		const face = letter === HOST ? faceImage() : letter === "+" ? svgIcon(PLUS) : letter === USER ? svgIcon(PERSON) : letter;
		const node = build(letter, face, "");
		if (letter !== USER && letter !== HOST && letter !== "+") tint(node, hueOf(letter));
		nodes.set(letter, node);
	}
	// In the order they sit, which the Tab key follows
	$("table-seats").replaceChildren(...order.map((letter) => nodes.get(letter)));

	const hosting = state.busy.has(table.convener);
	update(USER, { name: t("tableYou") });
	update(HOST, {
		name: $("her-name").textContent, model: t("tableHost"), status: hosting ? "writing" : "",
		doing: hosting ? view.doing.get(table.convener) || t("tableThinks") : "",
	});
	if (nodes.has("+")) update("+", { name: t("tableAdd") });
	for (const seat of voices) {
		update(seat.letter, { name: seat.name, model: modelName(seat.model, table), ...doingOf(table, seat) });
		nodes.get(seat.letter).setAttribute("aria-pressed", String(seat.letter === selected));
	}
	take(table);
	drawLaid(table, selected);
	drawCenter(table);
}

/** What was said since the last drawing waits for its turn to be shown
 * @param {Table} table
 */
function take(table) {
	const known = new Set([...played.shown, ...played.waiting.map((word) => word.key)]);
	const all = words(table);
	const current = new Set(all.map((word) => word.key));
	played.waiting = [...played.waiting.filter((word) => current.has(word.key)), ...all.filter((word) => !known.has(word.key))];
	if (!played.timer && played.waiting.length) next();
}

/** The points before each voice, and the lines between those who answered one another
 * @param {Table} table
 * @param {string} selected
 */
function drawLaid(table, selected) {
	const shown = words(table).filter((word) => played.shown.has(word.key));
	const objected = new Set(shown.filter((word) => word.kind === "objects").map((word) => word.about));
	const laid = seated(table).filter((seat) => seat.points?.length).map((seat) => {
		const pile = element("div", "table-pile");
		// Past the names, which hang toward the center under the voices of the top
		const above = Math.max(0, RING.middle - places.get(seat.letter).y) / RING.y;
		const { x, y } = toward(seat.letter, 0.34 + 0.26 * above);
		pile.style.left = `${x}%`;
		pile.style.top = `${y}%`;
		tint(pile, hueOf(seat.letter));
		for (const point of seat.points.filter((each) => played.shown.has(each.id))) {
			const paper = element("button", "table-paper", point.id);
			paper.type = "button";
			paper.title = point.title;
			paper.dataset.fate = point.fate || "";
			paper.classList.toggle("objected", objected.has(point.id) && point.fate !== "withdraws");
			paper.onclick = () => presses.point(point.id);
			pile.append(paper);
		}
		return pile;
	});
	$("table-laid").replaceChildren(...laid);
	$("table-laid").classList.toggle("crowded", laid.length > ROOMY);

	/** @type {Map<string, { word: Word, count: number }>} */
	const lines = new Map();
	for (const word of shown) {
		if (!["objects", "concedes", "completes"].includes(word.kind)) continue;
		const key = `${word.from} ${word.to} ${word.kind}`;
		lines.set(key, { word, count: (lines.get(key)?.count || 0) + 1 });
	}
	$("table-lines").replaceChildren(...[...lines.values()].map(({ word, count }) => {
		const path = document.createElementNS(SVG, "path");
		path.setAttribute("d", way(word.from, word.to, word.kind));
		path.dataset.verdict = word.kind;
		path.style.strokeWidth = `${1 + Math.min(count, 5) * 0.7}px`;
		path.classList.toggle("dim", Boolean(selected) && ![word.from, word.to].includes(selected));
		return path;
	}));
}

/** The line from a voice to the one it answers, bowed toward the center, those of each verdict beside the others
 * @param {string} from
 * @param {string} to
 * @param {string} kind
 */
function way(from, to, kind) {
	const [a, b] = [toward(from, 0.16), toward(to, 0.16)];
	const aside = { objects: 0, concedes: 7, completes: -7 }[kind] ?? 0;
	// To the left of the way it goes, so that an answer and the one it gets back never cover one another
	const [cx, cy] = [50 + (b.y - a.y) * 0.12 + aside, RING.middle - (b.x - a.x) * 0.12 + aside];
	return `M${a.x} ${a.y}Q${cx} ${cy} ${b.x} ${b.y}`;
}

/** The center of the table: what is being said, or the question until someone speaks
 * @param {Table} table
 */
function drawCenter(table) {
	const center = /** @type {HTMLButtonElement} */ ($("table-center"));
	const { word } = played;
	center.dataset.kind = word?.kind || "";
	const [who, line] = word ? [spoken(table, word), word.title] : [t("tableQuestion"), table.question];
	if (center.dataset.key === `${word?.key || ""} ${line}`) return;
	center.dataset.key = `${word?.key || ""} ${line}`;
	center.replaceChildren(element("span", "table-who", who), element("span", "table-line", line));
	center.onclick = () => (word?.about && word.kind !== "remark" && pointOf(table, word.about) ? presses.point(word.about) : presses.seat(word?.from || ""));
	if (!STILL.matches) center.animate({ opacity: [0.2, 1], transform: ["translate(-50%, -46%)", "translate(-50%, -50%)"] }, { duration: 320, easing: "ease-out" });
}

/** Who says it, and to whom
 * @param {Table} table
 * @param {Word} word
 */
export function spoken(table, word) {
	const named = (/** @type {string} */ letter) => (
		letter === USER ? t("tableYou") : letter === HOST ? $("her-name").textContent : seatOf(table, letter)?.name || letter
	);
	const from = named(word.from);
	switch (word.kind) {
		case "point": return t("tableLays", from, word.about);
		case "remark": return word.to ? t("tableTells", from, named(word.to)) : t("tableSpeaks", from);
		case "conclusion": return t("tableConcludes", from);
		default: return t(`table_${word.kind}`, from, word.about);
	}
}

function next() {
	const word = played.waiting.shift();
	if (!word || !view.table) {
		played.timer = 0;
		played.replaying = false;
		view.changed();
		return;
	}
	const hurried = !played.replaying && played.waiting.length >= MANY;
	played.word = word;
	drawCenter(view.table);
	fly(word, hurried ? HURRY_MS : FLIGHT_MS, () => {
		played.shown.add(word.key);
		if (view.table) drawLaid(view.table, selectedLetter());
	});
	played.timer = setTimeout(next, STILL.matches ? 0 : hurried ? HURRY_MS : STAY_MS);
}

const selectedLetter = () => [...nodes].find(([, node]) => node.ariaPressed === "true")?.[0] || "";

/**
 * What is said flies from the one who says it to the one it is for, or to the center of the table
 * @param {Word} word
 * @param {number} duration
 * @param {() => void} landed
 */
function fly(word, duration, landed) {
	const scene = $("table-scene");
	const { width, height } = scene.getBoundingClientRect();
	if (STILL.matches || document.hidden || !width || !places.has(word.from)) return landed();
	const a = places.get(word.from);
	const b = word.to ? toward(word.to, 0.1) : toward(word.from, 0.45);
	const note = element("div", "table-note", word.kind === "conclusion" ? "" : word.about || "...");
	note.dataset.kind = word.kind;
	if (word.from !== USER && word.from !== HOST) tint(note, hueOf(word.from));
	$("table-flights").append(note);
	const frames = Array.from({ length: 13 }, (_, step) => {
		const at = step / 12;
		// Lifted off the table halfway, and drawn toward its center
		const pull = 4 * at * (1 - at) * (word.to ? 0.4 : 0);
		const x = a.x + (b.x - a.x) * at;
		const y = a.y + (b.y - a.y) * at;
		const px = ((x + (50 - x) * pull) / 100) * width;
		const py = ((y + (RING.middle - y) * pull) / 100) * height;
		return { transform: `translate(${px}px, ${py}px) translate(-50%, -50%) scale(${0.7 + 0.9 * Math.sin(Math.PI * at) + 0.3 * at})` };
	});
	const flight = note.animate(frames, { duration, easing: "cubic-bezier(0.45, 0, 0.2, 1)", fill: "forwards" });
	flight.onfinish = () => {
		note.remove();
		landed();
		if (!word.to) return;
		const disc = nodes.get(word.to)?.querySelector(".seat-disc");
		if (disc instanceof HTMLElement) {
			disc.dataset.hit = word.kind;
			disc.animate({ transform: ["none", "scale(1.16)", "none"] }, { duration: 420, easing: "ease-out" });
			setTimeout(() => delete disc.dataset.hit, 900);
		}
	};
	const speaker = nodes.get(word.from)?.querySelector(".seat-disc");
	speaker?.animate({ transform: ["none", "scale(1.12)", "none"] }, { duration: 420, easing: "ease-out" });
}

function stopPlaying() {
	clearTimeout(played.timer);
	Object.assign(played, { timer: 0, waiting: [], replaying: false });
	$("table-flights").replaceChildren();
}

/** Plays the whole debate again from its first word, or goes to its end when it is being played */
export function replay() {
	const { table } = view;
	if (!table) return;
	const { replaying } = played;
	stopPlaying();
	if (replaying) {
		played.shown = new Set(words(table).map((word) => word.key));
		played.word = words(table).at(-1) || null;
		view.changed();
		return;
	}
	Object.assign(played, { shown: new Set(), word: null, replaying: true });
	view.changed();
}

export const replaying = () => played.replaying;
