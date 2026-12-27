// @ts-check

import { state } from "./state.js";
import { connect, send } from "./hub.js";
import { visited } from "./address.js";
import { show } from "./conversations.js";
import { renderThread } from "./thread.js";

// What the user sent from this device, until the hub says it has it. A connection that drops tells nothing of what it lost:
// each message goes again at the next one, under the id by which the hub takes it once. It survives a closed page

/**
 * @typedef {Protocol.FromClient.Prompt | Protocol.FromClient.Verdict} Message
 * @typedef {{ id: string, at: number, after: string, sent: number, message: Message }} Letter
 * `after` is the letter that opens the conversation of this one, until the hub tells which conversation that is
 */

const STORE = "letters";
// How long the hub has to answer before the connection is taken for dead, twice as long at each try, up to `TRIES` times
const WAIT_MS = 8000;
const TRIES = 5;
// What a slow network carries at least, a picture taking a while to leave
const BYTES_PER_MS = 20;
// An answer usually comes before the user could read that it did not
const LATE_MS = 1000;

/** @type {Letter[]} */
let letters = [];
// Those the hub has, shown until it tells where they went
/** @type {Set<string>} */
const received = new Set();
let tries = 0;
let watching = 0;

// Does something in the storage of the letters, which last as long as the page where a private window refuses it.
// It is opened each time, as Safari drops the one of a page that slept
/** @param {(store: IDBObjectStore) => void} act */
function stored(act) {
	try {
		const asked = indexedDB.open("claire", 1);
		asked.onupgradeneeded = () => asked.result.createObjectStore(STORE, { keyPath: "id" });
		asked.onsuccess = () => {
			const change = asked.result.transaction(STORE, "readwrite");
			change.oncomplete = () => asked.result.close();
			act(change.objectStore(STORE));
		};
	} catch { /* not kept */ }
}

const waiting = () => letters.filter(({ id }) => !received.has(id));

/** @param {Letter} letter */
const opens = ({ after, message }) => message.kind === "prompt" && !message.conversation && !after;

// The letters a closed page left go with those of this one
stored((store) => {
	const asked = store.getAll();
	asked.onsuccess = () => {
		const known = new Set(letters.map(({ id }) => id));
		const left = asked.result.filter(({ id }) => !known.has(id)).sort((a, b) => a.at - b.at);
		if (!left.length) return;
		// The page may have closed before the answer to them
		for (const letter of left) letter.sent = 1;
		letters = [...left, ...letters];
		if (!state.current) state.opening ||= left.filter(opens).at(-1)?.id || "";
		if (state.connected) deliver(left);
		renderThread();
	};
});

/** @param {Message} message */
export function post(message) {
	const id = crypto.randomUUID();
	/** @type {Letter} */
	const letter = { id, at: Date.now() / 1000, after: "", sent: 0, message: { ...message, id } };
	if (opens(letter)) {
		letter.after = state.opening;
		state.opening ||= id;
	}
	letters.push(letter);
	stored((store) => store.put(letter));
	setTimeout(() => waiting().includes(letter) && renderThread(true), LATE_MS);
	if (state.connected) deliver([letter]);
	// At once, rather than at the end of the wait before the next try
	else if (state.token && (state.socket?.readyState ?? WebSocket.CLOSED) === WebSocket.CLOSED) connect();
}

// Sends again, in their order, those the hub gave no answer to, once it said hello
export function flush() {
	deliver(waiting());
}

/** @param {Letter[]} sent */
function deliver(sent) {
	for (const letter of sent) {
		if (!letter.after && send(letter.message)) letter.sent++;
	}
	watch();
}

// A connection may be dead without a word, as that of a phone that slept
function watch() {
	clearTimeout(watching);
	const left = waiting();
	if (!left.length) return;
	const pictures = left.flatMap(({ message }) => (message.kind === "prompt" ? message.images || [] : []));
	const bytes = pictures.reduce((total, { data }) => total + data.length, 0);
	watching = window.setTimeout(() => {
		tries = Math.min(tries + 1, TRIES);
		if (state.connected) connect();
	}, WAIT_MS * 2 ** tries + bytes / BYTES_PER_MS);
}

/** @param {Protocol.ToClient.Received} answer */
export function onReceived({ prompt, conversation }) {
	const letter = letters.find(({ id }) => id === prompt);
	if (!letter) return;
	const { message } = letter;
	stored((store) => store.delete(prompt));
	received.add(prompt);
	tries = 0;
	watch();
	// Those that never come back as a prompt, or may already have
	if (message.kind === "verdict" || message.text === "/clear" || letter.sent > 1) drop([prompt]);

	if (opens(letter)) {
		message.conversation = conversation;
		for (const next of letters.filter(({ after }) => after === prompt)) {
			next.after = "";
			next.message.conversation = conversation;
			stored((store) => store.put(next));
			deliver([next]);
		}
		if (state.opening === prompt && !state.current) {
			show(conversation);
			visited("replace");
		}
	}
	renderThread(true);
}

/** The user takes back a message that did not leave. @param {string} id */
export function withdraw(id) {
	forget(id);
	const [heir, ...others] = letters.filter(({ after }) => after === id);
	if (state.opening === id) state.opening = heir?.id || "";
	if (heir) {
		heir.after = "";
		for (const other of others) other.after = heir.id;
		stored((store) => [heir, ...others].forEach((letter) => store.put(letter)));
		if (state.connected) deliver([heir]);
	}
	renderThread(true);
}

/** @param {string} id */
function forget(id) {
	stored((store) => store.delete(id));
	drop([id]);
}

/** These prompts show by themselves now, in their conversation or in its queue. @param {(string | undefined)[]} prompts */
export function drop(prompts) {
	letters = letters.filter(({ id }) => !prompts.includes(id));
	for (const id of prompts) if (id) received.delete(id);
}

/** The history of a conversation came, with all the hub had of it. @param {string} conversation */
export function settle(conversation) {
	drop(letters.filter(({ id, message }) => received.has(id) && message.conversation === conversation).map(({ id }) => id));
}

/**
 * The prompts of a conversation that do not show elsewhere yet, those that open one being on the page of a new one
 * @param {string} conversation
 */
export const unsettled = (conversation) => letters.flatMap(({ id, at, message }) => {
	if (message.kind !== "prompt" || (message.conversation || "") !== conversation) return [];
	const late = !received.has(id) && (!state.connected || Date.now() - at * 1000 >= LATE_MS);
	return [{ id, text: message.text || "", pictures: message.images || [], late }];
});

/** Whether an answer to a request did not reach the hub yet. @param {string} conversation @param {string} request */
export const answering = (conversation, request) => letters.some(({ message }) => (
	message.kind === "verdict" && message.conversation === conversation && message.request === request
));

// A device signed out keeps nothing of what was typed on it
export function forgetLetters() {
	letters = [];
	received.clear();
	state.opening = "";
	stored((store) => store.clear());
}
