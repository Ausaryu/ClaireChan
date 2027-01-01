// @ts-check

import { element } from "../dom.js";
import { api } from "../hub.js";

// The faces of the people of Discord: their initial, then their picture, which the PC fetches once the face is on the screen.
// The page itself never asks Discord for anything, which would tell it who reads

const AT_ONCE = 3;
/** How long a picture that did not come is waited for before each new try, as while the bot connects again */
const AGAIN_MS = [4_000, 20_000, 60_000, 300_000];
/** @type {Map<string, Promise<string>>} The address of each picture in this page, empty for someone Discord does not know */
const pictures = new Map();
/** @type {(() => void)[]} */
const waiting = [];
let running = 0;

const seen = new IntersectionObserver((entries) => {
	for (const { target, isIntersecting } of entries) {
		if (!isIntersecting) continue;
		seen.unobserve(target);
		show(/** @type {HTMLElement} */ (target));
	}
});

/**
 * @param {string} user
 * @param {string} name
 */
export function drawFace(user, name) {
	const face = element("span", "discord-face", [...name.trim()][0]?.toUpperCase() || "?");
	face.dataset.user = user;
	face.setAttribute("aria-hidden", "true");
	return face;
}

/**
 * Brings the pictures of the faces of a node, as each one comes on the screen
 * @param {HTMLElement} node
 */
export function watchFaces(node) {
	for (const face of node.querySelectorAll(".discord-face:not(:has(img))")) seen.observe(face);
}

/** @param {HTMLElement} face */
async function show(face) {
	const user = face.dataset.user;
	if (!pictures.has(user)) pictures.set(user, fetched(user));
	const address = await pictures.get(user);
	if (!address) return;
	const picture = element("img");
	picture.alt = "";
	picture.src = address;
	face.replaceChildren(picture);
}

/** @param {string} user */
async function fetched(user) {
	for (let tries = 0; ; tries++) {
		const { address, refused } = await asked(user);
		if (address || (refused && tries === AGAIN_MS.length)) return address;
		await new Promise((next) => setTimeout(next, AGAIN_MS[Math.min(tries, AGAIN_MS.length - 1)]));
	}
}

/** @param {string} user */
async function asked(user) {
	if (running >= AT_ONCE) await new Promise((next) => waiting.push(() => next(undefined)));
	running += 1;
	try {
		return { address: URL.createObjectURL(await (await api(`/api/discord/avatar?user=${user}`)).blob()), refused: false };
	} catch (failure) {
		return { address: "", refused: failure.status === 409 };
	} finally {
		running -= 1;
		waiting.shift()?.();
	}
}
