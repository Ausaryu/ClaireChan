// @ts-check

import { state, unfolded } from "./state.js";
import { $, element } from "./dom.js";
import { confirmAction } from "./dialog.js";
import { wireMessageMenu } from "./message-menu.js";
import { branchedNote } from "./branches.js";
import { faceImage, hubText, moment, stamp, t } from "./i18n.js";
import { send } from "./hub.js";
import { FOREIGN, copyButton, foreign, rich } from "./markdown.js";
import { steps } from "./steps.js";
import { backgroundButton, isResting, opening, progress } from "./progress.js";
import { renderAsk } from "./asks.js";
import { dataUrl, fileButtons, picture } from "./attachments.js";
import { unsettled, withdraw } from "./outbox.js";
import { machineCards, machineName } from "./machines.js";
import { markWaiting } from "./waiting.js";
import { earlier, isBusy, isChild, prompt, title } from "./conversations.js";
import { duration } from "./call.js";
import { ending, writingNode } from "./writing.js";
import { drawCall } from "./discord/posts.js";

// What the turn never tells while a permission request waits. A tool call proves nothing: Claude runs some side by side.
// A text proves something only after a tool's result: the one written just before a request can be told after it
const SETTLES = new Set(["reply", "failed", "died", "prompt", "cleared", "moved"]);

// What a call leaves in the history, which may fall in the middle of a turn and is no part of it
const CALLED = new Set(["user_voice", "her_voice", "call_ended"]);

// A following event can change the last message (reply or child brief), extend the last group of tools or settle a request.
let tail;
export function renderThread(append = false) {
	const thread = $("thread");
	const history = state.current ? state.events.get(state.current) || [] : [];
	const last = history.at(-1);
	const resume = append && tail?.history === history && (last.kind !== "result" || tail.tools?.has(last.use));
	const start = resume ? tail.start : 0;
	const kept = resume ? tail.kept : 0;
	const events = history.slice(start);
	tail = null;
	const after = [...(state.queues[state.current] || []).map(queued), ...unsettled(state.current).map(unsent)];
	if (!events.length && !after.length && !isBusy(state.current)) {
		const empty = element("div", "empty");
		const face = faceImage("face");
		const waiting = state.loaded.has(state.current) ? t("noMessages") : t("loading");
		if (state.unreachable.has(state.current)) empty.append(face, element("div", "alert", t("loadFailed", state.unreachable.get(state.current))));
		else empty.append(face, element("div", "", state.current ? waiting : t("whatAbout")));
		if (state.missing && !state.current) empty.append(element("div", "alert", t("conversationGone")));
		if (!state.current) empty.append(machineCards());
		thread.replaceChildren(empty);
		return;
	}
	const nodes = [];
	if (!kept && state.earlier.has(state.current) && history.length) {
		const more = element("button", "earlier", t("earlier"));
		more.onclick = async () => {
			more.disabled = true;
			await earlier();
			more.disabled = false;
		};
		nodes.push(more);
	}
	const results = new Map(events.filter((event) => event.kind === "result").map((event) => [event.use, event]));
	const expired = new Set(events.filter((event) => event.kind === "expired").map((event) => event.request));
	const brief = isChild(state.current) && !state.earlier.has(state.current) && history.find((event) => event.kind === "prompt");
	const said = events.findLastIndex((event) => event.kind === "said");
	const settled = events.findLastIndex((event, index) => SETTLES.has(event.kind) || (event.kind === "result" && index < said));
	const closed = new Set(events.filter((event) => ["answered", "expired"].includes(event.kind)).map((event) => event.request));
	// A sister session goes on while one of its agents waits: only its machine knows that a request is settled
	const child = state.conversations.get(state.current)?.child;
	const open = child ? () => child === "running" : (index) => index > settled;
	const waiting = events.filter((event, index) => event.kind === "asked" && open(index) && !closed.has(event.request));
	const unrolled = ending();
	let tools = [];
	// Once a message that still unrolls is met, the next render starts from it, as it then shows whole
	let held = false;
	events.forEach((event, index) => {
		if (["tool", "thought"].includes(event.kind)) {
			tools.push(event);
			return;
		}
		if (["result", "answered"].includes(event.kind)) return;
		if (tools.length) nodes.push(steps(tools, results, false));
		tools = [];
		const called = CALLED.has(event.kind);
		if (!called && !held && (!waiting.length || event === waiting[0])) tail = { history, start: start + index, kept: kept + nodes.length };
		if (event === unrolled) {
			held = true;
			nodes.push(writingNode());
			return;
		}
		// Read in the transcript, a reasoning may be told after the text it came before
		const next = events.slice(index + 1).find((each) => each.kind !== "thought" && !CALLED.has(each.kind));
		const node = event.kind === "asked"
			? renderAsk(event, waiting.includes(event), expired.has(event.request))
			: called ? renderCalled(event) : renderEvent(event, next, brief);
		if (node && event.kind !== "asked") node.append(stamp(event.at));
		if (node) {
			if (event.id) node.dataset.event = String(event.id);
			nodes.push(node);
		}
	});
	if (tools.length) {
		// The reply that follows a reasoning may still take the place of the text before it
		const mayChange = tail && tools.every((step) => step.kind === "thought");
		if (!waiting.length && !held && !mayChange) tail = {
			history, start: start + events.indexOf(tools[0]), kept: kept + nodes.length,
			tools: new Set(tools.map((tool) => tool.use)),
		};
		nodes.push(steps(tools, results, isBusy(state.current)));
	}
	const writing = unrolled ? null : writingNode();
	if (writing) nodes.push(writing);
	if (state.conversations.get(state.current)?.child === "failed") nodes.push(element("div", "alert", t("childFailedNote")));
	if (isBusy(state.current) || opening(state.current) || isResting(state.current)) {
		const typing = element("div", "typing");
		typing.append(element("span"), element("span"), element("span"), progress(state.current), backgroundButton(state.current));
		nodes.push(typing);
	}
	nodes.push(...after);
	// Built again at every render, so that it goes as soon as a message follows the clear
	const boundary = history.findLast((event) => ["cleared", "prompt", "moved"].includes(event.kind));
	if (boundary?.kind === "cleared" && boundary.session !== undefined) nodes.push(undoClear(state.current));
	if (state.late.has(state.current) && !state.keptWaiting.has(state.current)) nodes.push(lateCard(state.current));
	const stick = state.stick || history.length < 3;
	const active = /** @type {HTMLElement | null} */ (document.activeElement);
	const focused = active?.dataset?.keep && active;
	if (kept) {
		while (thread.childElementCount > kept) thread.lastElementChild.remove();
		thread.append(...nodes);
	} else thread.replaceChildren(...nodes);
	markWaiting();
	if (focused) keepTyping(thread, focused);
	if (stick) toBottom();
}

