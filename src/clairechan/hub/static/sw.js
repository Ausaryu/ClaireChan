// @ts-check

// Keeps the page's shell for a start without network, and lets the API and the WebSockets go straight to the hub.
// The hub writes SHELL (the cache's name) and FILES (what the page loads) on a line before this file, from what static/ holds.

// The worker's own scope, which the lib types as a bare worker's
const worker = /** @type {ServiceWorkerGlobalScope} */ (/** @type {unknown} */ (self));

// A permission request carries its tool, which the notification words in the device's language
const FRENCH = (self.navigator.language || "en").toLowerCase().startsWith("fr");
const ASKS = FRENCH ? "Demande une permission : {0}" : "Asks for a permission: {0}";

// What the hub tells of the accounts, worded here too, with the windows of their limits
const ALERTS = FRENCH
	? { account: "{machine} passe de {left} à {account}", full: "{account} : {used} % de {window}", free: "{account} : {window} de nouveau libre" }
	: { account: "{machine} goes from {left} to {account}", full: "{account}: {used} % of {window}", free: "{account}: {window} is free again" };
const WINDOWS = FRENCH ? { five_hour: "la limite de 5 h", seven_day: "la semaine" } : { five_hour: "the 5-hour limit", seven_day: "the week" };

function alertText(alert) {
	const told = { ...alert, window: WINDOWS[alert.window] || alert.window, used: Math.round((alert.used || 0) * 100) };
	return ALERTS[alert.what].replace(/{(\w+)}/g, (_, key) => told[key] ?? "");
}

worker.addEventListener("install", (event) => {
	event.waitUntil(caches.open(SHELL).then((cache) => cache.addAll(FILES)));
	worker.skipWaiting();
});

worker.addEventListener("activate", (event) => {
	event.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((key) => key !== SHELL).map((key) => caches.delete(key)))));
	worker.clients.claim();
});

// A reply or a permission request while the page is not in front: a notification, which opens its conversation
worker.addEventListener("push", (event) => {
	const message = event.data ? event.data.json() : {};
	event.waitUntil(
		worker.clients.matchAll({ type: "window" }).then((windows) => {
			if (windows.some((client) => client.visibilityState === "visible")) return undefined;
			return worker.registration.showNotification(message.title || "Claire", {
				body: message.alert ? alertText(message.alert) : message.tool ? ASKS.replace("{0}", message.tool) : message.body || "",
				tag: message.alert ? `${message.alert.what}/${message.alert.machine || message.alert.account}/${message.alert.window || ""}` : message.path || message.conversation,
				icon: "/face.png",
				badge: "/static/icon-192.png",
				data: { conversation: message.conversation, path: message.path },
			});
		}),
	);
});

worker.addEventListener("notificationclick", (event) => {
	event.notification.close();
	const conversation = event.notification.data?.conversation || "";
	const path = event.notification.data?.path || "";
	event.waitUntil(
		worker.clients.matchAll({ type: "window" }).then((windows) => {
			const open = windows[0];
			if (!open) return worker.clients.openWindow(path || (conversation ? `/c/${conversation}` : "/"));
			open.postMessage({ kind: "open", conversation, path });
			return open.focus();
		}),
	);
});

worker.addEventListener("fetch", (event) => {
	const url = new URL(event.request.url);
	if (event.request.method !== "GET" || url.pathname.startsWith("/api/") || url.pathname.startsWith("/ws/")) {
		return;
	}
	// The network first, past the browser's cache so that a page never mixes two versions, the shell when the hub is out of reach.
	// Only a good answer replaces the kept copy, never the error of a hub that restarts. The page, the same at each of its
	// addresses, is kept once, at "/".
	event.respondWith(
		fetch(event.request, { cache: "no-cache" })
			.then((response) => {
				if (response.ok && (event.request.mode !== "navigate" || url.pathname === "/")) {
					const copy = response.clone();
					caches.open(SHELL).then((cache) => cache.put(event.request, copy));
				}
				return response;
			})
			.catch(() => caches.match(event.request).then((cached) => cached || caches.match("/"))),
	);
});
