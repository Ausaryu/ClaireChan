// @ts-check

import { element } from "../dom.js";
import { t } from "../i18n.js";
import { reason } from "../hub.js";
import { bot, choose, writes } from "./bot.js";

// What the user writes in a conversation being read, as the bot, with files: on the Discord page, and beside a conversation of Claire

const FILES = 10;
const BYTES = 8 * 1024 * 1024;
/** @type {Map<string, { text: string, files: File[] }>} What is being written in each conversation */
const drafts = new Map();

/**
 * Has a form write in the conversation it is given
 * @param {HTMLFormElement} form
 * @param {HTMLElement} zone where files may be dropped
 * @param {(error?: string) => void} done what is told once a message left, or why it did not
 * @returns {(room: string) => void} what gives it a conversation, or hides it without one or where the bot may not write
 */
export function writer(form, zone, done) {
	const field = form.querySelector("textarea");
	const picker = /** @type {HTMLInputElement} */ (form.querySelector("input[type=file]"));
	let shown = "";
	let sending = false;

	form.onsubmit = async (event) => {
		event.preventDefault();
		const room = shown;
		const { text, files } = draft(room);
		if (sending || (!text.trim() && !files.length)) return;
		sending = true;
		arrange();
		try {
			await choose("send", { room, text, files: await Promise.all(files.map(encoded)) });
			drafts.delete(room);
			if (room === shown) field.value = "";
			done();
		} catch (error) {
			done(reason(error));
		}
		sending = false;
		arrange();
	};
	field.oninput = () => {
		draft(shown).text = field.value;
		grow();
	};
	field.onkeydown = (event) => {
		if (event.key !== "Enter" || event.shiftKey || event.isComposing || matchMedia("(pointer: coarse)").matches) return;
		event.preventDefault();
		form.requestSubmit();
	};
	field.onpaste = (event) => {
		if (!event.clipboardData.files.length) return;
		event.preventDefault();
		join(event.clipboardData.files);
	};
	/** @type {HTMLElement} */ (form.querySelector(".discord-join")).onclick = () => picker.click();
	picker.onchange = () => {
		join(picker.files);
		picker.value = "";
	};
	zone.addEventListener("dragover", (event) => { if (!form.hidden) event.preventDefault(); });
	zone.addEventListener("drop", (event) => {
		if (form.hidden || !event.dataTransfer.files.length) return;
		event.preventDefault();
		join(event.dataTransfer.files);
	});

	function arrange() {
		if (!shown) return;
		field.placeholder = t("discordWrite");
		field.disabled = sending;
		form.querySelector(".discord-joined").replaceChildren(...draft(shown).files.map((file) => {
			const button = element("button", "live-action", `${file.name} \u00d7`);
			button.setAttribute("type", "button");
			button.title = t("discordUnjoin");
			button.onclick = () => {
				const now = draft(shown);
				now.files = now.files.filter((each) => each !== file);
				arrange();
			};
			return button;
		}));
		grow();
	}

	function grow() {
		// Where the browser does it, it also follows the width of the panel as it opens
		if (CSS.supports("field-sizing", "content")) return;
		field.style.height = "auto";
		if (field.value) field.style.height = `${Math.min(field.scrollHeight, 180)}px`;
	}

	/** @param {FileList} files */
	function join(files) {
		const now = draft(shown);
		const wanted = [...now.files, ...files];
		if (wanted.length > FILES || wanted.reduce((sum, { size }) => sum + size, 0) > BYTES) done(t("discordFilesMost"));
		else now.files = wanted;
		arrange();
	}

	return (wanted) => {
		const room = wanted && writes() && !bot.readonly.includes(wanted) ? wanted : "";
		form.hidden = !room;
		if (room !== shown) {
			shown = room;
			field.value = room ? draft(room).text : "";
		}
		arrange();
	};
}

/** @param {string} room */
function draft(room) {
	if (!drafts.has(room)) drafts.set(room, { text: "", files: [] });
	return drafts.get(room);
}

/** @param {File} file */
const encoded = (file) => new Promise((resolve, reject) => {
	const reader = new FileReader();
	reader.onload = () => resolve({ name: file.name, data: String(reader.result).split(",")[1] || "" });
	reader.onerror = () => reject(reader.error);
	reader.readAsDataURL(file);
});
