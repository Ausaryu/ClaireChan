// @ts-check

import { loadPlugins } from "./plugins.js";
import { CONTEXT_KEY, CURRENT_KEY, PLACES_KEY, PROTOCOL, save, state } from "./state.js";
import { applyAppearance, hubText, t } from "./i18n.js";
import { reloadIfIdle, renew } from "./hub.js";
import { onShell, onShellAsked, openShell } from "./shell.js";
import { notice, renderThread } from "./thread.js";
import { markWaiting } from "./waiting.js";
import { onLocated } from "./attachments.js";
import { onUsage, rememberLimits, renderUsage } from "./usage.js";
import { contextOpen, followContext, renderContext, renderGauge } from "./context.js";
import { $ } from "./dom.js";
import { isResting } from "./progress.js";
import { signInStatus, machineName, renderRunners, setRunners } from "./machines.js";
import { visited } from "./address.js";
import { isChild, isVoice, known, loadHistory, open, renderAll, renderBar, renderList, show } from "./conversations.js";
import { forgetCommands, renderCommands } from "./commands.js";
import { drop, flush, onReceived } from "./outbox.js";
import { renderTools } from "./settings.js";
import { followMessages } from "./session-messages.js";
import { listen, say } from "./voice.js";
import { arrive, onWriting, take } from "./writing.js";
import { onHello, onMapChanged, onMaps } from "./maps/page.js";
import { followLive, onLiveHello } from "./live/page.js";
import { onDismissed } from "./live/model.js";
import { onWork, setWorks } from "./live/works.js";
import { onAlert, onOverview } from "./overview.js";
import { followTables, onTables } from "./tables/page.js";
import { draw as drawMeetings, onMeeting, refresh as refreshMeetings } from "./meetings/page.js";
import { refresh as refreshDiscord } from "./discord/page.js";
import { followDiscord } from "./discord/beside.js";
import { setActs } from "./discord/acts.js";

