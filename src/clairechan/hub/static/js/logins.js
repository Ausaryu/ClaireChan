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

// The account the terminals of the machine are signed in with
export function terminalNote(machine) {
	const held = state.accounts.terminals?.[machine] || {};
	const active = Object.keys(held).find((email) => held[email]);
	return active ? [element("div", "card-note", t("terminalsOn", active))] : [];
}
