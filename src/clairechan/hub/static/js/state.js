// @ts-check

export const TOKEN_KEY = "claire.token";
export const SPEAK_KEY = "claire.speak";
export const CURRENT_KEY = "claire.current";
export const PLACES_KEY = "claire.places";
export const LIMITS_KEY = "claire.limits";
export const ZONE_KEY = "claire.zone";
export const SECONDS_KEY = "claire.seconds";
export const MEASURE_KEY = "claire.measure";
export const LANG_KEY = "claire.lang";
export const CONTEXT_KEY = "claire.context-choice";
export const CHILDREN_KEY = "claire.children";
export const TERMINALS_KEY = "claire.terminals";
export const POSTS_KEY = "claire.posts";
export const STEADY_KEY = "claire.steady";

// The version of the hub's protocol this page speaks, that of `PROTOCOL` in `hub_protocol/__init__.py`
export const PROTOCOL = 1;

export const state = {
	token: "",
	socket: null,
	// Whether the hub said hello on it
	connected: false,
	retry: 0,
	failures: 0,
	/** @type {Map<string, Protocol.ToClient.Listed>} */
	conversations: new Map(),
	// Whether the hub has told its conversations since the page was loaded
	greeted: false,
	current: "",
	// Whether the conversation last asked for is not one of the hub's, which the new conversation's page tells
	missing: false,
	runners: [],
	picked: "",
	pickedByHand: false,
	draft: { model: "", effort: "" },
	outdated: false,
	machines: {},
	limits: JSON.parse(load(LIMITS_KEY) || "{}"),
	/** @type {Omit<Protocol.ToClient.Accounts, "kind">} */
	accounts: { names: [], preferred: "", models: {} },
	places: {},
	events: new Map(),
	loaded: new Set(),
	earlier: new Set(),
	loading: new Map(),
	unreachable: new Map(),
	busy: new Set(),
	/** How far each conversation's turn is, as the hub last told it
	 * @type {Record<string, Omit<Protocol.ToClient.Live, "kind">>} */
	live: {},
	// The text the open conversation is writing, as far as the hub told it
	writing: { conversation: "", text: "" },
	stick: true,
	unread: new Set(),
	answered: new Set(),
	// What is picked and typed on each card of questions not answered yet, by conversation and request
	drafts: new Map(),
	// The message this page sent from the new conversation's page, whose conversation opens once the hub tells it
	opening: "",
	// The event of the last call left to run in the background, which the turn waits for no more
	backgrounded: undefined,
	voice: "",
	speech: false,
	said: 0,
	// The conversation this page is on a call with, empty outside of a call
	calling: "",
	attachments: [],
	/** The prompts of each conversation that are not in its history yet, as the hub last told them
	 * @type {Record<string, Protocol.ToClient.Queued[]>} */
	queues: {},
	// The conversations whose machine stayed away past the hub's grace, their prompts still waiting for it
	late: new Set(),
	// The late conversations whose warning the user closed to keep waiting, until the machine is late again
	keptWaiting: new Set(),
	// The page that takes the place of the conversation: empty, settings or consumption
	page: "",
	/** The plugin its page shows, and what of it, the rest of the address */
	plugin: "",
	pluginPath: "",
	// The map the user asked for last, which one still being read may no longer be
	map: "",
	/** @type {Protocol.ToClient.TableEntry[]} The round tables, the last changed first, and the one the user asked for last */
	tables: [],
	table: "",
	// The meeting the user asked for last, and whether this page records one
	meeting: "",
	/** The Discord channel the page shows, or none for their list */
	discord: "",
	recording: false,
	// Whether each conversation's context panel was opened or closed on this device, by its own choice
	contextChoice: JSON.parse(load(CONTEXT_KEY) || "{}"),
	// What last filled each conversation's context, as the hub told it
	contexts: {},
	// Whether the list shows the child sessions that ended, those running or open being always shown
	childrenOpen: load(CHILDREN_KEY) === "1",
	/** @type {Record<string, Protocol.ToClient.OwnSession[]>} The sessions the user runs by hand, by machine */
	sessions: {},
	/** @type {Record<string, Protocol.ToClient.Awaiting>} The conversations that wait for them */
	awaiting: {},
	choices: { tell_account: true, tell_quota: true, resume: false },
	// Whether the list shows the sessions of the terminals that ended
	terminalsOpen: load(TERMINALS_KEY) === "1",
	// Whether the list shows the conversations of the Discord posts that run nothing
	postsOpen: load(POSTS_KEY) !== "0",
	// The items dropped for the PC, by the request that asks it where they lie, unique as every page is told the answers
	locating: new Map(),
	// The PC's tool matrix as the hub last had it, null before the PC ever told it
	matrix: null,
};

// Storage can be refused in a private window: the page still works, it only forgets
export function load(key) {
	try { return localStorage.getItem(key) || ""; } catch { return ""; }
}
export function save(key, value) {
	try { value ? localStorage.setItem(key, value) : localStorage.removeItem(key); } catch { /* not kept */ }
}

// Whether each foldable block of the thread was last left open, kept across its renders
export const unfolded = new Map();