/** @param {Protocol.ToClient.Message} message */
export function receive(message) {
	switch (message.kind) {
		case "hello":
			openShell();
			if (message.protocol !== PROTOCOL) {
				state.outdated = true;
				reloadIfIdle();
			}
			state.conversations = new Map(message.conversations.map((conversation) => [conversation.id, conversation]));
			state.tables = message.tables || [];
			setRunners(message.runners);
			state.machines = message.machines || {};
			state.accounts = { ...message.accounts, models: message.accounts.models || {} };
			for (const [name, limit] of Object.entries(message.limits || {})) rememberLimits(name, limit);
			state.voice = message.voice || "";
			state.speech = Boolean(message.speech);
			state.queues = message.queues || {};
			state.late = new Set(message.late || []);
			state.busy = new Set(message.busy || []);
			state.live = message.live || {};
			forgetCommands();
			setWorks(message.works || {});
			state.matrix = message.matrix || null;
			applyAppearance(message.appearance);
			if (message.renew) renew();
			// The thread on screen stays until its history comes again, the others are fetched once opened
			state.loaded.clear();
			state.loading.clear();
			for (const id of state.events.keys()) if (id !== state.current) state.events.delete(id);
			state.greeted = true;
			loadPlugins();
			state.current = known(state.current);
			if (state.missing) save(CURRENT_KEY, "");
			visited("replace");
			state.connected = true;
			for (const items of Object.values(state.queues)) drop(items.map(({ prompt }) => prompt));
			flush();
			listen();
			if (state.current) show(state.current);
			else renderAll();
			renderTools();
			onHello();
			onLiveHello();
			onTables(state.tables);
			onOverview(message.overview);
			refreshMeetings();
			setActs(message.bot.rooms);
			refreshDiscord();
			followDiscord();
			break;
		case "conversation": {
			followLive(message.id, message);
			const before = state.conversations.get(message.id);
			state.conversations.set(message.id, { ...before, ...message });
			if (message.rewritten) reread(message.id);
			if (message.child) onChild(message, before);
			renderList();
			const changed = before?.child !== message.child || before?.top_at !== message.top_at;
			if (message.id === state.current && (!message.child || changed)) renderBar();
			if (message.id === state.current && contextOpen() && before?.autocompact !== message.autocompact) renderContext();
			const promoted = before?.child && !message.child;
			if (message.id === state.current && (promoted || before?.resume_at !== message.resume_at)) renderThread();
			break;
		}
		case "queue":
			state.queues[message.conversation] = message.items;
			if (message.late) state.late.add(message.conversation);
			else if (state.late.delete(message.conversation)) state.keptWaiting.delete(message.conversation);
			drop(message.items.map(({ prompt }) => prompt));
			follows(message.conversation, message.busy);
			if (message.conversation === state.current) renderThread();
			break;
		case "received":
			onReceived(message);
			break;
		case "shell":
			onShell(message);
			break;
		case "shell_asked":
			onShellAsked(message);
			break;
		case "located":
			onLocated(message);
			break;
		case "takeover":
			if (message.conversation === state.current) notice(t("takeover", machineName(state.conversations.get(message.conversation)?.runner || ""), machineName(message.runner)));
			break;
		case "voice":
			state.voice = message.conversation || "";
			renderList();
			renderBar();
			break;
		case "deleted":
			followLive(message.conversation, message);
			state.conversations.delete(message.conversation);
			state.events.delete(message.conversation);
			state.earlier.delete(message.conversation);
			state.loaded.delete(message.conversation);
			state.loading.delete(message.conversation);
			if (message.conversation in state.contextChoice) {
				delete state.contextChoice[message.conversation];
				save(CONTEXT_KEY, JSON.stringify(state.contextChoice));
			}
			if (state.current === message.conversation) open("", 0, "replace");
			else renderList();
			break;
		case "sign_in_status":
			signInStatus(message);
			break;
		case "accounts":
			if (message.preferred !== state.accounts.preferred) state.draft = { model: "", effort: "" };
			state.accounts = message;
			renderRunners();
			renderUsage();
			renderBar();
			break;
		case "machines":
			state.machines = message.machines;
			renderAll();
			break;
		case "matrix":
			state.matrix = message.matrix;
			renderTools();
			break;
		case "appearance":
			applyAppearance(message.appearance);
			renderAll();
			break;
		case "runners":
			setRunners(message.runners);
			// The hub forgets the turns of a machine that left
			for (const id of state.busy) if (!message.runners.includes(state.conversations.get(id)?.runner || "")) state.busy.delete(id);
			renderRunners();
			renderTools();
			renderList();
			renderBar();
			renderThread();
			drawMeetings();
			refreshDiscord();
			break;
		case "discord_changed":
			refreshDiscord();
			followDiscord(message.links);
			break;
		case "bot_acts":
			setActs(message.rooms);
			break;
		case "event":
			onEvent(message);
			break;
		case "writing":
			onWriting(message);
			break;
		case "usage": {
			onUsage(message);
			// A turn's end tells the tokens its context holds, not the window a measure gave, and a compaction's end tells none
			const known = state.contexts[message.conversation];
			if (known && message.context) state.contexts[message.conversation] = { ...known, used: message.context };
			if (message.conversation === state.current) {
				renderGauge();
				followContext();
			}
			break;
		}
		case "context": {
			const shown = state.contexts[message.conversation]?.model;
			state.contexts[message.conversation] = message;
			if (message.conversation === state.current && contextOpen()) renderContext();
			if (message.conversation === state.current) renderGauge();
			if (message.conversation === state.current && shown !== message.model) renderBar();
			break;
		}
		case "maps":
			onMaps(message);
			break;
		case "map_changed":
			onMapChanged(message);
			break;
		case "work":
			onWork(message);
			break;
		case "tables":
			onTables(message.tables);
			renderList();
			renderBar();
			break;
		case "overview":
			onOverview(message);
			break;
		case "alert":
			onAlert(message);
			break;
		case "meeting":
			onMeeting(message);
			break;
		case "dismissed":
			onDismissed(message);
			break;
		case "error":
			if (message.conversation) state.busy.delete(message.conversation);
			reopenAsks(message.conversation);
			renderThread();
			if (!message.conversation || message.conversation === state.current) notice(hubText(message.text));
			break;
		default: {
			/** @type {never} */
			const unhandled = message;
			return unhandled;
		}
	}
}

