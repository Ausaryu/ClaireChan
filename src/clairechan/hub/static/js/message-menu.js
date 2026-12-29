// @ts-check

import { addText, element } from "./dom.js";
import { t } from "./i18n.js";
import { api } from "./hub.js";
import { attach, shrink } from "./attachments.js";
import { prompt } from "./conversations.js";
import { notice } from "./thread.js";
import { svgIcon } from "./machines.js";
import { fork, rewind } from "./branches.js";

// The menu of a message you sent: copy it, send it again, take it back into the composer, fork or rewind from it.
// A right click opens it at the pointer, as does the button that shows under the mouse, and a finger held still as a sheet

/** @typedef {{id: number, text?: string, images?: string[]}} Sent The event of a message in the history */

// The pictures of a sent message as the hub named them, read back
const picturesOf = (names) => Promise.all(names.map(async (name) => (await api(`/api/images/${encodeURIComponent(name)}`)).blob()));

async function sendAgain(text, names) {
	const pictures = await Promise.all((await picturesOf(names)).map(shrink));
	prompt(text, pictures.map(({ type, data }) => ({ type, data })));
}

export async function takeBack(text, names) {
	addText(text);
	attach(await picturesOf(names));
}

/**
 * Opens the menu of the message on `node` by a right click, by its button or by a finger held still, timed here as Safari
 * tells no long press. A right click on a link, a picture or selected text keeps the menu of the browser
 * @param {HTMLElement} node
 * @param {Sent} sent
 */
export function wireMessageMenu(node, sent) {
	const more = element("button", "message-more");
	more.type = "button";
	more.ariaLabel = more.title = t("messageOptions");
	more.ariaHasPopup = "menu";
	more.append(svgIcon("M5 12h.01M12 12h.01M19 12h.01"));
	more.onclick = (event) => {
		const { right, bottom } = more.getBoundingClientRect();
		openMenu(sent, { x: right, y: bottom, byKey: !event.detail });
	};
	node.prepend(more);

	let timer = 0;
	let from = { clientX: 0, clientY: 0 };
	const drop = () => clearTimeout(timer);
	node.addEventListener("touchstart", (event) => {
		drop();
		from = event.touches[0];
		if (event.touches.length === 1) timer = window.setTimeout(openMenu, 500, sent);
	}, { passive: true });
	node.addEventListener("touchmove", ({ touches: [{ clientX, clientY }] }) => {
		if (Math.hypot(clientX - from.clientX, clientY - from.clientY) > 10) drop();
	}, { passive: true });
	node.addEventListener("touchend", drop);
	node.addEventListener("touchcancel", drop);

	node.oncontextmenu = (event) => {
		// The long press of a finger opens the sheet itself
		if (/** @type {PointerEvent} */ (event).pointerType === "touch") return false;
		const target = /** @type {Element} */ (event.target);
		const selection = window.getSelection();
		if (target.closest("a, img, video") || (!selection.isCollapsed && selection.containsNode(target, true))) return true;
		openMenu(sent, { x: event.clientX, y: event.clientY, byKey: !event.button });
		return false;
	};
}

/**
 * @param {Sent} sent
 * @param {{x: number, y: number, byKey: boolean}} [at] Where the menu opens for a mouse or a key, a sheet at the bottom without it
 */
function openMenu(sent, at) {
	const sheet = element("dialog", at ? "sheet at-pointer" : "sheet");
	sheet.tabIndex = -1;
	const choice = (label, act) => {
		const row = element("button", "menu-item", label);
		row.type = "button";
		row.onclick = async () => {
			sheet.close();
			try {
				await act();
			} catch {
				notice(t("noConnection"));
			}
		};
		return row;
	};
	const text = sent.text || "";
	const names = sent.images || [];
	sheet.append(
		choice(t("copy"), () => navigator.clipboard.writeText(text)),
		choice(t("sendAgain"), () => sendAgain(text, names)),
		choice(t("takeBack"), () => takeBack(text, names)),
		choice(t("forkHere"), () => fork(sent)),
		choice(t("rewindHere"), () => rewind(sent)),
	);
	sheet.onclose = () => sheet.remove();
	document.body.append(sheet);
	sheet.showModal();
	if (!at) return;
	// A click beside it closes a menu, unlike a sheet, which a finger lifting from the press must not close
	sheet.onclick = (event) => event.target === sheet && sheet.close();
	// The first choice shows its focus ring to whoever came by the keys alone
	if (!at.byKey) sheet.focus();
	// Inside the window, however close to its edge it was asked
	sheet.style.left = `${Math.max(8, Math.min(at.x, window.innerWidth - sheet.offsetWidth - 8))}px`;
	sheet.style.top = `${Math.max(8, Math.min(at.y, window.innerHeight - sheet.offsetHeight - 8))}px`;
}
