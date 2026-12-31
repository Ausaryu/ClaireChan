// @ts-check

import { state } from "../state.js";
import { $, element } from "../dom.js";
import { t } from "../i18n.js";
import { reason } from "../hub.js";
import { bot, choose, writes } from "./bot.js";

// What the user writes in the conversation being read, as the bot, with files

const FILES = 10;
const BYTES = 8 * 1024 * 1024;
/** @type {HTMLTextAreaElement} */
const TEXT = $("discord-text");
/** @type {HTMLInputElement} */
const PICKER = $("discord-files");
/** @type {Map<string, { text: string, files: File[] }>} What is being written in each conversation */
const drafts = new Map();
let shown = "";
let sending = false;

/** @param {(error?: string) => void} done what is told once a message left, or why it did not */
export function wireWrite(done) {
	const form = /** @type {HTMLFormElement} */ ($("discord-write"));
	form.onsubmit = async (event) => {
		event.preventDefault();
		const room = state.discord;
		const { text, files } = draft(room);
		if (sending || (!text.trim() && !files.length)) return;
		sending = true;
		arrange();
		try {
			await choose("send", { room, text, files: await Promise.all(files.map(encoded)) });
			drafts.delete(room);
			if (room === shown) TEXT.value = "";
			done();
		} catch (error) {
			done(reason(error));
		}
		sending = false;
		arrange();
	};
	TEXT.oninput = () => {
		draft(shown).text = TEXT.value;
		grow();
	};
	TEXT.onkeydown = (event) => {
		if (event.key !== "Enter" || event.shiftKey || event.isComposing || matchMedia("(pointer: coarse)").matches) return;
		event.preventDefault();
		form.requestSubmit();
	};
	TEXT.onpaste = (event) => {
		if (!event.clipboardData.files.length) return;
		event.preventDefault();
		join(event.clipboardData.files, done);
	};
	$("discord-join").onclick = () => PICKER.click();
	PICKER.onchange = () => {
		join(PICKER.files, done);
		PICKER.value = "";
	};
	const page = $("discord");
	page.addEventListener("dragover", (event) => { if (!$("discord-write").hidden) event.preventDefault(); });
	page.addEventListener("drop", (event) => {
		if ($("discord-write").hidden || !event.dataTransfer.files.length) return;
		event.preventDefault();
		join(event.dataTransfer.files, done);
	});
}

/** Shows what is being written in the conversation read, where the bot may write */
export function showWrite(reading) {
	const room = reading && writes() && !bot.readonly.includes(state.discord) ? state.discord : "";
	$("discord-write").hidden = !room;
	if (room !== shown) {
		shown = room;
		TEXT.value = room ? draft(room).text : "";
	}
	arrange();
}

function draft(room) {
	if (!drafts.has(room)) drafts.set(room, { text: "", files: [] });
	return drafts.get(room);
}

function arrange() {
	if (!shown) return;
	TEXT.placeholder = t("discordWrite");
	TEXT.disabled = sending;
	$("discord-joined").replaceChildren(...draft(shown).files.map((file) => {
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
	TEXT.style.height = "auto";
	TEXT.style.height = `${Math.min(TEXT.scrollHeight, 180)}px`;
}

function join(files, done) {
	const now = draft(shown);
	const wanted = [...now.files, ...files];
	if (wanted.length > FILES || wanted.reduce((sum, { size }) => sum + size, 0) > BYTES) done(t("discordFilesMost"));
	else now.files = wanted;
	arrange();
}

/** @param {File} file */
const encoded = (file) => new Promise((resolve, reject) => {
	const reader = new FileReader();
	reader.onload = () => resolve({ name: file.name, data: String(reader.result).split(",")[1] || "" });
	reader.onerror = () => reject(reader.error);
	reader.readAsDataURL(file);
});
