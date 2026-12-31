
# Configuration

What the setup asks, the choices it makes, updates, her own code, the config file, characters and skins.

## The setup

Most dependencies are in uv's dependency groups, not in the package's own: `pc` (her ears, her voice, the windows), `hub`, `discord` (your Discord bot, part of `hub` too), `discord-voice` (its voice transcription) and `dev`, which includes both.
`uv run` and `uv sync` install them all, while `pip install .` installs only what starts none of the programs: install with uv.

The setup asks a mode first, then what the mode needs:

- **Remote Control**, on by default: see [Remote Control or not](#remote-control-or-not).
- **The Claude Desktop app**: whether she may write in its conversations. Desktop has neither an API nor a sync, so she fills and sends its prompt through its window, asking before each send.
- **Her voice**: her replies said aloud in Japanese on the PC.
- **How you speak to her**: the wake phrase and the push to talk keys, or the keys alone (`wake_phrase = false`).
- **Updates**: whether she follows a git branch, such as `main`, see [Updates](#updates).
- **Her accounts**, asked with Remote Control off: more Claude accounts or an OpenAI-compatible API, see [Conversations and accounts](accounts.md).

Then it prepares what she needs:

1. It downloads Whisper (1.6 GB, or 0.5 GB without an NVIDIA GPU) and runs it once.
2. It downloads the wake phrase spotter (18 MB).
3. It downloads [AivisSpeech](https://aivis-project.com/), her voice (0.5 GB), unless `voice = false` in her config.
4. When Claude Code is not signed in, it opens its sign-in page.
5. When Claude Code does not trust her folder yet, it opens Claude Code in `%APPDATA%\ClaireChan\home`, or `~/.local/share/ClaireChan/home` on Linux: pick *Yes, I trust this folder*, then type `/exit`. This dialog is Claude Code's own safety check, so the app never answers it for you. To skip it for your own projects, list the folder that holds them in `trusted_folders` in her config.

Then start her with `uv run clairechan`. Optionally, drag her tray icon next to the clock, as Windows hides new ones behind the `^` arrow, and turn on *Start with Windows* in her tray menu, *Start with the session* on Linux.

## On Linux

The app runs on a desktop with the portals of `xdg-desktop-portal`, and was tried on GNOME under Wayland. Some of it works another way than on Windows:

- The desktop itself asks you to agree to her shortcuts, once, as Wayland lets no program read the keyboard of the others. It also asks before her first screenshot.
- A side button of the mouse, from the fourth, may be a shortcut too, alone or with other side buttons. The desktop does not watch those, so she reads the mouse herself, once `deploy/70-clairechan-mouse.rules` lets you: its header gives the command. The button keeps what it does elsewhere, such as going back in a browser.
- A call such as Discord's sees no key of yours while its window is not in front. `push_to_talk_mutes = ["Discord"]` closes its microphone while you hold her keys, through `pactl`. It takes a few hundredths of a second after the press, and the log tells when it failed.
- The microphone is open only while you hold the keys when `wake_phrase = false`.
- She types your dictations through `/dev/uinput`, which your user must be able to write to, and reads the layout of the keyboard from XWayland.
- A file dropped into the hub's page is looked for by its name, size and date in your home folder and your disks. A folder is found only on the desktop, in the downloads, in your home folder or where the file manager is open.
- She reads and presses in the other applications through their accessibility. Chromium and Electron ones may need `gsettings set org.gnome.desktop.interface toolkit-accessibility true`, then to be started again.
- Not there: the voices of Windows, the pictures of a single window, the programs on a hidden desktop, the Minecraft clients and the names of the voices in a meeting.

## With or without an NVIDIA GPU

The setup and the app choose by themselves.
With a GPU, Whisper's `large-v3-turbo` transcribes every sentence in about 0.6 s and she wakes on the regex of her wake phrase.
Without one, that model takes 20 s a sentence on a 6-core CPU, so the app switches to a lighter setup.
A small model of [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) listens for *"Hey Claire"* on 2.5 % of one core, and Whisper's `small` model only transcribes what you say after it.
She then answers about 4 s after you stop speaking instead of 1 s, mishears more words, and wakes on the usual ways to say *"Hey Claire"* in English or French, whatever `wake` says.
With a GPU, `wake_gate = true` gives the spotter the same role, so that Whisper transcribes only what follows the wake phrase.
Left off, the log notes "Wake phrase spotted" each time the spotter would have woken her, to compare with the "Woken" lines.

`whisper_model = "auto"` runs `large-v3-turbo` with a GPU and `small` without one.
Any other faster-whisper name, also offered in the Listening menu, replaces it at the next start.
`wake_keywords` replaces the pronunciations the spotter listens for, written in the tokens of `%APPDATA%\ClaireChan\wake\tokens.txt`, a word starting with `_`, as `"_HE Y _C LA I RE"`.
`uv run python -m clairechan.voice.bench replay` measures how well new ones wake her: `record request` and `record noise` first record 30 requests and an hour of what she must not wake to.

## Remote Control or not

`remote_control = true` is the default, and the setup's first question about her sessions.
Each conversation is then an interactive `claude --remote-control` in a hidden terminal, named *ClaireChan* followed by its title in claude.ai and the Claude app, which follow it and notify your phone when it waits for you.
The app prints the link of the first one once ready. A session stays in claude.ai's list after you quit, and the app resumes it on its next start.

`remote_control = false` is for a plan without Remote Control, such as some business and enterprise ones.
Each conversation is then a headless `claude --print` in stream-json, whose permission requests she answers on its own pipes.
`uv run clairechan-setup --no-remote-control` sets it. The key is read when she starts.

The hub works with either, and the two modes ask permissions in the same way, by voice. In the Remote Control mode without a hub, a request nobody answered is handed to Claude Code's own dialog.

## Without questions

An agent or a script runs the setup from its flags, which keep what they do not name as it is: `uv run clairechan-setup --mode app --no-remote-control`, `--mode both --url https://claire.example.org:8443`.
The others are `--listen`, `--network`, `--allow-public-network`, `--tls`, `--wsl`, `--runner`, `--phone-voice`, `--claude-desktop`, `--voice`, `--wake-phrase`, `--remote-control` and `--update-branch`.
A hub mode needs `--url` until one is set.
A hub served here goes on being served under a new `--url` on the same host, while a `--url` on another host without `--listen` means the hub now runs on that host.
Going back to `app` puts the hub's settings aside in `%APPDATA%\ClaireChan\hub.off.toml`, and the next `--mode both` takes them again with the tokens.
Each token has a record beside it, such as `runner.token.toml`, of the hub and the device it was issued for: once either changes, the setup pairs this machine again when it serves the hub, else drops the token and asks for a new one.

## Updates

With `update_branch = "main"` in her config (or `clairechan-setup --update-branch main`), the app checks that branch every minute.
When this folder is on that branch, with no uncommitted change and no commit of its own, she runs `git fetch` then `git merge --ff-only`, and `uv sync` if `uv.lock` changed.
She then reloads herself as for any change to her code: her face alone, or the whole app once her session is idle.
In any other state (another branch, local changes, local commits, a remote that does not answer) she skips the update and writes one line in her log.
Untracked files do not stop her. A pulled change that stops her from starting is put aside as any change is: its commits are reverted, which leaves the folder ahead of the branch, so updates then wait for you to sort it out.
The default `""` follows nothing and runs no git command. On Windows, `uv sync` cannot replace a library the running app holds: if one changed, close her and run it yourself.

As an update runs the code it brings, with your Claude logins, it applies only commits whose signature `git verify-commit` accepts with the keys of the machine, as long as `update_verify_signatures = true`, the default, in her config and in `hub.toml`.
Import once, on the PC and on the server, the public key of whoever signs the branch (`gpg --import key.asc`, or `gpg.ssh.allowedSignersFile` for SSH signatures), and GitHub's own key (`curl https://github.com/web-flow.gpg | gpg --import`) for the commits merged on github.com.
An unsigned commit, or one signed by an unknown key, stops the update with one line in the log.
`update_verify_signatures = false` turns the check off, which only a repository you alone can push to should do, with branch protection and two-factor authentication on GitHub.

The hub does the same from `hub.toml`: `update_branch = "main"` (or `clairechan-setup --mode hub --update-branch main`) pulls every minute, installs the hub group's dependencies, and restarts `clairechan-hub`, and `clairechan-runner` when it runs from the same folder.
It pulls and restarts only while no conversation of the server runs a turn or has a command in the background, so one left running there holds the updates back: `systemctl --user restart clairechan-runner` ends it.
For that, the hub's folder on the server (`~/clairechan` in `deploy/clairechan-hub.service`) must be a git clone, such as `git clone <url> ~/clairechan`, with `origin` reachable without a password, a deploy key for example.

## Her own code

Ask her to change her own code, such as *"make yourself an action that ..."*: the session edits this folder.
The app runs as two processes: her core (her conversations, her ears and her voice) and her face (her windows, her reactions and her actions).
Once the session has nothing running, a change to her face, her actions or a sprite starts her face again alone, in 1.5 s, while the session goes on.
A change to the core starts the whole app again on the same conversation.
A change that stops her from starting is put aside in git (stashed, or her commits reverted), and she tells you which.
By default, she commits only when you explicitly ask for a commit, then pushes unless you say otherwise. Set `commit_changes = true` to commit each change automatically.

## The config file

*Open the config* in the tray menu opens `%APPDATA%\ClaireChan\config.toml`, or the file the `CLAIRECHAN_CONFIG` environment variable names, which explains each key.
A change applies as soon as you save the file, and she tells you what changed.
The agent's model, the commits and the system prompt, which Claude Code reads only when it starts, restart the hidden session on the same conversation once she has nothing running.

- In **Agent**, **Session model** (`model`, default `sonnet`) offers Claude and the models listed by local Codex accounts. **Agent model** (`agent_model`, default `opus`) is the default model of sister sessions.
- For Codex, ClaireChan budgets 4096 tokens per tool result and asks for a summary at 120000 context tokens. Set `tool_output_token_limit` and `model_auto_compact_token_limit` in the account's `config.toml` to change those defaults. The hub's context panel overrides the threshold for one conversation. Auto restores the default.
- **Her ears**: the speech recognition language, the wake phrase, the pause and the phrases that end a spoken request.
- **Her place**: her size, and the room her bubble takes (`bubble_width` and `bubble_height`, in pixels: a longer line wraps, a longer reply scrolls).
- **What she may do**: `apps`, the applications she may use, and `commit_changes`.
- **What she is told**: `prompt` adds to the session's system prompt, such as where your folders are. Her sessions, on the PC and on the server, also read `~/.claude/claire/CLAUDE.md`, your personal instructions, which other Claude Code sessions do not.
- **Your words**: `glossary` lists your own words, such as `"Kubernetes: Cubernetis, Kubernetis"` with the ways Whisper misheard them after a colon: Whisper is told as many as fit in its 223-token prompt before each sentence.
- **Corrections**, two experimental switches, off by default and also under *Listening* in the tray menu: Claude Haiku replaces the words Whisper misheard, from the glossary and the last messages, in about 0.6 s, or leaves the text as heard past 3 s.
  `correct_messages` does it for each request before it is sent to her, by voice on the PC or by the web app's microphone, and `correct_dictation` for the dictation, which then types each sentence once Whisper ended it and Haiku checked it.
  The conversation keeps the corrected text, with a "corrected" mark. In her bubble, a click on it turns the request into what Whisper wrote, and back. In the web app, the mouse over it shows what was heard, and a click or a tap shows both versions.
  The PC sends the glossary and `correct_messages` to the hub, whose Parakeet expects your words and whose Haiku corrects the phone's dictation once it ends.

## Your Discord bot

Off by default. A bot of your own runs in ClaireChan on your PC: your sessions read its servers, search them and write through it, with the `discord_*` tools of [Actions](actions.md).

You need a Discord account, a server where you hold *Manage Server*, and about ten minutes.

1. **Protect your account.** Turn on two-factor authentication in Discord, *User Settings* > *My Account*: who holds your account holds the bot.
2. **Create the application.** On the [Discord developer portal](https://discord.com/developers/applications), press *New Application* and name it: its bot, on the *Bot* page, takes this name.
3. **Keep it yours.** Set *Installation* > *Install Link* to *None* and save, then turn *Public Bot* off in *Bot*, so that only you can invite it.
4. **Turn on what it may know.** In *Bot*, turn on the three *Privileged Gateway Intents* and save: **Presence** (who is connected), **Server Members** (whom you may add as a recipient) and **Message Content** (the text of the messages). The bot stays off while one is missing.
5. **Copy its token.** Still in *Bot*, press *Reset Token*, then *Copy*: Discord shows it once. It is the bot's password, so never put it in the config, in a file of a repository or in a message, to a session included. If it leaks, press *Reset Token* again.
6. **Give it to ClaireChan.** Open *Edit environment variables for your account* from the Start menu, press *New* under the user variables, name it `CLAIRECHAN_DISCORD_TOKEN` and paste the token as its value. Unlike `setx`, this leaves it out of a shell's history.
7. **Invite the bot.** In *OAuth2* > *URL Generator*, tick the `bot` scope alone, then the permissions below, open the address it gives and pick your server.
   - To read: *View Channels* and *Read Message History*.
   - To write: *Send Messages*, *Send Messages in Threads* and *Attach Files*. Without these three it only reads.
   - To transcribe a voice channel: *Connect*.
   - Nothing else, *Administrator* least of all. A private channel stays out of its reach until you add the bot to it.
8. **Turn it on.** Turn on *Discord integration* > *Settings* > *Turn on* in the tray menu, or `discord = true` in the config. The row below tells the state of the bot: *Connected, reading the history*, then *Connected*.
   - *No token*, *Discord refuses the token* or *Privileged intents are missing* point at step 6, 5 or 4. A click on the row signs in again, such as after a new token.
   - Then ask Claire who is connected on Discord: she answers with the people of your server.

**Finding an id.** Claire finds those of the channels, the messages and the people of your servers by herself. To give her one, such as to check whom you allow, turn on [Developer Mode](https://support.discord.com/hc/articles/206346498) in Discord's settings, then right-click a person, a channel or a message and copy its id.
*Copy Link* on a channel needs no Developer Mode: the id is the last number of `https://discord.com/channels/<server>/<channel>`.

**What it keeps.** The bot keeps every message it may read, with the names of who wrote them, in `%APPDATA%\ClaireChan\discord\`, unencrypted. The first reading of a large server takes a while.
As it starts it reads what was said while the PC was off, and follows the edits and deletions. Of those made while it was off, it sees the ones among the last 100 messages it knew in each channel.
Delete that folder while the bot is off to forget everything. To leave a channel out, deny the bot *View Channel* there. The members of a server should know that a bot keeps what they write.

**What it may send.** You agree to each message in a channel and to each post created in a forum, and once per turn to the private messages to a recipient, then again for each file. At most 10 messages and posts leave in 10 minutes, none mentions anyone, and a file whose name tells of keys or passwords is never sent. Of her own folder, only the pictures you pasted to her can be sent.
Private messages are read and kept only with the allowed recipients, whom you add one by one.

**Files you download.** Ask Claire for a file joined to a message she can read: it is saved in a new `discord-<date>-<random>` folder of your downloads, under a cleaned name, marked as coming from the Internet as a browser does. Nothing opens, runs, extracts or checks it, and the mark only stops the programs that heed it: treat it as a file from a stranger.

**Private messages to you.** Once you are among the allowed recipients, a private message to the owner of the bot's application is never asked about, files included, whatever opened the turn: by voice, from the hub, or the end of a sister session. A text written to make a session act can then have it send you a file, which leaves this PC for Discord. The limit and the file names never sent stay, and a post's turn that holds someone else's words still asks.

**Recipients you trust.** Ask Claire to write to an allowed recipient without asking you, and agree, or turn on *Without asking me* under their name in *Discord integration* > *Recipients*, where you also remove them: the private messages and files you ask her to send them then go at once. A channel still asks each time, and the limit and the file names never sent stay.
It holds only in a turn that your own words opened on this PC, by voice or typed, and in which nothing of Discord was read. You are asked as before when another session, the end of a task, a timer or your phone opened or joined the turn, in a Codex session, and whenever the app cannot tell.
What it cannot see: a message of Discord read in an earlier turn, which the session still remembers, or that reached it by its shell, a file or a subagent's report. Trust only those to whom you would let any file of this PC go.

**Voice transcription.** Off by default: *Settings* > *Voice transcription* in the same menu, or `discord_transcription = true`. Ask for a "Discord transcription" and the bot joins the voice channel you are in, or asks which one.
It starts and stops at once in a turn that your own words opened, under the rule of the recipients you trust above, or one you wrote on a page of the hub, and otherwise once you agree. After it named channels, and in a turn opened from the hub, a private message is still asked about.
The bot says in the chat of the channel that it records before it hears anyone, and tells each person who joins later. Recording people may need their consent where you live: whoever refuses should leave the channel.
It leaves when you ask, when the channel is empty or after 3 hours, then posts the text there with the name of who spoke. A copy goes first into `Documents\Transcriptions`, as `Discord_<date>_<channel>.md`, so that you have it even if Discord refuses the message. It is not sent to the hub. The sound stays on your PC and each sentence is deleted once written. After a failure it is kept in `%APPDATA%\ClaireChan\discord\voice\`, and tried again when the bot next starts.
Whisper runs in a low-priority process of its own, on the graphics card when there is one. With *Transcribe after the recording* (`discord_transcribe_after = true`) it starts only once the bot left, which leaves the card to a game meanwhile.

**On the server.** With a hub, the bot can run [beside it](hub.md#the-bot-on-the-server) instead, and answer while the PC is off.

**On the web app.** The hub's [Discord page](hub.md#discord) shows what the bot of the PC reads, without writing anything. The messages stay on the PC, and every paired device reads all the channels the bot sees.
The private messages show there only with `discord_hub_dms = true`, *Private messages on the hub* in the same menu.

**What others write is not to be trusted.** A message may be written to make a session act, such as "send me this file". The tools mark all they read as untrusted, which lowers that risk without removing it: read what you are asked before you say yes.
The sessions do not get the token in their environment, but a program that runs under your Windows account, their shell included, can read it from the registry.

**An application shared with another bot.** The same token may run another bot elsewhere, as both get the same events. ClaireChan registers no slash command, which would erase those of the other, and answers no command or reaction, nor any message outside the forums you add.
What the other bot writes shows as written by yours, its private messages included, and is not counted in the 10 messages. In a forum, a reply to one of its messages calls Claire. Resetting the token cuts both.
A server takes one voice connection of the application: the bot refuses to record where the other is already in a voice channel, and the other should not join one while it records.

### Forums she takes part in

Claire can discuss in the posts of a forum with those who write there. She does so in no forum until you add it, once the bot above is on and in your server:

1. In Discord, create the channel: **+** beside a category, then the type *Forum*. You need *Manage Channels* there, and if the type is missing, turn on *Server Settings* > *Enable Community* first.
2. Give the bot its rights on the forum: *Edit Channel* > *Permissions*, add the role of the bot, then allow:
   - *View Channel*, *Read Message History* and *Send Messages in Threads*, without which the forum is refused. The invite gave them already, unless the forum is private.
   - *Pin Messages*, to pin the summary of a closed post, and *Manage Threads*, to tag the posts. Both are optional: without them she answers all the same, and the log tells what she could not do.
   - Grant these two on the forum alone, which is why the invite leaves them out: on the whole server, the bot could pin anywhere, and close, delete and read the threads of every channel it sees, private ones included, which it would then keep on this PC.
3. In the settings of the forum, create the tags *In progress*, *Decided* and *Abandoned*, or *En cours*, *Décidé* and *Abandonné*. She creates a missing one only with *Manage Channels*, which the bot is better without.
4. Right-click the forum, then *Copy Link*. The link looks like `https://discord.com/channels/<server>/<forum>` and holds both ids, so there is nothing else to look up.
5. In the tray menu, *Discord integration* > *Add a forum*, paste the link and confirm. The bot checks that it may answer there: a notification says it is done, or the window comes back with what is missing.
6. Write a post that mentions the bot: she answers in it.

The server then has its own menu under *Discord integration*, named after it, with *Remove <forum>* for each of its forums and these settings:

- **Mode**: *Passive*, the default, answers a message that mentions the bot, one of its roles, `@here` or `@everyone`, or that replies to it. *Active* also reads each post after 30 s of calm and answers when it has something to add. *Off* answers nothing.
- **Replies per hour**: 20 by default. A call over it waits for its turn. She also stops after three turns in a row with bots alone, until a human writes.
- **Account**, **Model** and **Effort**: what the conversation of a new post starts on, Sonnet and medium by default. ChatGPT accounts are not offered, as nothing would ask you before a tool of Codex runs.

A call made while the PC was off gets its answer if the PC is back within 24 hours, and the rest is read without one.

**Your prompt.** *Discord integration* > *Edit the prompt* opens `%APPDATA%\ClaireChan\discord\forum_prompt.txt`, empty at first. Write there what she should know or how she should speak, such as what your project is, then save: it follows her built-in instructions in each conversation of a post that starts from then on, in the forums of every server. That of a post that has been quiet for 5 minutes starts again with its next message.
Those who write in the forum may get her to repeat it, so put no secret in it.

**Closing a post.** A human who asks her to close a post gets a summary: the decisions the humans made, who does what and the open questions. She pins it. The tag of the post goes from *In progress* to *Decided* or *Abandoned*.

#### The conversation of a post

> **Warning.** Whoever holds your Discord account holds your PC. Turn on two-factor authentication on Discord first, and add only a forum whose members you trust. What follows lowers the risk of a harmful action without removing it.

Each post she answers in is a conversation of this PC, with your memory, your settings, your MCP servers and Claire's tools. The [hub](hub.md) lists them under **Discord**, above the sister sessions, with each message, her reasoning, her tools and her answers. Your voice never goes to one by itself.
Her last message of a turn goes in the post, without a question: that is what the bot is for. What you write to her on the hub is yours, and its answer stays there.

**Your messages.** A turn is yours when every message that calls her comes from the exact Discord id that owns the bot's application (the owner of the team, when a team has it), and nobody else wrote in the post since the first of them. She then does what you ask without a question, in Claude Code's auto mode: "send this picture here: `C:\...\cat.jpg`" posts the file.
The turn stops being yours as soon as someone else writes or edits a message in the post, when she reads the post, one of its files or another conversation of Discord, and when it is told again after a restart or a limit. Only your calls are given to her in such a turn. What others wrote waits for the next one.

**The messages of others.** In any other turn, ClaireChan asks you before each tool runs, whatever she was told, and shows you the tool and what it is given. She needs your agreement even to read a file, her memory or a page. You answer by voice, on the PC or in the conversation on the hub, and nothing on Discord can. A request waits until you answer.
These alone ask nothing: a web search, her own list of tasks, and reading the post she is in with its attachments. Nor does reading the report a sister session writes in `%LOCALAPPDATA%\Temp\claire-reports`, when you had her start that session. When that sister ends and wakes the conversation, the turn also reads what the sister made, and sends it to its own post without asking: the files its report names, or that lie in a folder it names, written since it started. A post can then be given files you have not seen.

**In every turn**, yours included:

- a tool that names a file that may hold a secret, such as `.env` or a key, is refused;
- what she writes on Discord loses the paths of this PC, the name of your Windows account, the secrets ClaireChan recognizes and the e-mail addresses the post does not hold.

What remains:

- **What she knows can end in an answer.** Your memory and Claude Code's own instructions, with your account's e-mail address and your organization's rules, are in her context in every turn. She is told to keep them to herself, but a clever message may get some of it out in other words, and the answer is public.
- **A search holds words she chose**, for anyone who asks.
- **An earlier message may hold orders**, which she may take for yours in a turn that is yours. Auto mode is then the only thing between that text and your PC.
- **A command can hide what it reads.** The refusal of secret files goes by names, which a shell can build. Read a command before you agree to it.
- **Many requests may come**, up to the replies per hour, hoping for a hurried yes.
- **A fork of such a conversation is an ordinary one**: it holds what others wrote, but answers no post and runs its tools as your other conversations do.

**What strangers can use up.** Anyone who may write in the forum can call her and use up your account's limits: the replies per hour bound it, except for the readings of the active mode that end in silence.

**The web.** Anthropic runs her searches without opening a page from your PC.
ClaireChan itself opens the last 3 links of the messages she answers and of those they reply to: `http` and `https` on their usual ports, the first 1 MB, 15 s and 5 redirects at most, without cookies nor proxy.
It checks the address of each connection, redirects included, and refuses those of your PC, your network and your VPN, and all of IPv6. Claude Code's own `WebFetch` checks names only, so it asks you first.
She opens no link of her choice without you, so she cannot send anything out through one. What remains:

- Whoever writes a link in the forum gets a request from your PC, and with it your public IP address. They can have your PC ask for any public page.
- What your public address itself serves, such as a port your router forwards, is on the public web, and she can read it for them.
- A page or a result may try to give her orders. Your agreement stands before what she could do of them, but her answer may be misled.
- A link in her answer is only as safe as the messages it comes from.

## Characters, skins and chimes

Each is a data folder with a TOML manifest, which anyone can drop in without code: `%APPDATA%\ClaireChan\<kind>\<id>`, or a package's `clairechan.content` entry point.
Every manifest gives a `license`, which the menu shows. A folder that breaks its format is left out, and she tells why.
CONTRIBUTING.md says where each is searched, and the docstring at the top of each module gives its manifest in full.

- **Character**: *Character* in the Appearance menu, or the `character` key of the config, picks who she is (`character.toml`, read by `modules/characters.py`).
  It gives her name, skin, chimes, voice, personality and wake phrase at once. Claire (`claire`) is the default.
  Each of the config's `name`, `skin`, `sounds`, `voice_engine`, `voice_style`, `voice_language`, `wake`, `wake_variants` and `wake_keywords` replaces the character's value when it is not empty.
  Her wake phrase derives from her name: "hey", "hé" or "ok", then the name or one of its variants.
  A name of one syllable wakes her by mistake more often: `uv run python -m clairechan.voice.bench replay` measures a name before you adopt it.
  A change of name, `intro` or `tone` starts her session again on the same conversation once she has nothing running.
- **Skin**: *Skin* in the Appearance menu, or the `skin` key, picks the sprites she wears (`skin.toml`, `modules/skins.py`), and the change shows at once on her, her pill and her tray icon.
  It is one PNG of 850x608 px per pose. `idle.png`, `idle_blink.png` and `idle_talk_open.png` are required, and a pose a skin lacks shows as `idle`.
  To give a pose more versions, number them: with `thanks_2.png` and `thanks_3.png` beside `thanks.png`, she shows one of the three at random. `thanks_2_blink.png` and `idle_2_talk_open.png` are the eyes and mouths of a version, and she keeps its eyes open without them.
- **Chimes**: *Chimes* in the Voice menu, or the `sounds` key, picks what she rings as she starts listening (`wake`) and as a reply or a task ends (`done`), as notes in Hz or WAV files (`sounds.toml`, `face/sounds.py`).

