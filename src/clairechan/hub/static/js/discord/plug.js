// @ts-check

import { state } from "../state.js";
import { $, element } from "../dom.js";
import { t } from "../i18n.js";
import { reason } from "../hub.js";
import { confirmAction } from "../dialog.js";
import { open as openConversation } from "../conversations.js";
import { bot, choose } from "./bot.js";
import { NEW, pickConversation } from "./pick.js";

// What ties the conversation being read to Claire: the conversation that takes what is said there, and who may talk to her there

/** @typedef {import("./rooms.js").Room} Room */

/**
 * @param {Room | undefined} room
 * @param {(error?: string) => void} done
 */
export function showPlug(room, done) {
	const bar = $("discord-plug");
	const shown = Boolean(room && bot?.where === "server");
	bar.hidden = !shown;
	if (!shown) {
		bar.replaceChildren();
		return;
	}
	const channel = Boolean(room.server);
	const plugged = room.id in bot.plugs || room.parent in bot.plugs;
	const link = bot.links[room.id] || "";
	const known = state.conversations.has(link);
	/** @type {HTMLElement[]} */
	const buttons = [];
	if (known) buttons.push(action("discordSeeTalk", () => openConversation(link)));
	else {
		buttons.push(action("discordEntrust", async () => {
			// Each post of a forum already gets a new one of its own
			let picked = await pickConversation(room.kind !== "forum");
			if (!picked) return;
			if (picked !== NEW) await choose("attach", { room: room.id, conversation: picked });
			else {
				picked = (await choose("entrust", { room: room.id })).conversation;
				if (channel) await choose("plug", { room: room.id });
			}
			openConversation(picked);
		}));
	}
	if (channel && !plugged) buttons.push(action("discordPlug", () => plug({})));
	if (room.id in bot.plugs) {
		if (bot.allowlist) {
			const everyone = bot.plugs[room.id];
			buttons.push(action(everyone ? "discordHearsAll" : "discordHearsListed", async () => {
				if (everyone || await confirmAction(t("discordHearAllAsk"))) await plug({ everyone: !everyone });
			}));
		}
		buttons.push(action("discordUnplug", () => plug({ on: false })));
	} else if (known && !channel) buttons.push(action("discordUnplug", () => plug({ on: false })));
	bar.replaceChildren(element("span", "", t(channel ? (plugged ? "discordPlugged" : "discordUnplugged") : known ? "discordGiven" : "discordNotGiven")), ...buttons);

	const plug = (/** @type {Record<string, unknown>} */ fields) => choose("plug", { room: room.id, ...fields });

	/**
	 * @param {string} word
	 * @param {() => unknown} act
	 */
	function action(word, act) {
		const button = /** @type {HTMLButtonElement} */ (element("button", "live-action", t(word)));
		button.type = "button";
		button.onclick = async () => {
			button.disabled = true;
			try {
				await act();
				done();
			} catch (error) {
				done(reason(error));
			}
			button.disabled = false;
		};
		return button;
	}
}
