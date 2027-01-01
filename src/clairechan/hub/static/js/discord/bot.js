// @ts-check

import { api } from "../hub.js";
import { state } from "../state.js";

// What the hub tells of the user's bot beside its messages: where it runs, who may talk to Claire, and what is given to her

/** @typedef {{ id: string, name: string, username: string, nickname: string, note: string, allowed: boolean, blocked: boolean, kept: boolean, bot: boolean, room: string }} Known */
/** @typedef {{ person: Known, messages: import("./message.js").Message[] }} Request */
/**
 * @typedef {{
 *   where: "pc" | "server", me: string, online: boolean, trouble: string, allowlist: boolean, guarded: boolean,
 *   people: Known[], requests: Request[], plugs: Record<string, boolean>, links: Record<string, string>, unread: Record<string, number>, readonly: string[],
 * }} Bot
 */

/** @type {Bot | null} */
export let bot = null;

export async function readBot() {
	bot = await (await api("/api/discord/state")).json();
}

/** @param {Record<string, string>} links the conversation each Discord conversation is given to */
export function setLinks(links) {
	bot.links = links;
}

/** Whether the bot can be asked: on the server the hub holds it, else the PC must be there */
export const reachable = () => bot?.where === "server" || state.runners.includes("pc");

/** Whether the page writes on Discord, which only the bot of the server lets it */
export const writes = () => Boolean(bot?.where === "server" && bot.online);

/**
 * @param {string} type
 * @param {Record<string, unknown>} fields
 * @returns {Promise<{ room: string, conversation: string }>}
 */
export async function choose(type, fields = {}) {
	const body = JSON.stringify({ choice: { type, ...fields } });
	const done = await (await api("/api/discord/choice", { method: "POST", headers: { "Content-Type": "application/json" }, body })).json();
	await readBot();
	return done;
}