// Whether a conversation runs a turn, told apart from its steps: one starts without a prompt with those the last one did not read
/** @param {string} id @param {boolean | undefined} busy */
function follows(id, busy) {
	if (busy === undefined || busy === state.busy.has(id)) return;
	if (busy) state.busy.add(id);
	else state.busy.delete(id);
	renderList();
	if (id === state.current) renderBar();
}

// The answers a machine did not take: the requests that still wait show their buttons again
function reopenAsks(id) {
	for (const key of state.answered) if (key.startsWith(`${id}/`)) state.answered.delete(key);
}

// The history the hub rewrote, of a child or by the undo of a clear, is read again: its events as they come do not tell it
function reread(id) {
	if (!state.loaded.has(id) && !state.loading.has(id)) return;
	state.loaded.delete(id);
	state.loading.delete(id);
	if (id === state.current) loadHistory(id);
	else state.events.delete(id);
}

/**
 * @param {Protocol.ToClient.Changed} message
 * @param {Protocol.ToClient.Listed} [before]
 */
function onChild(message, before) {
	if (message.child !== "running") state.busy.delete(message.id);
	const ended = before?.child === "running" && message.child !== "running";
	if (ended && message.id !== state.current) state.unread.add(message.id);
	if (message.id === state.current && before?.child !== message.child) renderThread();
}

// A step that tells a text whole says what is still being written after it, so that the one takes the place of the other at once
function onEvent({ conversation: id, event }) {
	if ("writing" in event && id === state.current) take(id, event.writing);
	delete event.writing;
	followLive(id, event);
	followTables(id, event);
	// While the history loads, it shows with it
	if (event.kind === "prompt" && !state.loading.has(id)) drop([event.prompt]);
	if (event.kind === "limits") {
		rememberLimits(event.account || "", event);
		renderUsage();
		return;
	}
	// Shown as the line of progress ticks, but for the prompts it says were not read
	if (event.kind === "live") {
		const rested = isResting(id);
		const before = state.live[id];
		state.live[id] = event;
		if (before?.tasks !== event.tasks) renderCommands();
		if (id === state.current) markWaiting();
		if (id === state.current && rested !== isResting(id)) renderThread(true);
		return;
	}
	if (event.kind === "prompt" && state.live[id]) state.live[id] = { ...state.live[id], tokens: 0, quiet: undefined };
	if (event.kind === "place") {
		state.places[id] = { cwd: event.cwd || "", branch: event.branch || "", model: event.model || "", effort: event.effort || "" };
		save(PLACES_KEY, JSON.stringify(state.places));
		if (id === state.current) renderBar();
		return;
	}
	if (event.kind === "cleared") {
		delete state.contexts[id];
		if (id === state.current && contextOpen()) renderContext();
		if (id === state.current) renderGauge();
	}
	followMessages(id, event);
	const busy = state.busy.has(id);
	// Not on a `thought`: read in the transcript, the last one of a turn may come after its reply
	if (["prompt", "said", "tool"].includes(event.kind)) state.busy.add(id);
	if (["reply", "failed", "died"].includes(event.kind)) state.busy.delete(id);
	if (event.kind === "failed") reopenAsks(id);
	if (state.loaded.has(id)) {
		arrive(id, event);
		if (!state.events.has(id)) state.events.set(id, []);
		state.events.get(id).push(event);
	} else state.loading.get(id)?.push(event);
	const active = id === state.current;
	const replied = event.kind === "reply" && Boolean(event.text);
	const toRead = replied || ["asked", "failed"].includes(event.kind);
	if (active) {
		renderThread(event.kind !== "expired");
		if (replied && !isChild(id)) say(id, event);
		if (toRead && !state.stick) $("jump").classList.add("new");
	} else if (toRead && !isVoice(id)) {
		state.unread.add(id);
		renderList();
		return;
	}
	if (busy !== state.busy.has(id) || event.kind === "prompt") {
		renderList();
		if (active) renderBar();
	}
}
