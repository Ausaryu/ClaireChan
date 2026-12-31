// @ts-check

// The meeting this device records: its microphone goes to the hub as it is heard, whatever page is shown.
// What the hub does not have yet is kept, so that a lost connection leaves no hole in the meeting

import { load, save, state } from "../state.js";
import { api, reloadIfIdle } from "../hub.js";
import { loudness, release } from "../dictation.js";

const KEY = "claire.recording";
const RECONNECT_MS = 2000;
const BYTES_S = 32_000;
const OVER = 4410;
const LAST_MS = 1000;

/**
 * @typedef {object} Take
 * @property {string} meeting
 * @property {AudioContext} audio
 * @property {MediaStream} stream
 * @property {AudioWorkletNode} [node]
 * @property {ArrayBuffer[]} sound What the hub did not say it has
 * @property {number} from Where `sound` starts in the meeting, in bytes, -1 until the hub says what it has
 * @property {boolean} ending
 * @property {WebSocket} [socket]
 * @property {boolean} heard Whether the hub takes the sound now, being connected
 * @property {WakeLockSentinel} [awake]
 */

/** @type {Take | null} */
let take = null;

export const recorder = {
	/** What shows the recording, told as it starts, stops, loses the hub or finds it again */
	changed: () => {},
	/** @type {(level: number) => void} The loudness of the last 100 ms, from 0 to 1 */
	level: () => {},
};

/** The meeting this device records, or was recording when its page was closed */
export const recorded = () => take?.meeting || load(KEY);

/** @returns {"on" | "offline" | "ending" | "cut" | ""} Where the recording of this device is, `cut` when its page was closed on it */
export function recording() {
	if (!take) return load(KEY) ? "cut" : "";
	if (take.ending) return "ending";
	return take.heard ? "on" : "offline";
}

/** The seconds this device recorded */
export function lasted() {
	return take ? (Math.max(0, take.from) + size(take)) / BYTES_S : 0;
}

/** @param {Take} current */
const size = (current) => current.sound.reduce((sum, chunk) => sum + chunk.byteLength, 0);

/**
 * Records a new meeting, or goes on with the one it was recording. Throws when the microphone is refused or the hub away
 * @param {string} [meeting]
 */
export async function record(meeting = "") {
	if (take) return;
	const audio = new AudioContext();
	const current = take = /** @type {Take} */ ({ meeting, audio, sound: [], from: -1, ending: false, heard: false });
	try {
		// Echo cancelling and noise removal would take a voice at the other end of the room for a noise
		const wanted = { echoCancellation: false, noiseSuppression: false, autoGainControl: true };
		current.stream = await navigator.mediaDevices.getUserMedia({ audio: wanted });
		await audio.audioWorklet.addModule("/static/js/worklet.js");
		const body = JSON.stringify({ source: "phone" });
		current.meeting ||= (await (await api("/api/meetings", { method: "POST", body })).json()).id;
	} catch (error) {
		release(current);
		take = null;
		throw error;
	}
	save(KEY, current.meeting);
	state.recording = true;

	const node = current.node = new AudioWorkletNode(audio, "samples");
	node.port.onmessage = ({ data }) => (data ? hear(current, data) : sendEnd(current));
	audio.createMediaStreamSource(current.stream).connect(node).connect(audio.destination);
	audio.onstatechange = () => { if (audio.state !== "closed") wake(); };
	// Another app that takes the microphone ends the track: the page then offers to go on
	current.stream.getTracks()[0].onended = () => { if (!current.ending) stop(current, "cut"); };
	wake();
	connect(current);
	recorder.changed();
}

/** Ends the meeting once the hub has all of its sound, even one whose page was closed since */
export async function finish() {
	if (!take) {
		await api(`/api/meetings/${load(KEY)}/end`, { method: "POST" });
		save(KEY, "");
	} else if (!take.ending) {
		take.ending = true;
		const current = take;
		current.node.port.postMessage(null);
		// A sound the browser suspended answers nothing
		setTimeout(() => current.audio.state !== "closed" && sendEnd(current), LAST_MS);
	}
	recorder.changed();
}

/** The page may have been hidden or its screen locked, which stops the sound and lets the screen turn off */
function wake() {
	if (!take || document.hidden) return;
	const current = take;
	if (current.audio.state !== "running") current.audio.resume().catch(() => {});
	if (current.awake && !current.awake.released) return;
	navigator.wakeLock?.request("screen").then((lock) => {
		if (take === current) current.awake = lock;
		else lock.release();
	}).catch(() => {});
}
document.addEventListener("visibilitychange", wake);

/** @param {Take} current @param {Int16Array} chunk */
function hear(current, chunk) {
	const sound = /** @type {ArrayBuffer} */ (chunk.buffer);
	current.sound.push(sound);
	if (current.heard) current.socket.send(sound);
	recorder.level(loudness(chunk));
}

/** @param {Take} current */
function connect(current) {
	const scheme = location.protocol === "https:" ? "wss" : "ws";
	const socket = current.socket = new WebSocket(`${scheme}://${location.host}/ws/meeting/${current.meeting}?token=${encodeURIComponent(state.token)}`);
	socket.onmessage = ({ data }) => has(current, JSON.parse(data).have);
	socket.onclose = ({ code }) => {
		current.heard = false;
		if (take !== current) return;
		if (code === OVER || (code === 1000 && current.ending)) return stop(current);
		recorder.changed();
		setTimeout(() => take === current && connect(current), RECONNECT_MS);
	};
}

/**
 * Forgets what the hub has, and as it connects, sends all the rest
 * @param {Take} current
 * @param {number} have The bytes of the meeting the hub has
 */
function has(current, have) {
	if (current.from < 0) current.from = have;
	while (current.sound.length && current.from + current.sound[0].byteLength <= have) current.from += current.sound.shift().byteLength;
	if (current.heard) return;
	let skipped = Math.max(0, have - current.from);
	for (const chunk of current.sound) {
		current.socket.send(chunk.slice(skipped));
		skipped = 0;
	}
	current.heard = true;
	if (current.audio.state === "closed") current.socket.send("end");
	recorder.changed();
}

/** Once the microphone gave its last sound, which a hub out of reach is told as it comes back
 * @param {Take} current
 */
function sendEnd(current) {
	release(current);
	if (current.heard) current.socket.send("end");
}

/** @param {Take} current @param {"cut"} [why] Whether the meeting may go on */
function stop(current, why) {
	take = null;
	if (!why) save(KEY, "");
	release(current);
	current.awake?.release();
	current.socket.onclose = null;
	current.socket.close();
	state.recording = false;
	recorder.changed();
	reloadIfIdle();
}