// The field of a card of questions the user was typing into, built again by a render, takes back the focus and the caret,
// so that the phone's keyboard stays open
function keepTyping(thread, before) {
	const fields = /** @type {NodeListOf<HTMLInputElement>} */ (thread.querySelectorAll("input[data-keep]"));
	const field = [...fields].find((each) => each.dataset.keep === before.dataset.keep);
	if (!field || field.disabled || !field.closest(".picked")) return;
	field.focus({ preventScroll: true });
	field.setSelectionRange(before.selectionStart, before.selectionEnd);
}

function renderCalled(event) {
	if (event.kind === "call_ended") return element("div", "moved", t("callEnded", duration(event.seconds)));
	const mine = event.kind === "user_voice";
	const node = element("div", `msg spoken ${mine ? "mine" : "hers"}`, event.text);
	node.dataset.by = t(mine ? "youInCall" : "sheInCall");
	return node;
}

function renderEvent(event, next, brief) {
	switch (event.kind) {
		case "prompt": {
			if (event.origin === "discord") return drawCall(event.text || "");
			if (event.origin) return written(event);
			if (FOREIGN.test(event.text || "")) return foreign(event.text);
			if (isChild(state.current)) return childPrompt(event, event === brief);
			const node = element("div", "msg mine");
			if (event.images?.length) node.append(pictureRow(event.images));
			const text = event.text || "";
			wireMessageMenu(node, event);
			if (event.heard) {
				const heard = element("div", "heard");
				heard.append(element("div", "version", t("heardAs")), element("div", "", event.heard));
				node.append(heard, element("div", "version corrected-as", t("correctedAs")));
			}
			node.append(rich(element("div", "fold"), text));
			if (text.length > 720 || text.split("\n").length > 12) node.append(foldButton(node, event));
			if (event.heard) node.append(heardMark(node, event));
			return node;
		}
		case "said": {
			// The last text of a turn comes again as its reply, whole, where its lines may reach the PC's hooks out of order
			if (next?.kind === "reply" && next.text?.includes(event.text.split("\n", 1)[0])) return null;
			const node = rich(element("div", "msg interim"), event.text);
			node.append(...fileButtons(state.current, event.text));
			return node;
		}
		case "reply": {
			// A turn may end without a word
			if (!event.text) return null;
			const text = hubText(event.text);
			const node = rich(element("div", "msg hers"), text);
			node.append(...fileButtons(state.current, text), copyButton(() => text));
			return node;
		}
		case "failed": {
			// Only the last turn may still be waiting for its limit to reset
			if (event.retry_at && !next && !isBusy(state.current)) return limitCard(event.retry_at);
			const alert = element("div", "alert", t("failed", hubText(event.text)));
			if (event.retry_at || /rate[_ ]limit|usage limit|quota|hit your [\w -]*limit/i.test(event.text)) alert.append(" ", providerButton("info", "chooseProvider"));
			return alert;
		}
		case "died":
			return element("div", "alert", t("died"));
		case "moved":
			return movedNote(event);
		case "sister":
			return element("div", "moved", t("madeSister"));
		case "cleared":
			return element("div", "cleared", t("cleared"));
		case "branched":
			return branchedNote(event);
		default:
			return null;
	}
}

