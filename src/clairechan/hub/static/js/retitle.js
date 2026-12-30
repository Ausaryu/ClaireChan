// @ts-check

import { state } from "./state.js";
import { $, element } from "./dom.js";
import { t } from "./i18n.js";
import { reloadIfIdle, send } from "./hub.js";
import { renderBar, renderList, title } from "./conversations.js";
import { notice } from "./thread.js";

// The title of a conversation edited where it stands, after a double click on it in the header or on a row of the lists

const DOUBLE_CLICK_MS = 500;

/** @type {{id: string, finish: (kept: boolean) => void} | null} */
let editing = null;
let clicked = { id: "", at: 0 };

/** Whether the list `node` holds the title being edited, which drawing it again would take away. */
export const editedIn = (/** @type {HTMLElement} */ node) => Boolean(node.querySelector(".retitle"));

/** Keeps what was typed, once another conversation than the edited one is shown. */
export function leaveTitle(id) {
	if (editing && editing.id !== id) editing.finish(true);
}

/** Whether this click on a row is the second of a double one, which no `dblclick` tells: the first drew the row again. */
export function secondClick(id, /** @type {MouseEvent} */ event) {
	// A key pressed on the row clicks it too, with no detail
	const second = event.detail > 0 && clicked.id === id && event.timeStamp - clicked.at < DOUBLE_CLICK_MS;
	clicked = { id: event.detail > 0 && !second ? id : "", at: event.timeStamp };
	return second;
}

export function editHeader() {
	const conversation = state.conversations.get(state.current);
	if (!conversation) return;
	const shown = $("title");
	edit(conversation, (field) => {
		shown.hidden = true;
		shown.after(field);
		return () => {
			field.remove();
			shown.hidden = false;
		};
	});
}

export function editRow(conversation, /** @type {HTMLElement} */ item) {
	edit(conversation, (field) => {
		// Not a button any more, inside which a field takes neither the clicks nor the spaces in every browser
		const row = element("div", item.className);
		row.append(...item.cloneNode(true).childNodes);
		row.querySelector(".label").replaceWith(field);
		item.replaceWith(row);
		return () => {
			item.querySelector(".label").textContent = title(state.conversations.get(conversation.id));
			row.replaceWith(item);
		};
	});
}

/** @param {(field: HTMLInputElement) => () => void} place Puts the field in the place of the title, and returns what puts the title back */
function edit(conversation, place) {
	leaveTitle("");
	const { id } = conversation;
	const field = element("input", "retitle");
	field.value = conversation.title;
	field.placeholder = t("newConversation");
	field.ariaLabel = t("renamePrompt");
	field.autocomplete = "off";
	let pressed = false;
	const press = (/** @type {PointerEvent} */ event) => { pressed = event.target !== field; };
	// After the click this press makes, whose target the lists drawn again would take away
	const release = () => { if (pressed) setTimeout(() => finish(true)); };
	const finish = (/** @type {boolean} */ kept) => {
		if (editing?.finish !== finish) return;
		editing = null;
		document.removeEventListener("pointerdown", press, true);
		document.removeEventListener("pointerup", release, true);
		document.removeEventListener("pointercancel", release, true);
		const name = field.value.trim();
		const current = state.conversations.get(id);
		if (kept && name && current && name !== current.title) {
			if (send({ kind: "rename", conversation: id, title: name })) current.title = name;
			else notice(t("noConnection"));
		}
		putBack();
		renderList();
		renderBar();
		reloadIfIdle();
	};
	const putBack = place(field);
	editing = { id, finish };
	document.addEventListener("pointerdown", press, true);
	document.addEventListener("pointerup", release, true);
	document.addEventListener("pointercancel", release, true);
	field.onblur = () => { if (!pressed) finish(true); };
	field.onkeydown = (event) => {
		event.stopPropagation();
		if (event.isComposing || !["Enter", "Escape"].includes(event.key)) return;
		event.preventDefault();
		finish(event.key === "Enter");
	};
	field.focus();
	field.select();
}
