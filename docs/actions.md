
# Actions

What she does on the computer, by voice or as tools of her sessions, and how to switch them off.

A request that is exactly one of the phrases below is done by the app itself, at once and without the session.
Any other wording goes to the session, which has the same actions as tools (`mcp__clairechan__*`) and calls them itself.

| Group | What it holds |
| --- | --- |
| `screen` | Screenshots, the clipboard, the screen she stands on |
| `meeting` | Transcription of a meeting |
| `conversations` | Listing, starting, switching and renaming conversations |
| `session` | Her own session: stop, restart, model, compact, context, plan usage |
| `agents` | Background agents, sister sessions and their usage |
| `dream` | The dream of the shared memory and its proposals |
| `keys` | ShadowPlay clip, mute |
| `everyday` | Timer, weather, Google search |
| `desktop` | Programs and the windows of other applications |
| `minecraft` | Test Minecraft clients |
| `hidden` | Programs on a hidden desktop |
| `discord` | The servers and private messages of your own Discord bot, once it is on |

The conversations that run on another machine than the PC have the tools of `screen`, `keys`, `everyday` and `desktop` only, [through the hub](hub.md#runners).

| Action | Say | Does |
| --- | --- | --- |
| `screenshot` | *"take a screenshot of screen 2"*, *"capture l'écran 2"* | Saves the screen (1 to 3, the first by default) in `Pictures\Screenshots` |
| `clipboard_read` | *"read my clipboard"*, *"lis mon presse-papier"* | Shows what you copied: text, file paths, or a picture saved in `%APPDATA%\ClaireChan\captures` |
| `clipboard_write` | (tool only) | Puts text in your clipboard for you to paste |
| `move_to_screen` | *"va sur l'écran 2"*, *"move to screen 2"*, or *Next screen* in the tray menu | She stands in the bottom-right corner of that screen from then on |
| `meeting_start` | *"transcribe the meeting"*, *"transcris la réunion"* | Writes everything the PC plays and your microphone hears into `Documents\Transcriptions`, one timed line per sentence, from the Windows default devices or `meeting_microphones` and `meeting_speakers`. Only `meeting_stop` or *Quit* ends it: after a restart or a crash she goes on into the same file, within 10 minutes |
| `meeting_stop` | *"stop the transcription"*, *"arrête la transcription"* | Closes that file, which the hub's [meetings page](hub.md#meetings) shows with a report. With `meeting_diarization = true`, as an experiment, a copy beside it names the speakers of the PC's lines, told apart by NVIDIA's [Nemotron 3 Diarization](https://huggingface.co/nvidia/Nemotron-3-Diarization) (OpenMDW 1.1, up to 8 voices) run on the CPU by NVIDIA's [NeMo-Speech.cpp](https://github.com/NVIDIA/NeMo-Speech.cpp) (Apache 2.0), both downloaded the first time (110 MB) |
| `conversations` | *"mes conversations"*, *"list the conversations"*, or the tray menu | Lists your conversations, newest first, the one your voice talks to marked, then those you pinned on the hub, sister sessions included |
| `new_conversation` | *"nouvelle conversation sur la météo"*, *"new conversation"* | Starts a conversation, which your voice talks to from then on. Without a title, it takes the first words of your first request, then on a hub the title Claude Haiku writes from its subject |
| `switch_conversation` | *"reprends la conversation 2"*, *"passe sur la conversation des tests"* | Your voice talks to that conversation, picked by its number or its title, while the others go on. She tells you when one of them ends its turn |
| `rename_conversation` | *"renomme la conversation en refonte du menu"* | Renames the one your voice talks to |
| `stop_all` | *"stop everything"*, *"arrête tout"* | Drops the queued commands and stops the running request. With `remote_control = false` and no background agent, the session goes on. Otherwise the request and its agents are killed and the session starts again on the same conversation |
| `restart_app` | *"restart yourself"*, *"relance-toi"* | Quits and starts the whole app again on the same conversation |
| `model` | *"switch to Opus"*, *"passe en Sonnet"* | Selects the calling conversation's next model. Changing providers requires confirmation |
| `compact` | *"compacte la conversation"* | Compacts the conversation with Claude Code or Codex. An MCP request waits for the calling conversation's reply and is cancelled if the turn fails. |
| `context` | *"show me the context"*, *"le contexte"*, or the tray menu | The calling session's context usage, from Claude Code or the latest Codex token count |
| `plan_usage` | *"my usage"*, *"mon usage"*, or the tray menu | The calling account's quota windows and reset times |
| `agent_progress` | *"il en est où ?"*, *"agent progress"* | What the calling conversation's agents and Codex sisters work on: running or finished, its age, its tool calls and the last one |
| `tell_assistant` | (tool only) | Lets a session write to the conversation, on this PC or on another machine of the hub, or the Codex sister session it names, open or not, which reads it as a message of that session, not one of yours. A sister's brief ends on the id of the conversation that started it, which gets what a Codex one answers. A name that is not that of a single conversation sends nothing |
| `child_session` | (tool only) | Starts a `claude --bg` sister session you read in your Code list on claude.ai, and tells you when it has finished from its `rapport.md`, with no turn of the session unless it started it with `wake=true`: it learns the end at its next turn. Only the conversation that started it gets that end, with the path of the report, and chooses what it passes on; when it is gone, only you are told. A ChatGPT conversation is always woken. A sister session may start a Claude one too, when you ask it to, and waits for the report itself. The web app shows it and sends it your messages, which the PC types into it with `claude attach`. Its context panel changes the window a Claude sister compacts at, by restarting it on its conversation. Never stop it with `claude stop`, which removes it from the list |
| `agent_usage` | *"usage des agents"*, *"agent costs"* | What the background agents used over the last day, or the last N days, by model or by conversation: turns, largest context, tokens read from the cache, written to it, uncached and output. Each agent that stops adds a line to `usage.jsonl` next to the config |
| `dream` | *"lance le rêve"*, *"start the dream"*, *"lance un rêve en Fable max avec des lecteurs Opus"* | Starts a sister session that reads what every Claude Code and Codex session did since the last dream and proposes changes to the shared memory, `~/.claude/memory`, as commits on a branch `dream`. The agents that read the sessions for it run on Sonnet unless you name another model, for that dream only. Its `rapport.md` opens on the measures of each engine, model and of the assistant conversation (tokens per task done, corrections, tool errors, edits through the shell) next to those of the last dream, and is in `%APPDATA%\ClaireChan\dream`, a folder to list in `trusted_folders`. While it runs, night falls around her and her pill wears a crescent moon. Once it ends, she asks in her bubble whether to keep what it proposes, with *Keep* and *Drop* buttons for all of it |
| `dream_digest`, `dream_propose`, `dream_done` | (tool only) | For the dream session only: it writes the digest of the sessions, records each proposal, and marks where the next dream starts. When its report leaves problems open that a change of code could settle, a **Repair** sister session starts on the agent model, fixes those it can prove with a test, and leaves them uncommitted with a report in `%APPDATA%\ClaireChan\dream\repair` |
| `dream_replay` | (tool only) | For the dream session only: replays at most 5 past errors listed as TOML files in `%APPDATA%\ClaireChan\dream\replays`, each on a fresh Sonnet session without and with the memory that should prevent it |
| `dream_review` | *"montre les propositions"* | Lists the proposals with their diff |
| `dream_apply` | *"applique la proposition 2"* | Carries a proposal into the memory and pushes it. Nothing reaches the memory without your word |
| `dream_reject` | *"refuse la proposition 2, parce que ..."* | Refuses a proposal with a reason the next dream reads |
| `clip` | *"clip that"*, *"enregistre ça"* | Presses Alt+F10, ShadowPlay's instant replay |
| `mute` | *"mute"*, *"coupe le son"* | Mutes the PC's sound, or unmutes it |
| `timer` | *"set a timer for 10 minutes"*, *"mets un minuteur de 5 min"* | Rings with a chime and a message once the time is up |
| `weather` | *"what's the weather in Lyon"*, *"quel temps fait-il"* | The weather now and for the day, in the city you name |
| `google` | *"Google how to center a div"* (by voice only) | Searches the rest on Google, in the default browser |
| `launch_program` | (tool only) | Opens the program whose Start menu shortcut matches the name |
| `list_windows`, `read_window`, `read_element`, `look_window` | (tool only) | Lists the windows of the programs of the `apps` key, reads what a window shows as numbered elements, reads the whole text of one, or draws the window as a picture, without ever taking the focus |
| `scroll` | (tool only) | Scrolls a column of a page up or down in those programs, and lists what that shows |
| `press`, `fill`, `open_page` | (tool only) | Presses a button or fills a field in the programs of the `apps` key, or opens an address in a new tab of Firefox, then tells what changed in the window. She asks you first, on the PC and on your phone, once per program for the turn of the conversation that asks, and each time for a button that sends, pays, deletes or logs in. She never takes the focus from a game |
| `minecraft_start`, `minecraft_quit` | (tool only) | Starts a Minecraft 26.4.1 test client of its own (`tools/minecraft/`, never your game) with the options, mods and resource pack of your install (`minecraft_install` and `minecraft_packs` in config.toml), or with a pack and options of the session's own for that start, and closes it. Up to five run at once, for sessions testing in parallel, on a hidden desktop at idle priority so they never take your focus or cursor. The fourth and fifth start only while your PC has about 5 GB of memory free, and a session with no client free waits its turn in a queue |
| `minecraft_connect`, `minecraft_disconnect` | (tool only) | Joins a server with a test client, or leaves it |
| `minecraft_state`, `minecraft_chat` | (tool only) | Read the screen, the position and the health of the player, and the chat |
| `minecraft_command`, `minecraft_hold`, `minecraft_look`, `minecraft_move`, `minecraft_click` | (tool only) | Run a command, press a key, turn the player, move the pointer, click in a screen |
| `minecraft_screenshot`, `minecraft_record_start`, `minecraft_record_stop` | (tool only) | Take a screenshot, or film MP4 videos |
| `hidden_screenshot` | (tool only) | Looks at a program the session started from its shell on a hidden desktop of its own, such as VS Code or a browser, so a test never takes your screen, focus or cursor |
| `hidden_click`, `hidden_type`, `hidden_key` | (tool only) | Click, type and press keys in that program, posted as window messages, which a classic menu bar and a game ignore. The sound and the clipboard stay shared with you |
| `hidden_quit` | (tool only) | Closes that program and everything it started |
| `discord_online`, `discord_channels`, `discord_read_channel`, `discord_search` | (tool only) | Tell who is connected, list the channels and threads, and read or search the history your [Discord bot](configuration.md#your-discord-bot) keeps on this PC |
| `discord_attachment` | (tool only) | Shows a picture or a text file joined to a message, and gives the link of any other file |
| `discord_download` | (tool only) | Saves any file joined to a message, 100 MB at most, in a new folder of your downloads, marked as coming from the Internet and never opened |
| `discord_read_dms`, `discord_wait_dm` | (tool only) | Read the bot's private messages with an allowed recipient, or wait for their next one |
| `discord_send_dm` | (tool only) | Writes to an allowed recipient in private, or replies, with files or not. You are asked once per turn and recipient, and each time there is a file, unless you asked for it and trust this recipient |
| `discord_send_channel` | (tool only) | Writes or replies in a channel, a thread or a post, with files or not. You are asked each time, with its name, its server and their ids |
| `discord_create_post` | (tool only) | Creates a post in a forum, with a title, a text, files or not and one of the forum's tags. You are asked each time, with the title, the forum and its server |
| `discord_transcription_start`, `discord_transcription_stop` | (tool only) | Have the bot join a voice channel and write down who says what, or leave it. The text is posted in the chat of the channel, and a copy kept in `Documents\Transcriptions`. You are asked each time, unless the request is [your own](configuration.md#your-discord-bot), and "transcription" alone stays that of the PC |
| `discord_recipients`, `discord_allow_recipient`, `discord_remove_recipient` | (tool only) | List the allowed recipients, add one by their exact id and username once you agreed, or take one off with the messages kept |
| `discord_trust_recipient`, `discord_distrust_recipient` | (tool only) | Let what you ask to send to an allowed recipient go without another question once you agreed, or have you asked again |

## Tool matrix

The *Tools* submenu of her tray menu switches the groups above on and off: a switch per themed group, then per group of actions in it, then a list of its tools.
A group switched off leaves her tools and her phrases at once, the session being told its tools changed; the switches below it are kept and apply again once it is back on.
*Her session* and *Conversations* never go off.
The *Discord* tools are offered only while the bot is on, those of the voice channels only with *Voice transcription* too, and only to the conversations of this PC: never to sister sessions nor to the other machines.

The MCP servers you added to Claude Code (a browser, the claude.ai connectors...) are in the matrix too, each with the tools a session of hers showed, in *Other* unless a themed group names them.
A server or a tool switched off is denied to her sessions, her sister sessions and the Remote Control mode by a rule of `permissions.deny` (`--disallowedTools` for a sister), never to your other Claude Code sessions.
Claude Code reads these rules only as it starts, so her session starts again on the same conversation once she has nothing running.

The switches live in `%APPDATA%\ClaireChan\tools.toml`, absent until one is switched off. It also declares themed groups of your own, as the docstring of `matrix.py` shows.

A package installed beside ClaireChan adds a group through an entry point, see [CONTRIBUTING.md](../CONTRIBUTING.md).

