// @ts-check

import { state } from "./state.js";
import { element } from "./dom.js";
import { t } from "./i18n.js";

// The accounts signed in to on another machine or in this one's terminals, each with a button that signs in to it here
export function missingAccounts(machine, signIn) {
	const missing = state.accounts.missing?.[machine] || [];
	if (!missing.length) return [];
	const list = element("ul", "missing-accounts");
	list.append(...missing.map((account) => {
		const row = element("li");
		const button = element("button", "new", t("signInHere"));
		button.type = "button";
		button.ariaLabel = `${t("signInHere")}: ${account.email}`;
		button.onclick = () => signIn(account);
		row.append(element("span", "", `${account.engine === "codex" ? "ChatGPT" : "Claude"} \u00b7 ${account.email}`), button);
		return row;
	}));
	return [element("div", "card-note", t("missingAccounts")), list];
}

// The account the terminals of the machine are signed in with, and those of its accounts claude-swap cannot move them to
export function terminalNote(machine) {
	const held = state.accounts.terminals?.[machine];
	if (!held) return state.accounts.rotation?.terminals ? [element("div", "card-note", t("terminalsAlone"))] : [];
	const active = Object.keys(held).find((email) => held[email]);
	const notes = active ? [element("div", "card-note", t("terminalsOn", active))] : [];
	const codex = state.accounts.models?.[machine] || {};
	const logins = Object.entries(state.accounts.logins?.[machine] || {});
	const left = [...new Set(logins.filter(([name, email]) => !Object.hasOwn(codex, name) && !Object.hasOwn(held, email)).map(([, email]) => email))];
	if (left.length) notes.push(element("div", "card-note", t("terminalsLack", left.join(", "))));
	return notes;
}