function undoClear(id) {
	const button = element("button", "earlier", t("undoClear"));
	button.classList.add("undo-clear");
	button.type = "button";
	button.onclick = () => send({ kind: "unclear", conversation: id }) || notice(t("noConnection"));
	return button;
}

// The turn a plan's limit ended: the conversation may go on by itself once it resets, try again now or change provider
function limitCard(retryAt) {
	const id = state.current;
	const resumeAt = state.conversations.get(id)?.resume_at;
	const card = element("div", "ask late");
	const when = resumeAt ? t("resumingAt", moment(resumeAt)) : t("limitResetsAt", moment(retryAt));
	card.append(element("div", "what", t("limitReached")), element("div", "subtitle", when));
	const toggle = element("label", "toggle");
	const box = element("input");
	box.type = "checkbox";
	box.checked = Boolean(resumeAt);
	box.onchange = () => send({ kind: "resume", conversation: id, at: box.checked ? retryAt : 0 }) || notice(t("noConnection"));
	toggle.append(element("span", "", t("autoContinue")), box);
	const retry = element("button", "yes", t("tryAgain"));
	retry.type = "button";
	retry.onclick = () => prompt("Continue.", []);
	const buttons = element("div", "buttons");
	buttons.append(retry, providerButton("no", "otherModel"));
	// Past the reset, there is nothing left to wait for
	card.append(...(retryAt * 1000 > Date.now() ? [toggle] : []), buttons);
	return card;
}

/**
 * @param {string} className
 * @param {"chooseProvider" | "otherModel"} label
 */
function providerButton(className, label) {
	const button = element("button", className, t(label));
	button.type = "button";
	button.onclick = () => /** @type {HTMLButtonElement | null} */ (document.querySelector("#where .model-button"))?.click();
	return button;
}

// A long prompt shows its first lines until the user unfolds it
function foldButton(node, event) {
	const key = `${state.current}:prompt:${event.at}`;
	const button = element("button", "unfold");
	button.type = "button";
	const show = () => {
		node.classList.toggle("folded", !unfolded.get(key));
		button.textContent = t(unfolded.get(key) ? "showLess" : "showMore");
	};
	button.onclick = () => {
		unfolded.set(key, !unfolded.get(key));
		show();
	};
	show();
	return button;
}

// Where a conversation went, whole from its copy or with its history only, and what did not follow it
function movedNote(event) {
	const lines = [t(event.whole ? "moved" : "movedHistory", machineName(event.from || ""), machineName(event.runner || ""))];
	if (event.folder) lines.push(t("movedFolder", event.folder));
	if (event.servers?.length) lines.push(t("movedServers", event.servers.join(", ")));
	return element("div", "moved", lines.join(" "));
}

