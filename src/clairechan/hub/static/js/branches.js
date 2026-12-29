// @ts-check
// Fork and Rewind from a message you sent, and the note each leaves in the thread

import { state } from "./state.js";
import { element } from "./dom.js";
import { t } from "./i18n.js";
import { api, reason } from "./hub.js";
import { notice } from "./thread.js";
import { open, title } from "./conversations.js";
import { takeBack } from "./message-menu.js";

const FILE_ACTIONS = { restore: "fileRestore", create: "fileCreate", delete: "fileDelete", kept: "fileKept" };

/**
 * A dialog that shows what the conversation's machine is doing, which takes seconds, until it is closed
 * @param {string} doing
 */
function working(doing) {
	const dialog = element("dialog", "question-dialog");
	dialog.ariaLabel = doing;
	dialog.append(element("p", "", doing));
	dialog.onclose = () => dialog.remove();
	document.body.append(dialog);
	dialog.showModal();
	return dialog;
}

/**
 * @param {string} conversation
 * @param {"fork" | "rewind"} action
 * @param {Record<string, string | number | boolean>} query
 * @param {string} [method]
 */
async function ask(conversation, action, query, method = "GET") {
	const search = new URLSearchParams(Object.entries(query).map(([key, value]) => [key, String(value)]));
	return (await api(`/api/conversations/${conversation}/${action}?${search}`, { method })).json();
}

/** @param {import("./message-menu.js").Sent} sent */
export async function fork(sent) {
	const id = state.current;
	const dialog = working(t("forking"));
	try {
		const query = { event: sent.id, title: t("forkTitle", title(state.conversations.get(id))) };
		const made = await ask(id, "fork", query, "POST");
		state.conversations.set(made.id, made);
		await open(made.id);
		await takeBack(sent.text || "", sent.images || []);
	} catch (error) {
		notice(reason(error));
	} finally {
		dialog.close();
	}
}

/** @param {import("./message-menu.js").Sent} sent */
export async function rewind(sent) {
	const id = state.current;
	const dialog = working(t("rewindReading"));
	try {
		const found = await ask(id, "rewind", { event: sent.id });
		// Closed meanwhile, the user changed their mind
		if (!dialog.open) return;
		const kept = t("beforeRewind", title(state.conversations.get(id)));
		const files = await choose(dialog, found, kept);
		if (files === null) return;
		const rewinding = working(t("rewinding"));
		try {
			await ask(id, "rewind", { event: sent.id, title: kept, files }, "POST");
			// The message goes back to the box of its own conversation, even when another one was opened meanwhile
			await open(id);
			await takeBack(sent.text || "", sent.images || []);
		} finally {
			rewinding.close();
		}
	} catch (error) {
		dialog.close();
		notice(reason(error));
	}
}

/**
 * What the rewind would do, shown with its choices: whether the files go back too, null to leave everything as it is
 * @param {HTMLDialogElement} dialog
 * @param {{exact: boolean, files: {path: string, action: keyof typeof FILE_ACTIONS}[]}} found
 * @param {string} kept The title the whole conversation is kept under
 * @returns {Promise<boolean | null>}
 */
function choose(dialog, found, kept) {
	dialog.ariaLabel = t("rewindHere");
	dialog.replaceChildren(element("p", "", t("rewindAsk", kept)));
	if (!found.exact) dialog.append(element("p", "", t("rewindAsText")));
	const list = element("ul", "rewind-files");
	list.append(...found.files.map((file) => element("li", "", `${file.path}: ${t(FILE_ACTIONS[file.action])}`)));
	const restorable = found.files.some((file) => file.action !== "kept");
	dialog.append(list, element("p", "hint", t(restorable ? "rewindNotCommands" : "rewindNoFiles")));

	return new Promise((resolve) => {
		/** @type {boolean | null} */
		let chosen = null;
		const option = (label, files) => {
			const button = element("button", "", t(label));
			button.type = "button";
			button.onclick = () => {
				chosen = files;
				dialog.close();
			};
			return button;
		};
		const buttons = element("div");
		buttons.append(option("cancel", null), option("restoreConversation", false));
		if (restorable) buttons.append(option("restoreBoth", true));
		dialog.append(buttons);
		dialog.onclose = () => {
			dialog.remove();
			resolve(chosen);
		};
	});
}

/** @param {{from: string, title: string, rewound: boolean, backup?: string}} event */
export function branchedNote(event) {
	const node = element("div", "moved", `${t(event.rewound ? "rewoundNote" : "forkedNote")} `);
	const source = element("button", "note-link", event.title);
	source.type = "button";
	source.onclick = () => open(event.from);
	node.append(state.conversations.has(event.from) ? source : event.title);
	if (event.backup) node.append(element("div", "", t("filesBackedUp", event.backup)));
	return node;
}
