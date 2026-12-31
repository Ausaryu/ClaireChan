// Written by tests/test_protocol_schema.py from the hub's messages: `CLAIRECHAN_SNAPSHOT=1 uv run pytest tests/test_protocol_schema.py` writes it again.

declare namespace Protocol {
	namespace ToClient {
		/** The accounts the connected runners' new conversations may go to, and the one the user picked, empty for none. */
		interface Accounts {
			kind: "accounts";
			names: string[];
			preferred: string;
			by_runner?: { [key: string]: string[] };
			labels?: { [key: string]: string };
			models?: { [key: string]: { [key: string]: string[] } };
			versions?: { [key: string]: { [key: string]: string } };
			in_use?: { [key: string]: string };
			codex_in_use?: { [key: string]: string };
			rotation?: Rotation | null;
			logins?: { [key: string]: { [key: string]: string } };
			terminals?: { [key: string]: { [key: string]: boolean } };
			missing?: { [key: string]: Elsewhere[] };
		}
		/** A new idea, at `index` among its siblings, last when it is -1 or past them. An empty id is given one by the hub. */
		interface Add {
			op: "add";
			idea: Idea;
			index?: number;
		}
		/** Something about the accounts the clients word in their own language, also sent as a notification. */
		interface Alert {
			kind: "alert";
			what: "account" | "free" | "full";
			account: string;
			left?: string;
			machine?: string;
			window?: string;
			used?: number;
		}
		/** Her name and face. */
		interface Appearance {
			kind: "appearance";
			appearance: Look;
		}
		/** A file attached to an idea, a video among others. */
		interface Attachment {
			file: string;
			name: string;
			type: string;
			size: number;
		}
		/** A conversation that waits for the user. */
		interface Awaiting {
			why: "asked" | "failed" | "reply";
			since: number;
		}
		/** What the bot does now in each conversation where it works, by id, told by the PC at each change. */
		interface BotActs {
			kind: "bot_acts";
			rooms?: { [key: string]: "transcribes" | "waits" | "writes" };
		}
		/** A part of what fills a context. */
		interface Category {
			id: string;
			name: string;
			tokens: number;
			kind: string;
		}
		/** A conversation created or changed, as the runners read it, and for a sister session whether the hub rewrote the steps it keeps of it, which the clients then read again. */
		interface Changed {
			kind: "conversation";
			id: string;
			title?: string;
			runner?: string;
			account?: string;
			updated?: number;
			cwd?: string;
			session?: string;
			child?: string;
			model?: string;
			effort?: string;
			reviewer?: string;
			autocompact?: number;
			resume_at?: number;
			account_picked?: boolean;
			top_at?: number;
			plugin?: string;
			post?: string;
			rewritten?: boolean;
		}
		/** What the user chose for every machine. */
		interface Choices {
			tell_account?: boolean;
			tell_quota?: boolean;
			resume?: boolean;
		}
		/** A comment on an idea. */
		interface Comment {
			text: string;
			at?: number;
			by?: string;
		}
		/** What fills the conversation's context, with the tokens it gained since the measure before. */
		interface Context {
			kind: "context";
			conversation: string;
			model: string;
			used: number;
			window: number;
			categories: Category[];
			mcp_tools: string[];
			mcp_deferred: string[];
			agents: string[];
			added: number;
			estimated?: boolean;
		}
		/** A client deleted the conversation. */
		interface Deleted {
			kind: "deleted";
			conversation: string;
		}
		/** What the hub tells the page once something of the bot it runs changed, which the page then asks again. */
		interface DiscordChanged {
			kind: "discord_changed";
			links: { [key: string]: string };
		}
		/** The user took a conversation out of the live view. */
		interface Dismissed {
			kind: "dismissed";
			conversation: string;
		}
		/** New values for the fields of an idea it names, the others left as they are. */
		interface Edit {
			op: "edit";
			id: string;
			title?: string;
			collapsed?: boolean;
			color?: string;
			shape?: string;
			side?: string;
			note?: string;
			image?: string;
			width?: number;
			icons?: string;
			boundary?: string;
			at?: [number, number] | null;
			task?: string;
			due?: string;
			comments?: Comment[];
			files?: Attachment[];
			links?: Link[];
			theme?: string;
			line?: string;
			font?: string;
		}
		/** An account of another machine, under the name it has there. */
		interface Elsewhere {
			engine: string;
			name: string;
			email: string;
		}
		/** Something the user asked failed, as a line for the page, about a conversation when it has one. */
		interface Error {
			kind: "error";
			text: string;
			conversation?: string;
		}
		/** What happened in a conversation, as a step of its history. */
		interface Event {
			kind: "event";
			conversation: string;
			event: { [key: string]: any };
		}
		/** Everything a client needs to show the conversations, told when it connects and when conversations were imported. `renew` asks the client for a new token, set only when it connects. */
		interface Hello {
			kind: "hello";
			conversations: Listed[];
			runners: string[];
			limits: { [key: string]: Limit };
			voice: string;
			busy: string[];
			protocol: number;
			machines: { [key: string]: string };
			speech: boolean;
			queues: { [key: string]: Queued[] };
			late: string[];
			matrix: Switches | null;
			appearance: Look;
			accounts: Accounts;
			live: { [key: string]: Live };
			works: { [key: string]: Work };
			tables: TableEntry[];
			overview: Overview;
			bot: BotActs;
			renew?: boolean;
		}
		/** An idea of a map, its fields empty for the look the page gives it by default. */
		interface Idea {
			id?: string;
			parent?: string;
			title?: string;
			collapsed?: boolean;
			color?: string;
			shape?: string;
			side?: string;
			note?: string;
			image?: string;
			width?: number;
			icons?: string;
			boundary?: string;
			at?: [number, number] | null;
			task?: string;
			due?: string;
			comments?: Comment[];
			files?: Attachment[];
			links?: Link[];
			theme?: string;
			line?: string;
			font?: string;
		}
		/** A group of actions or a server of the matrix, with its tools. */
		interface Item {
			id: string;
			title: string;
			tools: string[];
		}
		/** How much of its windows an account used, and whether its calls still pass, as its runner last told. */
		interface Limit {
			used: { [key: string]: number };
			allowed: boolean;
			account: string;
			resets?: { [key: string]: number };
		}
		/** A connection from an idea to another anywhere in the map, not drawn while the map lacks the other. */
		interface Link {
			to: string;
			label?: string;
			color?: string;
			arrows?: string;
		}
		/** A conversation as the hub lists it, the same record its clients are told. */
		interface Listed {
			id: string;
			title?: string;
			runner?: string;
			account?: string;
			updated?: number;
			cwd?: string;
			session?: string;
			child?: string;
			model?: string;
			effort?: string;
			reviewer?: string;
			autocompact?: number;
			resume_at?: number;
			account_picked?: boolean;
			top_at?: number;
			plugin?: string;
			post?: string;
		}
		/** How far the running turn is: the `tokens` the model wrote since the last prompt, the background commands that run, the list its session keeps of what it set out to do, and the start of each prompt `waiting` for Claude Code to read it. */
		interface Live {
			kind: "live";
			tokens: number;
			tasks: number;
			plan?: Planned[];
			waiting?: string[];
			quiet?: number | null;
		}
		/** The paths of the items a client dropped into its page, or of the file it asked to see, which only the PC can tell. */
		interface Located {
			kind: "located";
			request: string;
			paths: string[];
		}
		/** Her name, skin and face as the PC last told them, none of them before it ever did. */
		interface Look {
			name?: string;
			skin?: string;
			face?: string;
		}
		/** The names the user gave the machines, by id. */
		interface Machines {
			kind: "machines";
			machines: { [key: string]: string };
		}
		/** Changes made to a map, which brought it to `revision`, with the `batch` the page that made them named them by. */
		interface MapChanged {
			kind: "map_changed";
			map: string;
			revision: number;
			changes: (Add | Edit | Move | Remove)[];
			batch?: string;
		}
		/** A map as the list of maps shows it. */
		interface MapEntry {
			id: string;
			title: string;
			revision: number;
			updated: number;
			ideas: number;
			deleted?: number;
		}
		/** The mind maps, told when one is created, renamed or deleted. */
		interface Maps {
			kind: "maps";
			maps: MapEntry[];
		}
		/** The PC's tool matrix, as it last told it. */
		interface Matrix {
			kind: "matrix";
			matrix: Switches;
		}
		/** What the clients are told of a meeting that is new or changed, without an entry when it is gone. */
		interface MeetingChanged {
			kind: "meeting";
			meeting: string;
			entry: MeetingEntry | null;
		}
		/** A meeting as the list of meetings shows it. */
		interface MeetingEntry {
			id: string;
			title: string;
			started: number;
			source: "pc" | "phone";
			stage: "done" | "recording" | "report" | "voices";
			length: number;
			lines: number;
			report: boolean;
			revision: number;
		}
		/** An idea and its branch put under another parent, or elsewhere among its siblings, at `index` as `Add` places it. */
		interface Move {
			op: "move";
			id: string;
			parent: string;
			index?: number;
		}
		/** All of it, as the clients are told it each time it changes. */
		interface Overview {
			kind: "overview";
			sessions?: { [key: string]: OwnSession[] };
			awaiting?: { [key: string]: Awaiting };
			choices?: Choices;
		}
		/** A session the user started by hand in a terminal or an editor. */
		interface OwnSession {
			id: string;
			title: string;
			state: "busy" | "ended" | "idle" | "waiting";
			since: number;
			cwd?: string;
			engine?: "claude" | "codex";
		}
		/** An entry of the list a session keeps of what it set out to do. */
		interface Planned {
			subject: string;
			status: string;
			doing?: string;
		}
		/** What a terminal printed, `reset` when it is all of it, and whether it `ended`, told to the hub and on to the pages. */
		interface Printed {
			kind: "shell";
			conversation: string;
			text: string;
			reset?: boolean;
			ended?: boolean;
			ran?: Ran | null;
		}
		/** The prompts waiting in a conversation, and whether the runner they wait for is late. */
		interface Queue {
			kind: "queue";
			conversation: string;
			items: Queued[];
			late: boolean;
			busy: boolean;
		}
		/** A prompt that is not in its conversation's history yet, as a client shows it below. */
		interface Queued {
			id: number;
			prompt: string;
			text: string;
			images: string[];
			state: string;
			at: number;
			why: string;
		}
		/** What became of a command run as root: its exit code and the end of its output, or no code and `why`. */
		interface Ran {
			command: string;
			code: number | null;
			output?: string;
			why?: string;
		}
		/** The hub has this prompt or verdict of the client, which stops sending it again. */
		interface Received {
			kind: "received";
			prompt: string;
			conversation: string;
		}
		/** An idea deleted with its whole branch. */
		interface Remove {
			op: "remove";
			id: string;
		}
		/** What the user set of the changes of account, which the hub keeps. */
		interface Rotation {
			on?: boolean;
			at?: number;
			next?: "room" | "weekly";
			terminals?: boolean;
		}
		/** The runners that are connected. */
		interface Runners {
			kind: "runners";
			runners: string[];
		}
		/** Tells the pages that the session opens the terminal of its conversation, or has a command wait there for the password. */
		interface Shown {
			kind: "shell_asked";
			conversation: string;
			new?: boolean;
		}
		/** Transient instructions returned to the device which requested sign-in. */
		interface SignInStatus {
			kind: "sign_in_status";
			request: string;
			status: string;
			url?: string;
			code?: string;
		}
		/** The PC's tool matrix as the hub keeps it, with the time the PC told it, in seconds since 1970. */
		interface Switches {
			revision: number;
			off: string[];
			themes: Theme[];
			at: number;
		}
		/** A round table as the list of tables shows it. */
		interface TableEntry {
			id: string;
			title: string;
			stage: "between" | "concluded" | "debated" | "decided" | "first" | "proposed" | "second" | "stopped";
			revision: number;
			updated: number;
			deleted: number;
			convener: string;
			seats: string[];
			conversations: string[];
		}
		/** The round tables, told each time one of them changes: a page that shows one reads it again when its revision rose. */
		interface TableList {
			kind: "tables";
			tables: TableEntry[];
		}
		/** The machine that holds a conversation stayed away: another one may resume it. */
		interface Takeover {
			kind: "takeover";
			conversation: string;
			runner: string;
		}
		interface Theme {
			id: string;
			title: string;
			items: Item[];
		}
		/** The size of a conversation after a turn, and whether it is large enough for the PWA to suggest a new one. */
		interface Usage {
			kind: "usage";
			conversation: string;
			context: number;
			heavy: boolean;
		}
		/** The conversation the PC's voice talks to, none when it is empty. */
		interface Voice {
			kind: "voice";
			conversation: string;
		}
		/** The idea of a mind map a conversation works on. */
		interface Work {
			map: string;
			idea: string;
			at: number;
		}
		/** The idea of a mind map a conversation works on, as its session said it or the user corrected it, none when `map` is empty. */
		interface Working {
			kind: "work";
			conversation: string;
			map: string;
			idea: string;
		}
		/** The text the conversation is writing, told to the clients that show it: what follows what they have when `more`, else all of it. An `event` that changes it carries what is left of it in its `writing`. */
		interface Writing {
			kind: "writing";
			conversation: string;
			text: string;
			more: boolean;
		}
		type Message = Hello | Changed | Deleted | Usage | Context | Voice | Located | Printed | Shown | Queue | Received | Runners | SignInStatus | Accounts | Machines | Matrix | Appearance | Takeover | Event | Writing | Maps | MapChanged | TableList | Working | Dismissed | Error | Overview | Alert | MeetingChanged | BotActs | DiscordChanged;
	}
	namespace FromClient {
		/** The user has the commands the running turn waits for go on in the background, and what waits for the turn go to it. */
		interface Background {
			kind: "background";
			conversation: string;
		}
		/** What the user chose for every machine. */
		interface Choices {
			tell_account?: boolean;
			tell_quota?: boolean;
			resume?: boolean;
		}
		interface Choose {
			kind: "choose";
			choices: Choices;
		}
		/** Ends the terminal. */
		interface Closed {
			kind: "close";
		}
		/** The user opened what fills the conversation's context. */
		interface Context {
			kind: "context";
			conversation: string;
		}
		/** The user deleted the conversation. */
		interface Delete {
			kind: "delete";
			conversation: string;
		}
		/** The user took the conversation out of the live view, which shows it again at its next turn. */
		interface Dismiss {
			kind: "dismiss";
			conversation: string;
		}
		/** An item dropped into the hub's page, as a browser describes it: never with its path, `modified` in milliseconds since 1970. */
		interface Dropped {
			name: string;
			size?: number;
			modified?: number;
			folder?: boolean;
		}
		/** The conversation the client shows, whose texts it is told as they are written, none when it is empty. */
		interface Follow {
			kind: "follow";
			conversation?: string;
		}
		/** The user asked for the plan limits now. */
		interface Limits {
			kind: "limits";
		}
		/** Items dropped into the page, whose paths only the PC can tell. */
		interface Locate {
			kind: "locate";
			request: string;
			items: Dropped[];
		}
		/** The user flipped a switch of the PC's tool matrix, as `revision` of it showed it. */
		interface MatrixSet {
			kind: "matrix_set";
			path: string;
			on: boolean;
			revision?: number;
		}
		/** The user picked what the conversation's next turn runs with, its `account` empty when they left it as it is. */
		interface Model {
			kind: "model";
			conversation: string;
			model?: string;
			effort?: string;
			reviewer?: string;
			autocompact?: number;
			account?: string;
			release?: boolean;
		}
		/** The user handed the conversation to another machine. */
		interface Move {
			kind: "move";
			conversation: string;
			runner?: string;
		}
		/** The user named a machine, which an empty name gives its id back. */
		interface NameMachine {
			kind: "name_machine";
			machine: string;
			name: string;
		}
		/** The page shows the terminal at this size, and is told all it printed. */
		interface Opened {
			kind: "open";
			lines: number;
			columns: number;
			new?: boolean;
		}
		/** A picture pasted into a prompt, or linked by a reply from the file `path`: its media type, and its bytes in base64. */
		interface Picture {
			type: string;
			data: string;
			path?: string;
		}
		/** The user pinned the conversation to the top of the list, or took it off when not `on`. */
		interface Pin {
			kind: "pin";
			conversation: string;
			on: boolean;
		}
		/** The user picked the account new conversations go to. */
		interface Prefer {
			kind: "prefer";
			account: string;
		}
		/** The user makes a sister session a conversation like the others, or a conversation a sister session. */
		interface Promote {
			kind: "promote";
			conversation: string;
		}
		/** A prompt for a conversation, a new one when `conversation` is empty, started on the `runner`, model and effort picked. */
		interface Prompt {
			kind: "prompt";
			id?: string;
			conversation?: string;
			text?: string;
			images?: Picture[];
			runner?: string;
			model?: string;
			effort?: string;
			reviewer?: string;
			autocompact?: number;
		}
		interface Rename {
			kind: "rename";
			conversation: string;
			title: string;
		}
		/** The user had the conversation go on by itself once its plan's limit resets, at `at` in Unix seconds, or with 0 no more. */
		interface Resume {
			kind: "resume";
			conversation: string;
			at: number;
		}
		/** The user clicked the path of a picture, which the PC shows in File Explorer. */
		interface Reveal {
			kind: "reveal";
			path: string;
		}
		/** The user set when and how the runners change accounts by themselves. */
		interface Rotate {
			kind: "rotate";
			rotation: Rotation;
		}
		/** What the user set of the changes of account, which the hub keeps. */
		interface Rotation {
			on?: boolean;
			at?: number;
			next?: "room" | "weekly";
			terminals?: boolean;
		}
		/** The user reads the conversation, which then waits for them no more unless it asks something. */
		interface Seen {
			kind: "seen";
			conversation: string;
		}
		/** The user had what waits for the running turn go at once, which interrupts it. */
		interface SendNow {
			kind: "send_now";
			conversation: string;
		}
		/** The client's terminal of a conversation, whose output it is told once it shows it. */
		interface Shell {
			kind: "shell";
			conversation: string;
			asked: Opened | Typed | Closed;
		}
		interface SignIn {
			kind: "sign_in";
			runner: string;
			engine: string;
			name: string;
			code?: string;
			email?: string;
		}
		/** The conversation whose replies the client says aloud, none when it is empty. */
		interface Speak {
			kind: "speak";
			conversation?: string;
		}
		/** The user stopped the conversation's turn. */
		interface Stop {
			kind: "stop";
			conversation: string;
		}
		interface Typed {
			kind: "type";
			text: string;
		}
		/** The user took back the last clear of the conversation's context. */
		interface Unclear {
			kind: "unclear";
			conversation: string;
		}
		/** The user cancelled a prompt waiting in the conversation, by the number the hub gave it. */
		interface Unqueue {
			kind: "unqueue";
			conversation: string;
			id: number;
		}
		/** The user's answer to the permission request `request`, with the `answers` picked for a question. */
		interface Verdict {
			kind: "verdict";
			conversation: string;
			request: string;
			allowed: boolean;
			answers?: { [key: string]: string } | null;
			id?: string;
		}
		/** The user has the PC's voice talk to this conversation, to none when it is empty. */
		interface Voice {
			kind: "voice";
			conversation: string;
		}
		/** The user said which idea of a mind map the conversation works on, none when `map` is empty. */
		interface Work {
			kind: "work";
			conversation: string;
			map?: string;
			idea?: string;
		}
		type Message = SignIn | Shell | Prompt | Speak | Follow | Unqueue | Verdict | Voice | Limits | Locate | Reveal | MatrixSet | Prefer | Rotate | NameMachine | Seen | Choose | Stop | SendNow | Background | Delete | Rename | Pin | Move | Context | Unclear | Model | Resume | Promote | Work | Dismiss;
	}
	namespace RoundTables {
		interface Act {
			do: Amend | Start | Stop | Synthesis | Say | Decide | Add | Change | Remove | Relaunch;
		}
		interface Add {
			kind: "add";
			voice: Voice;
		}
		/** Words the question or the facts another way, before the debate. */
		interface Amend {
			kind: "amend";
			question: string;
			facts: string;
		}
		/** What a voice says of a point of another one, or of a remark of the user. */
		interface Answer {
			to: string;
			verdict: "completes" | "concedes" | "objects";
			text: string;
			at: number;
		}
		interface Change {
			kind: "change";
			seat: string;
			voice: Voice;
		}
		/** The synthesis of the debate. */
		interface Conclusion {
			agreed: string[];
			disagreements: Disagreement[];
			recommendation: string;
			at: number;
			word?: string;
			settled?: boolean;
		}
		interface Decide {
			kind: "decide";
			decided: string[];
			word?: string;
		}
		interface Disagreement {
			question: string;
			positions: Position[];
			decided?: string;
		}
		/** A claim a voice lays on the table, which another may attack alone. */
		interface Point {
			id: string;
			title: string;
			text: string;
			at: number;
			fate?: "" | "keeps" | "rephrases" | "withdraws";
			revised?: string;
		}
		/** A side of a disagreement, with the letters of the voices that hold it. */
		interface Position {
			claim: string;
			voices: string[];
		}
		interface Relaunch {
			kind: "relaunch";
			seat: string;
		}
		/** What the user said at the table. */
		interface Remark {
			id: string;
			text: string;
			at: number;
			to?: string;
		}
		interface Remove {
			kind: "remove";
			seat: string;
		}
		interface RoundTable {
			id: string;
			title: string;
			question: string;
			facts: string;
			folder: string;
			runner: string;
			seats: Seat[];
			convener?: string;
			round?: number;
			new_facts?: string;
			remarks?: Remark[];
			told?: number;
			stopped?: boolean;
			conclusion?: Conclusion | null;
			conversations?: string[];
			revision?: number;
			created?: number;
			updated?: number;
			deleted?: number;
		}
		interface Say {
			kind: "say";
			text: string;
			to?: string;
		}
		/** A voice of the table: a conversation of its own, that knows and defends something else than the others. */
		interface Seat {
			id: string;
			letter: string;
			name: string;
			knows: string;
			defends: string;
			model: string;
			effort: string;
			conversation?: string;
			points?: Point[];
			numbered?: number;
			answers?: Answer[];
			priorities?: string[];
			done?: number;
			running?: number;
			asked?: number;
			nudged?: boolean;
			failed?: string;
			gone?: boolean;
		}
		/** A table as the page shows it. */
		interface Shown {
			table: RoundTable;
			asking: string[];
			models: string[];
		}
		interface Start {
			kind: "start";
			facts?: string;
		}
		interface Stop {
			kind: "stop";
		}
		interface Synthesis {
			kind: "synthesis";
		}
		/** A voice as it is proposed: someone with an experience of their own, not a temperament. */
		interface Voice {
			name: string;
			knows: string;
			defends: string;
			model: string;
			effort?: string;
		}
		type Message = Shown | Act;
	}
	namespace Meetings {
		/** A sentence, its times in seconds since the meeting started. */
		interface Line {
			at: number;
			until: number;
			who: string;
			text: string;
		}
		interface Meeting {
			id: string;
			started: number;
			source: "pc" | "phone";
			title?: string;
			stage?: "done" | "recording" | "report" | "voices";
			length?: number;
			lines?: Line[];
			names?: { [key: string]: string };
			report?: string;
			failed?: string;
			heard?: number;
			files?: { [key: string]: number };
			revision?: number;
			deleted?: boolean;
		}
		/** A meeting as its page shows it. */
		interface Shown {
			meeting: Meeting;
			sound_until: number;
		}
		type Message = Shown;
	}
}
