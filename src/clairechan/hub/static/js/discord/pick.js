// @ts-check

import { state } from "../state.js";
import { element } from "../dom.js";
import { moment, t } from "../i18n.js";
import { svgIcon } from "../machines.js";
import { isVoice, newest, title } from "../conversations.js";

// Has the user pick which conversation of Claire takes one of Discord: a new one, or one they already have

const MOST = 50;
/** What stands for a new conversation, which has no id yet */
export const NEW = "new";

/**
 * @param {boolean} fresh whether a new one may be picked
 * @returns {Promise<string>} its id, or `NEW`, empty when they pick none
 */
export function pickConversation(fresh) {
	const dialog = element("dialog", "question-dialog discord-pick");
	const field = element("input");
	const list = element("div", "discord-pick-list");
	const close = element("button", "", t("cancel"));
	dialog.ariaLabel = t("discordEntrust");
	field.type = "search";
	field.placeholder = t("discordPickTalk");
	field.setAttribute("aria-label", t("discordPickTalk"));
	close.type = "button";
	close.onclick = () => dialog.close();
	const mine = [...state.conversations.values()].filter((each) => !each.child && !each.post && !isVoice(each.id)).sort(newest);
	const draw = () => {
		const typed = field.value.trim().toLowerCase();
		const shown = mine.filter((each) => title(each).toLowerCase().includes(typed)).slice(0, MOST);
		list.replaceChildren(...shown.map((each) => {
			const row = element("button", "discord-pick-row");
			row.type = "button";
			row.append(element("span", "", title(each)), element("small", "", moment(each.updated)));
			row.onclick = () => dialog.close(each.id);
			return row;
		}));
		if (!shown.length) list.append(element("p", "live-note", t("discordNothing")));
	};
	field.oninput = draw;
	draw();
	dialog.append(element("p", "", t("discordAttachAsk")));
	if (fresh) {
		const add = element("button", "discord-pick-row discord-pick-new");
		add.type = "button";
		add.append(svgIcon("M12 5v14M5 12h14"), element("span", "", t("discordNewTalk")));
		add.onclick = () => dialog.close(NEW);
		dialog.append(add);
	}
	dialog.append(element("h3", "", t("discordOldTalk")), field, list, close);
	document.body.append(dialog);
	dialog.showModal();
	return new Promise((resolve) => {
		dialog.onclose = () => {
			dialog.remove();
			resolve(dialog.returnValue);
		};
	});
}