// A spoken prompt Haiku corrected: under the mouse, its mark puts what was heard in place of the text,
// and a click or a tap shows both versions in the prompt until the next one
function heardMark(node, event) {
	const key = `${state.current}:heard:${event.at}`;
	const box = element("div", "heard-box");
	const button = element("button", "heard-mark", t("corrected"));
	button.type = "button";
	button.setAttribute("aria-label", `${t("corrected")}. ${t("heardAs")}: ${event.heard}`);
	// The bubble keeps at least its height and the thread scrolls by what a longer text moved the mark, so that it stays under the pointer
	const hear = (heard) => {
		const before = button.getBoundingClientRect().top;
		node.style.minHeight = heard ? `${node.offsetHeight}px` : "";
		node.classList.toggle("hearing", heard);
		$("thread").scrollTop += button.getBoundingClientRect().top - before;
	};
	const show = () => {
		node.classList.toggle("whisper", Boolean(unfolded.get(key)));
		button.setAttribute("aria-expanded", String(Boolean(unfolded.get(key))));
	};
	// A finger has no hover: only the mouse swaps the text, and not while both versions show
	button.onpointerenter = (pointer) => hear(pointer.pointerType === "mouse" && !unfolded.get(key));
	button.onpointerleave = () => hear(false);
	button.onclick = () => {
		hear(false);
		unfolded.set(key, !unfolded.get(key));
		show();
	};
	box.append(button);
	show();
	return box;
}

// A prompt the app wrote itself, such as the order to read a child session's report: neither the user's nor hers
function written(event) {
	const node = element("div", "msg written");
	const label = element("div", "from");
	const names = { app: "toldAgain", table: "table", made: "madeConversation", terminal: "shell", plugin: "fromPlugin" };
	label.append(faceImage(), element("span", "", t(names[event.origin] || "fromChild")));
	node.append(label);
	rich(node, event.text || "");
	if (event.origin === "terminal") foldPrinted(node, `${state.current}:printed:${event.at}`);
	return node;
}

/** The height the user gave what a command printed, by the key of its message */
const heights = new Map();
const LEAST_HEIGHT = 60;

// What a command run as root printed, folded until the user wants it: the text above it tells how the command ended
function foldPrinted(node, key) {
	const block = node.querySelector(".code");
	if (!block) return;
	const printed = element("details", "printed");
	const pre = block.querySelector("pre");
	const grip = element("div", "printed-grip");
	const size = (height) => pre.style.setProperty("--height", height);
	if (heights.has(key)) size(heights.get(key));
	printed.open = unfolded.get(key) ?? false;
	printed.ontoggle = () => {
		unfolded.set(key, printed.open);
		grip.hidden = !heights.has(key) && pre.scrollHeight <= pre.clientHeight;
	};
	grip.onpointerdown = (event) => {
		if (event.button !== 0 || !event.isPrimary) return;
		grip.setPointerCapture(event.pointerId);
		grip.onpointermove = (move) => size(`${Math.max(LEAST_HEIGHT, move.clientY - pre.getBoundingClientRect().top)}px`);
	};
	grip.onlostpointercapture = () => {
		grip.onpointermove = null;
		heights.set(key, `${pre.offsetHeight}px`);
	};
	block.append(grip);
	block.replaceWith(printed);
	printed.append(element("summary", "", t("printed")), block);
}

// What Claire, or the user, told a child session: a card open until the user folds it
function childPrompt(event, first) {
	const node = element("details", "msg agent child-prompt");
	const key = `${state.current}:told:${event.at}`;
	node.open = unfolded.get(key) ?? true;
	node.ontoggle = () => unfolded.set(key, node.open);
	node.append(element("summary", "", t(first ? "childBrief" : "childPrompt")));
	let text = event.text || "";
	if (event.images?.length) {
		node.append(pictureRow(event.images));
		// Its text also names them, as the files the session read them from
		text = text.replace(/\s*\(pictures: [^)]*\)$/, "");
	}
	return rich(node, text);
}

