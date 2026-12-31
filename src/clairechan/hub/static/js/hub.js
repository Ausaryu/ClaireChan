// @ts-check

import { LIMITS_KEY, TOKEN_KEY, load, save, state } from "./state.js";
import { $ } from "./dom.js";
import { hubText, t } from "./i18n.js";
import { receive } from "./messages.js";
import { forgetMaps } from "./maps/outbox.js";
import { forgetLetters } from "./outbox.js";

const RETRY_MS = [1000, 2000, 5000, 10000];
// The path something other than the hub last refused, which the banner tells until that path answers
let barred = "";

// Connection

// The socket of a previous connection, closed without the reconnection its close would schedule
function dropSocket() {
	clearTimeout(state.retry);
	const socket = state.socket;
	state.socket = null;
	if (!socket) return;
	socket.onclose = socket.onmessage = null;
	socket.close();
}

export function connect() {
	dropSocket();
	state.connected = false;
	// Another tab may have renewed the token since: the stored one is the one that works
	state.token = load(TOKEN_KEY) || state.token;
	const token = state.token;
	const url = `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/client?token=${encodeURIComponent(token)}`;
	const socket = new WebSocket(url);
	state.socket = socket;
	socket.onopen = () => {
		state.failures = 0;
		$("offline").hidden = true;
	};
	socket.onmessage = (message) => receive(JSON.parse(message.data));
	socket.onclose = async (closing) => {
		state.connected = false;
		if (closing.code === 4401) {
			const latest = await latestToken();
			if (state.socket !== socket) return;
			if (latest === token) {
				forget(t("tokenRefused"));
				return;
			}
		}
		const wait = RETRY_MS[Math.min(state.failures++, RETRY_MS.length - 1)];
		$("offline").hidden = state.failures < 2;
		$("offline").textContent = t("offline");
		state.retry = setTimeout(connect, wait);
	};
}

/** @param {Protocol.FromClient.Message} message */
export function send(message) {
	if (state.socket?.readyState === WebSocket.OPEN) {
		state.socket.send(JSON.stringify(message));
		return true;
	}
	return false;
}

// A call to the hub's API with the device's token, where any failure throws. The hub alone may refuse the token, which is then
// forgotten: a proxy in front of it or a service a plugin relays also answers 401, which the banner tells.
export async function api(path, init = {}) {
	const token = state.token;
	const address = path.split("?")[0];
	const response = await fetch(path, { ...init, headers: { ...init.headers, Authorization: `Bearer ${token}` } });
	if (response.ok) {
		if (barred === address) {
			barred = "";
			if (state.connected) $("offline").hidden = true;
		}
		return response;
	}

	const told = await response.json().catch(() => null);
	let why = told?.error || String(response.status);
	if (response.status === 401) {
		if ([told?.error, told?.detail].includes("unauthorized")) {
			const latest = await latestToken();
			if (latest && latest !== token) {
				state.token = latest;
				return api(path, init);
			}
			if (latest) forget(t("tokenRefused"));
		} else {
			barred = address;
			why = t("refusedElsewhere", address, response.headers.get("WWW-Authenticate") || why);
			$("offline").textContent = why;
			$("offline").hidden = false;
		}
	}
	throw Object.assign(new Error(why), { status: response.status });
}

// The token that works, once no tab is renewing it: the hub refuses the former one before the page has the new one
const latestToken = () => navigator.locks.request(TOKEN_KEY, () => load(TOKEN_KEY) || state.token);

// A token lasts a few weeks once issued: the hub asks for a new one each day the page is used, the former one ending at once.
// `api` would wait for the lock this holds.
export const renew = () => navigator.locks.request(TOKEN_KEY, async () => {
	const former = state.token;
	state.token = load(TOKEN_KEY) || former;
	if (state.token !== former) return;
	try {
		const response = await fetch("/api/token", { method: "POST", headers: { Authorization: `Bearer ${former}` } });
		const { token } = await response.json();
		if (!token) return;
		state.token = token;
		save(TOKEN_KEY, token);
	} catch { /* kept until the next day it is asked */ }
});

// Signing out revokes the token on the hub too, so that a copy of it left elsewhere opens nothing
export async function signOut() {
	try { await api("/api/token", { method: "DELETE" }); } catch { /* forgotten here all the same */ }
	forgetMaps();
	forgetLetters();
	forget();
}

// A page that speaks another version than the hub reloads to get the hub's own, once the composer is empty, no title is
// being edited, nothing is being dictated or recorded and no call goes on, so that nothing typed or said is lost
export function reloadIfIdle() {
	const editing = /** @type {HTMLTextAreaElement} */ ($("text")).value.trim() || state.attachments.length || document.querySelector(".retitle");
	const busy = editing || state.calling || state.recording;
	if (state.outdated && !busy && !$("composer").classList.contains("dictating")) setTimeout(() => location.reload(), 500);
}

// The token is dropped, and the pairing dialog opens, saying why when the hub refused it
function forget(why = "") {
	save(TOKEN_KEY, "");
	save(LIMITS_KEY, "");
	state.limits = {};
	state.token = "";
	dropSocket();
	$("pairing-error").textContent = why;
	$("pairing-error").hidden = !why;
	/** @type {HTMLDialogElement} */
	const pairing = $("pairing");
	if (!pairing.open) pairing.showModal();
}

// What a failed call tells the user: the hub's own answer, or that it did not answer at all
export function reason(error) {
	return error instanceof TypeError ? t("hubDown") : hubText(error.message);
}