function pictureRow(names) {
	const row = element("div", "pictures");
	row.append(...names.map(picture));
	return row;
}

/**
 * A message on its way to the session, below the thread, with where it is and what may be done of it there
 * @param {string} where
 * @param {{ text: string, images: string[] }} message
 * @param {[string, () => void][]} actions
 */
function onItsWay(where, { text, images }, actions) {
	const node = element("div", where ? "msg mine queued" : "msg mine");
	if (where) node.append(element("div", "waiting", where));
	if (images.length) node.append(pictureRow(images));
	if (text) rich(node, text);
	const row = element("div", "actions");
	for (const [label, act] of actions) {
		const button = element("button", "", t(label));
		button.type = "button";
		button.onclick = act;
		row.append(button);
	}
	if (actions.length) node.append(row);
	return node;
}

// One the hub has: it waits for the turn's next step or for its machine, and may still be cancelled, or sent at once by
// interrupting the step. Those of a sister session stay until its steps tell them
/** @param {Protocol.ToClient.Queued} item */
function queued(item) {
	const id = state.current;
	const runner = state.conversations.get(id)?.runner || "";
	const away = !state.runners.includes(runner);
	const tell = (message) => () => send({ conversation: id, ...message }) || notice(t("noConnection"));
	/** @type {[string, () => void]} */
	const cancel = ["cancel", tell({ kind: "unqueue", id: item.id })];
	switch (item.state) {
		case "sent":
			return onItsWay(t("queuedSent", machineName(runner)), item, []);
		case "taken":
			return onItsWay(t("queuedTaken"), item, []);
		case "paused":
			return onItsWay(item.why ? hubText(item.why) : t("queuedPaused"), item, [cancel, ["send", tell({ kind: "send_now" })]]);
	}
	if (away && item.state !== "held") return onItsWay(runner ? t("queuedAway", machineName(runner)) : t("queuedNoMachine"), item, [cancel]);
	const where = item.state === "held" ? t("queuedHeld") : item.why ? t("queuedRefused", hubText(item.why)) : t("queuedWaiting");
	return onItsWay(where, item, [cancel, ["sendNow", tell({ kind: "send_now" })]]);
}

// One this device sent, as in the thread already unless the hub is long to answer it
/** @param {ReturnType<typeof unsettled>[number]} letter */
function unsent({ id, text, pictures, late }) {
	return onItsWay(late ? t("unsent") : "", { text, images: pictures.map(dataUrl) }, late ? [["cancel", () => withdraw(id)]] : []);
}

// The machine of the conversation stayed away past the hub's grace: its prompts keep waiting for it, unless the user
// cancels them or moves the conversation by hand to a machine that resumes it from its history
function lateCard(id) {
	const conversation = state.conversations.get(id);
	const card = element("div", "ask late");
	card.append(element("div", "what", t("lateTitle", machineName(conversation.runner))));
	const buttons = element("div", "buttons");
	const choice = (text, className, onClick) => {
		const button = element("button", className, text);
		button.type = "button";
		button.onclick = onClick;
		buttons.append(button);
	};
	choice(t("keepWaiting"), "yes", () => {
		state.keptWaiting.add(id);
		renderThread();
	});
	choice(t("cancelWaiting"), "no", () => {
		for (const item of state.queues[id] || []) if (item.state !== "held") send({ kind: "unqueue", conversation: id, id: item.id });
	});
	for (const machine of state.runners.filter((machine) => machine !== conversation.runner)) {
		choice(t("moveTo", machineName(machine)), "no", async () => {
			if (await confirmAction(t("moveConfirm", title(conversation), machineName(machine)), "moveConversation")) send({ kind: "move", conversation: id, runner: machine });
		});
	}
	card.append(buttons);
	return card;
}

export function notice(text) {
	$("thread").append(element("div", "alert", text));
	toBottom();
}

// The thread follows its end while the reader is there: after a render, a picture that loads, or the composer that shrinks
export function toBottom() {
	state.stick = true;
	$("thread").scrollTop = $("thread").scrollHeight;
	showJump();
}

// The button back down shows while the reader is above the end, and drops its dot once back there
export function showJump() {
	$("jump").hidden = state.stick;
	if (state.stick) $("jump").classList.remove("new");
}
