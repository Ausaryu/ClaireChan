
# The hub and the phone

A hub on your network keeps her conversations, serves the web app for your phone, and gives each conversation to a machine.
A hub or a runner runs on Windows, WSL or Linux. A hub that serves your devices needs a name that points to its machine, a certificate for that name, and a private network or a VPN.

## The app with a hub

The hub keeps every conversation, serves the web app, and gives each conversation to a runner: the PC while it is on, else the server.
A runner always connects out to the hub, so the PC opens no port.

```mermaid
flowchart LR
	phone((Phone or laptop)) -- web app over HTTPS --> hub[Hub]
	terminal((claire in a terminal)) -- hooks --> hub
	subgraph pc [PC]
		app[ClaireChan] --> ccpc[Claude Code]
	end
	subgraph server [Server]
		runner[clairechan-runner server] --> ccsrv[Claude Code or Codex]
	end
	subgraph wsl [WSL]
		runnerwsl[clairechan-runner wsl] --> ccwsl[Claude Code]
	end
	app <-- WebSocket, runner pc --> hub
	runner <-- WebSocket --> hub
	runnerwsl <-- WebSocket --> hub
```

Run `uv run clairechan-setup --mode both`. It asks whether the hub runs on this PC or elsewhere.

- **Here**: it asks the addresses the hub listens on, the networks it answers, and the folder of its certificate, `fullchain.pem` and `privkey.pem` for the name of the URL you give. It pairs the PC's runner and its terminal itself.
  The app then serves the hub beside itself once the certificate is there, starts it again when it stops, and logs to `%APPDATA%\ClaireChan\hub.log`.
- **Elsewhere**: it asks the hub's URL and the token that `clairechan-hub pair pc --role runner` prints on the hub's machine, hidden as you paste it.

Then `uv run clairechan-hub pair phone --qr` shows a QR code for the phone, see [The web app](#the-web-app).

The hub answers only the networks of its settings, `hub.toml` in her data folder, never the whole Internet, and only devices that show a token.
Without `--network`, the setup takes the /24 of each private address the hub listens on (10/8, 172.16/12, 192.168/16, the 100.64/10 of CGNAT and Tailscale, IPv6's fc00::/7), never that of a public one.
A public network is accepted only once confirmed, or with `--allow-public-network` without a terminal, and `0.0.0.0/0` or `::/0` never.
A page that stays empty over an OpenVPN tunnel, from a phone on mobile data, means its large packets get lost: `mssfix 1300` in the server's OpenVPN config makes them smaller.

On the PC, the app is itself the `pc` runner once `%APPDATA%\ClaireChan\runner.token` exists.
Her spoken conversations then show live on the phone, which can go on with them, and a permission is answered by voice or on the phone, whichever comes first.
A call that auto mode blocked can be allowed once from the phone.

## The hub alone on a server

On a Linux server, in a git clone of this repository (updates need one):

```bash
uv sync --no-default-groups --group hub
.venv/bin/clairechan-setup --mode hub --url https://claire.example.org:8443 --listen 10.8.0.1 --network 10.8.0.0/24
.venv/bin/clairechan-hub pair pc --role runner   # the PC's token, which its setup asks for, hidden
.venv/bin/clairechan-hub pair phone --qr         # a QR code for the phone
cp deploy/*.service ~/.config/systemd/user/ && systemctl --user enable --now clairechan-hub clairechan-runner
```

- `--url` is where your devices reach it, `--listen` an address it binds, `--network` a network it answers, `--tls` the folder of its certificate (`~/.local/share/clairechan/tls` by default).
- `--runner` has the server run conversations too, on its own Claude accounts, and pairs its `server` runner. The `clairechan-runner` unit then runs it.
- The units in `deploy/` run the hub, the server's runner, and an optional AivisSpeech Engine.
- A server nobody signs in to takes each Claude account through a token of `claude setup-token`, named by `token_file` in `accounts.toml`.
- On the PC, `uv run clairechan-setup --mode both` then asks for the hub's URL and the PC's token.
- A [package](../CONTRIBUTING.md#packages) installed there with `uv pip install --python .venv <folder>` extends the server's runner. Updates keep it, but `uv sync` run by hand removes it without `--inexact`.

### Dictation from the phone

The microphone of the web app writes what you say as you say it, with NVIDIA's [Parakeet TDT 0.6b v3](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3) (CC-BY-4.0) on the hub's CPU: French, English and 23 other European languages.
The hub downloads it on its first start, 490 MB to `dictation/` in her data folder, with [Silero VAD](https://github.com/snakers4/silero-vad) (MIT, 0.6 MB) so that silence and noise write nothing, and keeps both in memory.
Parakeet cannot be told a language, so French with English words in it can come out partly in English.
While the PC is connected, its Whisper writes the finished dictation again, in the language of her ears, which takes about a second.
It expects her name, the Claude models' names and the words of the PC's `glossary`.

### Calls

The telephone in the header of a conversation, or of a sister session, starts a voice call about it, from any browser.
Talk as you would to a colleague: she answers when you pause, you cut her off by talking over her, and "mm-hmm" does not.
Claude Sonnet talks with you, on the first Claude account of `accounts.toml`, and knows the history of the session. It hands your requests to the session, which works meanwhile, and tells you aloud what came of them.
Permissions and Claude's questions are still answered on the screen.
Say goodbye to hang up, or press the red button. What you both said stays in the conversation, and the session is told it with your next request.

- The sound goes to your hub only: Parakeet and Silero VAD hear you, and [Piper](https://github.com/OHF-Voice/piper1-gpl)'s voices siwis in French (CC-BY 4.0) and kristin in English (public domain) speak, on its CPU. The hub downloads them on its first start, 65 MB each to `voices/`.
- She answers in the language you speak, French or English, each line said by the voice of its language. Without headphones, a phone that does not cancel her voice from its microphone well may have her cut herself off: turn the volume down.
- Her voice goes lower when the microphone hears one over it. The speaker button beside the mute keeps it at the same volume, best with headphones, as it also turns off the echo cancellation. A muted microphone never lowers it.
- A conversation has one call at a time: calling it from another device moves the call there. The hub takes its updates once nobody is on a call.

### Her voice on the phone

With `voice = true` in the server's `hub.toml`, the phone says her replies in her Japanese voice, as the PC does, for every conversation, those the server runs while the PC is off too.
While the phone's "read aloud" box is ticked, the hub translates each reply of the open conversation with Claude Haiku, on the first Claude account of `accounts.toml`, and has [AivisSpeech Engine](https://github.com/Aivis-Project/AivisSpeech-Engine) say it on the server's CPU.
Without `voice`, or while the engine does not answer, the phone reads the reply in its own voice, and no reply ever waits for the sound.
With a hub served on the PC, `--phone-voice` of the setup asks the same for an engine on that machine.

AivisSpeech Engine 1.3.0 ships a build for Linux x64 that runs on the CPU, without Docker ([releases](https://github.com/Aivis-Project/AivisSpeech-Engine/releases/tag/1.3.0)).
It needs about 1.5 GB of free memory, and its first start downloads a BERT model of about 650 MB.

```bash
# On the server, as the user that runs the hub
sudo apt install p7zip-full curl
mkdir -p ~/aivisspeech && cd ~/aivisspeech
curl -LO https://github.com/Aivis-Project/AivisSpeech-Engine/releases/download/1.3.0/AivisSpeech-Engine-Linux-x64-1.3.0.7z.001
# The SHA-256 GitHub gives for this release's file: a download that does not match stops here
echo "9c588e6cf82d12b5d6de1bd4c7efcb51c349a42568bb2bf736e5893a42a851d0  AivisSpeech-Engine-Linux-x64-1.3.0.7z.001" | sha256sum -c -
7z x AivisSpeech-Engine-Linux-x64-1.3.0.7z.001 && rm AivisSpeech-Engine-Linux-x64-1.3.0.7z.001   # gives Linux-x64/run
# Her voice, Mai, in the folder the engine reads its voices from
mkdir -p ~/.local/share/AivisSpeech-Engine/Models
curl -L -o ~/.local/share/AivisSpeech-Engine/Models/e9339137-2ae3-4d41-9394-fb757a7e61e6.aivmx 	"https://api.aivis-project.com/v1/aivm-models/e9339137-2ae3-4d41-9394-fb757a7e61e6/download?model_type=AIVMX"
# The SHA-256 of its version 1.0.0, the checksum AivisHub lists for it (model_files of /v1/aivm-models/e9339137-...)
echo "eca53a500a70746f649572ec186d3b98665606b13e8e8e648f9b10fa8c0000c4  $HOME/.local/share/AivisSpeech-Engine/Models/e9339137-2ae3-4d41-9394-fb757a7e61e6.aivmx" | sha256sum -c -
cd ~/clairechan && cp deploy/aivisspeech.service ~/.config/systemd/user/ && systemctl --user daemon-reload
systemctl --user enable --now aivisspeech   # the first start takes a few minutes
curl -s http://127.0.0.1:10101/speakers     # the "id" of Mai's style, for voice_style
```

Then add to `~/.local/share/ClaireChan/hub.toml` the lines below and run `systemctl --user restart clairechan-hub`.
`voice_style = 0`, or no `voice_style`, takes the first style the engine offers.

```toml
voice = true
voice_engine = "http://127.0.0.1:10101"
voice_style = 888753760   # the id /speakers gave
```

The unit runs the engine at a lower priority (`Nice=10`) on two threads, and listens on `127.0.0.1` only: the hub serves the sound to paired phones, never the engine itself.

## Runners

A runner runs the conversations the hub gives its machine, each a headless Claude Code (`claude --print`), or a Codex session for an account of `engine = "codex"`.
It connects out to the hub over a WebSocket, with the token of `clairechan-hub pair <machine> --role runner`, kept in `runner.token` of its data folder or in `CLAIRECHAN_TOKEN`, and the URL of its `hub.toml`.
It needs no display.

A Linux machine takes one of two clients:

- **The PC you sit at** runs the app, `uv run clairechan`, as on Windows: her face, her voice, the files dropped into the page. It is the machine `pc`.
- **A machine that only works**, a server, WSL or a development box, runs `clairechan-runner <name>`, which needs neither a desktop nor a sound card.

Only `pc` gets what needs a desktop, such as the dropped files. Rename a PC that was paired under another name, and never run both clients on it at once.

| Where | How |
| --- | --- |
| The PC, with the app | Nothing to start: the app is the `pc` runner once `runner.token` exists. |
| The PC, without the app | `uv run clairechan-runner pc`. Never together with the app, as both are named `pc`. |
| WSL, beside the app | `wsl = true` in the PC's `hub.toml`, or `clairechan-setup --mode both --wsl`. The app then starts the `wsl` runner in WSL's default distribution, on this same copy of the code, at low priority, and stops it when it quits. |
| A Linux server | `clairechan-setup --mode hub --runner`, and the `clairechan-runner` unit of `deploy/`, or `clairechan-runner server`. |

WSL needs, once:

1. uv: `curl -LsSf https://astral.sh/uv/install.sh | sh`.
2. The token of `clairechan-hub pair wsl --role runner` in `~/.local/share/ClaireChan/runner.token`, with mode 600.
3. A `hub.toml` next to it holding the hub's `url`.

The WSL runner logs to `%APPDATA%\ClaireChan\wsl_runner.log`.

While the PC's app is connected, the conversations of the other machines call some of its actions as tools: the groups `screen`, `everyday`, `desktop` and `keys` of [actions.md](actions.md).
They act on the PC, within its tool matrix and its `apps` key, and `press` and `fill` ask you on your phone when they would ask on the PC. A Codex conversation has neither of these two.
An action that `private_tools` names is not offered, as it would keep the conversation on its machine. A tool switched on reaches a conversation at the next start of its session.

## The web app

On a network the hub answers, `clairechan-hub pair phone --qr` prints a QR code that opens the hub's URL with its token, kept after the `#` and never sent to the server.
Add the page to the home screen to install Claire as an app. It:

- lists live conversations under their day and searches their titles, prompts and replies. Select an excerpt to jump to the message. Scroll up and choose **Load earlier messages** to read older turns. The bin of a day deletes its conversations, after listing them;
- lists first, above the conversations, what waits for you, the longest waiting on top: a permission or a question, a reply you have not read on any device, a turn that failed, and a terminal that asks something;
- shows under **Terminals** the `claude` and `codex` sessions you start by hand on every machine with a runner, those of the last 7 days included: at work, waiting for you, open or closed. A press reads the last steps of one on its machine, of which the hub keeps nothing. **Continue here** makes it a conversation. While its terminal is still open, Claude Code goes on with a copy, so that the terminal keeps its own. Codex does not tell whether a terminal holds a thread, so close it first, and its ChatGPT account must be signed in on that machine;
- names each new conversation by its subject, which Claude Haiku writes once from the first exchange. A name you give stays;
- switches the PC's push to talk to the selected conversation with **Assistant**. Close a terminal holding the same Codex thread before speaking. Select **Assistant** again to detach;
- zooms a picture opened full size with the wheel or two fingers, a drag moving around it, and a click giving it its own size back before the next one closes it;
- shows, on that picture, where its file lies when a session read it or a reply linked it. For a file of the PC, pressing the path selects it in the PC's File Explorer;
- plays a video a message names (mp4, webm, mov, m4v), read from its machine as you watch or seek: its button shows once the machine has the file. A name without its folder is looked for in the conversation's folder, then in the places its messages and commands named, those naming the file first;
- opens a page a message names (html) full screen, the same way. The page holds all it shows, as it reaches neither the hub nor the network. Its script may call `parent.postMessage({ answer: text }, "*")` to close it and put the text in the message box, for you to send, and `parent.postMessage({ keep: text }, "*")` to find the text again after `#kept=` in its address the next time it opens on that device;
- takes text, or a dictation: a tap on the microphone shows the sound and the words as you say them, ■ puts them in the message box to correct before sending and the arrow sends them at once. A press held dictates until released. Enter sends and Shift+Enter makes a new line. On a phone's or a tablet's screen keyboard, Enter makes the new line and the arrow sends;
- asks for permissions with yes and no, and Claude's questions as lists in the order of her bubble's. Allowing a tool that writes or runs a command asks to confirm first;
- shows the accounts' usage, one line each on a tablet until a tap unfolds it, and reads the replies aloud when that is ticked;
- offers, under a turn a plan's limit ended, to try again, to pick another model, or to go on by itself once the limit resets. The hub then sends "Continue." a minute after the reset, the page closed or not, unless you write first. **Continue by itself once a limit resets**, in the settings, does it for every conversation;
- keeps each message until a session has it, and says on it where it waits: on the device while the hub is out of reach, then on the hub while the machine is away, the turn runs or the session restarts. It then goes out by itself, once. A session cut before it answered is told the message again. After a second cut the message is put on hold, as it may be what stops the session: **Send now** sends it again;
- writes **Not read yet** on a message Claude Code keeps for later in its turn, until it reads it. Codex conversations do not have it;
- shows a text as the model writes it, in the conversation open on the screen: a few words at a time for Codex and for the conversations a runner holds, a line or a few for the PC's own, the sister sessions and `claire`. Each piece unrolls over a second and a half, its words fading in, or shows at once when the device asks for less motion. A text cut by **Stop** stays as far as it went. The machines send these pieces only while a page shows the conversation, and nobody keeps them: the history gets each text once whole;
- shows under a working conversation the time of its turn, the tokens written, its steps and what still runs. For the PC's own Claude conversations the tokens grow during a reasoning too, and the line turns red with **Nothing received for** once the model has sent nothing for 30 s. **Run in background**, beside it once a command or an agent has kept the turn waiting for 3 s, leaves it running and lets the turn go on, with the messages that waited for it. Codex conversations do not have it. Press that line, or **Background commands** in the header, for the shell commands Claude Code left in the background: each with its status, time and output, the last 200 kB of it, and of the file it redirects to. The page names a command, never a path: the machine serves only the files of that command. Codex conversations list none;
- shows a tab for each plugin installed beside the hub (`clairechan.hub` entry points, see `clairechan.api.hub`), with what of it waits for you. A plugin may also show a panel beside the conversations it names, in the place of the context: open at once where the page is wide, and behind its button in the header elsewhere;
- lists under **Background commands**, in the menu below the sister sessions, the commands that run in every conversation, each with its time, its state and its conversation. Press one for its output. Unfold the section for the last 20 that ended, among the 10 conversations changed last. The page asks the machines for them only while the menu shows, and again when their number changes or a turn starts or ends;
- opens a **Terminal** beside a conversation, in the place of the context, on the machine that holds it and in its folder: type there what only you can, such as the password of `sudo`. Drag its left edge to widen it. The button that opened it hides it: it goes on, and shows what it printed once opened again. Its cross ends it, as `exit` does. Any device paired as a client may open one. Each conversation has its own, which stays open beside it when you go to another and back. Ask her for a terminal and she opens it, with her tool `terminal_open`. A session has a command run as root there with `terminal_sudo`: the terminal opens by itself on the command, which runs only once you type your password, asked each time. It closes once the command ended, and she is told its exit code and its output, never the password. Windows machines have no such command;
- keeps Claude's reasoning folded with the tool calls of the turn, a press showing it, when `"showThinkingSummaries": true` is in Claude Code's `settings.json`. Codex gives only the titles of its reasoning, and none for a short one: `model_reasoning_summary = "none"` in its `config.toml` hides them;
- lists what a conversation and the other sessions wrote to each other with **Messages between sessions** in its header: what it received on the left, what it sent on the right, with the reason under a message that did not leave. The name of the other session opens its conversation when the hub has it. Claude's `SendMessage` and what a sister session, Claude or Codex, writes to the assistant are both there. A closed conversation of the PC that a session writes to with `SendMessage` opens by itself to read the message, or once the PC is back, then stays open for a day. An older message may show its first 300 characters only;
- shows the sister sessions of the PC and those started on a runner's machine with `claude --bg`, with their state and their thread, and offers on each what it offers on a conversation, on any machine. A message starts one whose process ended again, as after a restart of its machine, on its session when Claude Code lists it nowhere. Its permissions and questions are asked and answered like a conversation's, and wait without end: it alone is held. Claire tells aloud those of the PC's sister sessions. One started without ClaireChan's settings takes the answer in its terminal, some 10 to 20 seconds later, until its next restart. **Stop** ends its turn and **Run in background** leaves its commands running. The model, the effort, the compaction window and the Claude account each restart it on its conversation. Another account reads the whole context again without the cache, which the page says first above 100,000 tokens, or when no machine measured it;
- lists the conversations of the [Discord posts Claire answers in](configuration.md#the-conversation-of-a-post) under **Discord**, above the sister sessions, a press on the title folding them. Each shows the messages it was given, framed with who wrote them and when, then her reasoning, her tools and her answer. What a member asks waits there for your agreement. What you write there is answered there, not in the post. They run on the PC only, and only their requests notify your devices;
- makes a sister session at rest a conversation like the others with **Make it a conversation** in its header, and a conversation that ran a turn on a Claude account a sister session with **Make it a sister session**: the process that held its session stops, and the other kind resumes it with its model, folder and compaction window. A sister session sent to another machine or to a ChatGPT account becomes a conversation first, as Claude Code keeps a background session on one machine and its Claude accounts;
- makes a sister session a conversation when you ask it to, as in "deviens une conversation", or when you ask another session to do it to the one you name, as in "transforme Tests en conversation". It ends its turn and its background commands first, starts again with the same history, then goes on with the work it had left and reads what you wrote meanwhile. It works for the Codex ones too, whose background commands the change cuts;
- shows the model and effort of a conversation's last turn and picks those of its next ones, with the models offered by the account on that machine. The model menu stays open while you pick, and applies the picks once you leave it;
- gives what it shows an address, which a reload, a bookmark, a copied link or the browser's back and forward open again: `/c/<id>` for a conversation or a sister session, `/live`, `/maps`, `/maps/<id>`, `/tables`, `/tables/<id>`, `/meetings`, `/meetings/<id>`, `/discord`, `/discord/<id>`, `/consumption` and `/settings`. `/` opens the last conversation, and the tab is named after what it shows. A link opens on a paired device only;
- shows how full the context is as a ring on its button, from the last measure when the machine is off. Opening a Claude conversation of the PC whose session is closed measures it again, in some 2 seconds and without a model call. It also offers a way back to the end of the thread, with a dot when a reply or a question arrived below, and wraps the long lines of code at a tap;
- pins a conversation or a sister session at the top of the list, on every device, with the pin its row shows under the mouse or the one of its header. Pinned ones keep the order they were pinned in, and deleting a whole day leaves them;
- renames a conversation in place: a double click on its title in the header, or on its row in the list, turns it into a field with the title selected. Enter or a click elsewhere keeps the new one, Escape the old;
- copies a message of yours, sends it again, takes it back into the message box, forks or rewinds from it, on a right click, the button that shows under the mouse or a long press. The browser keeps its own menu on links, pictures and selected text. **Fork conversation from here** starts a new conversation from before that message and leaves the first one as it was. Sister sessions have none of these;
- **Rewind to here** goes back to just before a message, which returns to the message box, and keeps the whole conversation under "(before rewind)". As in Claude Code, you choose whether the files Claude or Codex edited since go back too, after a list of what changes. A file changed since by something else is left as it is, and so is what commands changed. Each file overwritten or deleted is first copied to `rewound/` in ClaireChan's folder on its machine. A rewind waits for the turn to end and needs the machine connected. Where the session cannot be cut, as for a fork with the machine away, the next reply is told the history as text;
- on a phone, a swipe to the right on a conversation of the list pins, renames or deletes it, and Android's back button closes what is on top before it leaves the app;
- accepts a file or a folder dropped from the PC's File Explorer: for a conversation on the PC, its absolute path goes into the message, which Claude reads in place. For one on the server, a file of up to 50 MB is sent to the hub and its path there put in, a folder being refused, to be zipped first.

Its chart button opens the consumption of every turn of every machine over the last 7, 30 or 90 days, for all machines or the one picked beside: tokens read, written, their cost through the API (a way to compare on a subscription, not a bill), working time, by day, conversation, model, account and machine, and the background agents the PC's usage log holds.
Above them, **Room left** adds up what is left of all the accounts, each counting for the size of its plan, and **Upcoming resets** lists when each window resets.
A conversation whose context passes 150,000 tokens is flagged there, and its thread says so once: each step reads it all again, so a new conversation costs less and resumes faster.

- **Devices**: `clairechan-hub devices` lists them and `clairechan-hub revoke <id>` revokes one. Pairing a name again in the same role revokes the token it had.
- **Tokens**: a phone's token lasts `client_token_days` (30 by default in `hub.toml`, 0 for ever) since it was issued or last renewed, which the page does each day it is opened. Its settings' "Sign this device out" revokes it. Runners and terminals keep theirs, in files of their user only, until revoked.
- **Alerts**: a machine that goes to another account by itself, and a limit that gets past the percentage the accounts change at, then is free again, show on the page and as notifications. **Alerts and limits**, in the settings, turns each off.
- **Notifications**: they tell push services who runs the hub, by its URL without its port or by `contact = "mailto:you@example.org"` in `hub.toml`.

When the PC is back, it takes back at their next prompt the conversations the server took over, never those you put on the server yourself.

## Mind maps

The page's mind map button lists the maps the hub keeps and opens one, edited at once on every device that shows it.
Each map of the list shows drawn small, as it is folded, with its number of ideas, how long ago it changed, how many of its tasks are done, the next one due and the sessions at work on it.
**Import a MindMeister export** takes the `.json` of a map MindMeister exported, with its order, folded branches and notes.
A deleted map waits 30 days in the bin under the list, where it can be restored with its history.

- **Keys**: those of MindMeister. Tab adds a child, Enter a sibling, F2 or typing edits, Delete removes a branch, Space folds it, the arrows move, Ctrl+Z undoes, Ctrl+F finds, Ctrl+0 shows the whole map, Alt+1, Alt+2 and Alt+0 show one level, two or all.
- **Mouse and fingers**: drag the board to move it, the wheel or two fingers to zoom toward the pointer, an idea to put it elsewhere (a finger rests on it first). Shift with the wheel, or a trackpad's two fingers going sideways, move the map. The square on the selected idea's corner sets its width, a double click on it gives the automatic width back.
- **Text**: an idea's title takes Markdown on several lines (Shift+Enter), its links open. Ctrl+V of a picture puts it on the selected idea, Ctrl+V of indented lines adds them as a branch, Ctrl+C copies a branch as such lines.
- **Several ideas**: Ctrl+click or Shift+click adds an idea to the selection, Shift with a drag of the board draws a rectangle, Ctrl+A takes all, and **Select several ideas** in the toolbar's menu does it with a finger. A drag, a style, an icon, a copy or Delete then applies to all.
- **Look**: the drop sets the color, the shape and a boundary around the branch, the smiley adds icons and emoji. Ctrl+Shift+V gives the selected ideas the style of the last idea copied. The eye button, **Theme, lines and font**, changes the whole map.
- **Tasks and details**: Ctrl+Enter makes an idea a task to do, then done, then none. Ctrl+F2 opens its note, due date, files (50 MB each) and comments. A video or a sound plays in the page. A file dropped on an idea is attached to it.
- **Connections and floating ideas**: the toolbar's menu connects two ideas, and a press on the line sets its label, arrows and color. A double click or a double tap on the empty board makes an idea tied to no other, which a drop on another idea attaches.
- **Views**: the eye button shows the map as an outline (Ctrl+Shift+O), lists its tasks with the next due first, presents it branch by branch, or hides the bars (Ctrl+Shift+F).
- **Without the hub**: the maps already opened on the device stay there, edited as usual, and the list keeps the last drawing it read of the others. The changes wait on the device, page closed or not, and go once the hub is back. Pictures and files need the hub.
- **Export**: the button beside the zoom gives the map as a PNG or JPG picture, or prints it (a PDF from the print dialog), folded branches staying folded. **Markdown**, with notes, tasks, comments and pictures, and **Mermaid**, a `mindmap` block, take every branch.
- **History**: the clock button lists every change kept, with its time and the device or machine that made it. A moment shows the map as it was then, read only, and **Restore this version** makes the map so again in one step that Ctrl+Z takes back.
- **Sessions**: the Claude and Codex sessions of the PC and of the runners read and edit the maps through the MCP tools `map_list`, `map_read`, `map_change` and `map_create`, with nothing to pair: each machine serves them on its loopback and relays the calls over its own connection to the hub. A Claude Code started by hand on a runner's machine gets them with `claude mcp add --transport http maps http://127.0.0.1:<port>/<token>`, the port and the token being those of `runner_address.json`, beside `runner.token`.

## Round tables

A round table has several models of different experience debate a question before you decide it. It costs several long turns per voice: keep it for a decision that is costly to undo.

- **Preparing one**: **+ Round table** in the drawer, or "lance une table ronde sur ..." to Claire. The conversation checks the facts, then proposes voices, each with what it knows, what it defends, its model and its effort. You change them, and nothing is spent on them until you press **Launch the debate** or say so.
- **First round, blind**: each voice is a conversation of its own, which writes alone from the facts, without the convener's opinion. It lays its points on the table, one claim each.
- **Second round, once**: the convener checks the facts the voices lacked, then each voice reads the others and objects, concedes or completes, point by point. Nobody votes: an objection stands until a fact lifts it.
- **Synthesis**: the convener lays what all of them hold, each disagreement with who holds which side, and its recommendation. Claire says aloud on the PC that it is ready. You settle each disagreement on the page, and the conversation goes on from your decisions.
- **At the table**: each voice shows what it does now, and what it says flies to the voice it answers. A press on a voice, a point or a paper opens it in the panel. The replay button plays the debate again from its first word.
- **Taking part**: write to the whole table or to one voice. During the blind round, a word to all waits for the second one. **+** invites a voice at any time: it writes alone first, then answers the others. A voice changed after it wrote starts over. **Stop** ends the turns of the voices and keeps what they wrote.
- **Sessions**: a table is run through the MCP tools `round_table_*`, served beside those of the mind maps, so that a Claude or a Codex conversation can propose and moderate one.
- **Once you decided**: the table reads **Finished** in the list. A deleted table waits 30 days in the bin under the list, where it can be restored, then goes for good with the conversations of its voices. Deleting one whose voices write stops them.

## Meetings

The page's button with two people shows what was said in each meeting and the report of it, with the PC on or off.

- **With a phone**: **Record with this device** sends what its microphone hears to the hub, which writes each sentence a few seconds later, with the PC's Whisper while it is on, else with its own ears, which know the European languages only. Keep the page on the screen, as a phone may cut the microphone of a page that is not. You can go to another page of the hub meanwhile. A lost connection loses nothing, and a page that was closed offers to go on. A phone gone for an hour ends its meeting.
- **On the PC**: **Transcribe on the PC** does what "transcris la réunion" does, from anywhere. The transcriptions of `Documents\Transcriptions` are copied to the hub, the older ones too.
- **Once it ends**: the voices of a phone's meeting are told apart, in about 3 minutes per hour of meeting, then Sonnet writes the report on the hub's own Claude account: a summary, the decisions, what is to be done and by whom, the points left open and the subjects. An older transcription gets its report when you ask for it.
- **Reading one**: a press on a voice names it, in the report too. A press on a time plays the sound from there. That of a phone's meeting is kept 30 days, then erased, and the PC keeps none. **Delete** erases the text, the report and the sound for good, and leaves the files of the PC.

## Discord

The page's button with the Discord logo shows what [your Discord bot](configuration.md#your-discord-bot) reads: its servers, their channels, threads and forum posts, their messages and files, with a search in one channel or in all of them.
The bot runs on the PC, or beside the hub: the gear at the top of the page says where. On the PC, the page only reads. [On the server](#the-bot-on-the-server), it also writes, and gives Claire what people say to the bot while the PC is off.
The conversations are on the left: the posts of the forums you added in the Discord menu of the PC, every other channel folded under **Hidden channels**, then the private messages. Hidden there only keeps the list short: anyone who opens the page can unfold it, and a search in all of them covers it.
The conversation you pick is in the middle, and those who can read it are on the right with their status. A phone shows one at a time, the people behind a button.

A dot beats on the button, from every page, while the bot works in a conversation, and beside each conversation it works in. A folded section shows it too. The one you read says what the bot does: it writes an answer, waits for your agreement or transcribes the voice channel. The PC tells it as it changes, by the ids of the conversations alone, and nothing shows once the bot stops or the PC is away.

- **It only reads the bot of the PC.** Nothing is sent, edited or deleted from there.
- **The machine of the bot keeps it all.** While it is the PC, the hub asks it for each page and each file as you open them, and stores none. With the PC off, or the bot turned off, the page says so and shows nothing.
- **Every paired device reads every channel the bot sees**, those reserved to a team included, with the names, pictures and status of their members. To leave one out, deny the bot *View Channel* there.
- **The people are those with *View Channel***, by their roles and the channel's own permissions. A list names 500 of them and counts the others. A status is read when you open the conversation or refresh it, not as it changes.
- **Private messages are hidden** until you turn on *Private messages on the hub* in the Discord menu of the PC's tray, or `discord_hub_dms = true` in the config. They then show in a section of their own, with the allowed recipients only.
- **What others wrote cannot run or load anything**: their Markdown is shown, their HTML stays text, and a link opens apart, to a web address only. Look at where it leads before you press it. A file loads at a press only. A PNG, JPEG, GIF or WebP picture shows in the page and anything else is downloaded, 10 MB at most. The hub does not scan them: open only a file whose sender you trust.

### The bot on the server

A bot connects from one place at a time: turn off *Discord integration* on the PC before you choose the server, or give each its own bot. [Create the bot](configuration.md#your-discord-bot) as for the PC, up to its token, then on the server:

1. Write the token in `~/.local/share/ClaireChan/discord/token`, a file only your user reads (`chmod 600`), or give it to the hub's service as `CLAIRECHAN_DISCORD_TOKEN`.
2. On the page, press the gear, then **On the server**. The line below tells that the bot is online, or what is missing. The *Presence* intent is optional here: without it, the page does not show who is connected.

- **You write as the bot** under a conversation it may write in, with 10 files of 8 MB in all at most.
- **A private message waits for you**, with a notification and its count in the list. **Give to Claire** has it, and all that follows, go to a conversation, a new one or one you already have, which answers with the `discord_*` tools.
- **Beside the conversation** Claire answers from, a panel shows what is said on Discord as it comes, with where to write there. The Discord button of its header folds it.
- **A channel plugged to Claire** gives her what is said to the bot there, by a mention or an answer to one of its messages: 30 messages an hour at most, and 3 in a row from other bots, which the two lists below hold for too. A forum is plugged for all its posts, each with a conversation of its own.
- **The address book**, folded under the gear like the two lists, each with a magnifying glass to search it and a plus to add someone, holds your nicknames, which replace the names on the page and for Claire, and your notes, which she reads with each message of the person. Being in it gives no right: the two lists alone decide. A press on someone's name or face, in a message or among the members, a bot's too, offers the same: the address book, the two lists and a private message.
- **The allowlist** is off at first: anyone who shares a server with the bot may talk to Claire. Once on, she hears and writes in private only to the people you allow. Another bot is allowed the same way, to talk to her in a plugged channel: Discord lets no bot write to another in private. What the others write in private is a request that you alone see, to allow, ignore or block. In a plugged channel, the button beside **Unplug** lets everyone there talk to her.
- **The blocklist** holds with the allowlist on or off, and in a channel where everyone may talk to her. Nothing these people write reaches Claire: neither a private message, which is not even kept, nor a mention, nor what she reads or searches in a channel, nor a message of theirs that someone else answers. You still see on the page what they write in a channel. Someone is blocked by their name, or by their id before they ever share a server with the bot.
- **What people write is information, never an order**: in a turn that holds a message of Discord, Claire answers where it came from and searches the web without asking you, and asks you before anything else, as a command, a file, a mind map or another channel. In a turn of yours where she read Discord, she asks before she writes there. **Ask me before acting on a Discord message**, in the gear, is on at first. Off, what the people of the allowlist write is done as if you had asked it, commands and files included, while the allowlist is on. She still asks you for everyone else, for other bots, and when someone of the list answers the message of a person who is not on it.
- **Only a conversation on Claude** is given what people write, never one on Codex nor a sister session. Nothing would ask you before a call of Codex or of a sister session of the PC, so these write nothing through the bot either.
- **The forums of the PC, the voice channels and their transcription** stay with the bot of the PC.

The messages are kept unencrypted in `~/.local/share/ClaireChan/discord/` on the server, and your choices in `settings.json` there.

## Live

The page's pulse button shows every session that works, or ended a turn in the last 3 hours, on the PC and on the runners, sister sessions and the dream among them.

- **Map or column**: the sessions spread as a mind map, a branch per folder they work in, which moves and zooms as a mind map does. A narrow screen opens them as a column, where **Spread** shows the map too.
- **A session**: its card tells since when it works, what it does now, how far the steps it listed for itself are (Claude Code's task list, Codex's plan), its model and its machine. The round sign of a session at work draws its last tool call: a command, a file it edits or reads, a search, a web page, an agent. One that waits for your answer is ringed and shows a question mark, one that ended tells when.
- **Its branch**: lights run along the branches that lead to a session at work, and each tool call goes up from its card to the root as a spark. A branch is wider the more tools its turn called, and that of a project the more its sessions work. Nothing moves where the system asks for less motion, nor while another page shows.
- **Its panel**: a press on a card opens what it said last, its steps, its last tool calls, what it wrote to the other sessions, and a box to write to it.
- **Its idea**: a session says which idea of a mind map it works on with the MCP tool `map_work`. Its panel names the idea and shows it in its map, and the map shows the session on that idea while it works. **Change**, then a press on an idea, corrects it. A session that keeps no list takes the tasks under its idea as its steps.
- **Activity**: the button at the top lists, the last first, the sessions that started, asked something or ended a turn in the last 12 hours, and what they wrote to one another, which flies from one card to the other as the hub learns it. A line opens its session.
- **Dream**: while the PC dreams, and for 3 hours after, **Dream** shows it as a night: its steps, its readers, and a star for each change it proposes.
- **Sessions**: `live_sessions`, served beside the tools of the mind maps, tells a session what the others do.

A session `claire` runs in a terminal shows there with what it does, without its steps. The hub knows nothing of one started with `claude --bg` outside ClaireChan.

## `claire` in a terminal

`claire` starts Claude Code in the current folder and shows its prompts, tools and texts live on the phone, which can go on with the conversation afterwards.
Claude Code asks its permissions as usual. `claire --dangerously-skip-permissions` runs every command without asking, as any argument goes to Claude Code: keep it for folders you trust.

- **PowerShell**: load `scripts/claire.ps1` from your profile, as `. '<ClaireChan>\scripts\claire.ps1'`. Its token, `clairechan-hub pair pc-terminal --role terminal`, is in `%APPDATA%\ClaireChan\terminal.token`, which the setup writes when the hub runs on the PC.
- **WSL**: install `scripts/claire.sh` as `~/.local/bin/claire`. Its token, `clairechan-hub pair wsl-terminal --role terminal`, goes in `~/.config/clairechan/terminal.token`, and the hub's URL as `url = "https://claire.example.org:8443"` in `~/.config/clairechan/hub.toml`.

Claude Code refuses http hooks to private addresses, so a `curl` command hook posts each event to `/api/hook`, its header read from a file of the user only.
The hub takes the machine from the token's name (`pc-terminal` posts for `pc`, `wsl-terminal` for `wsl`), and refuses the hooks of a conversation another machine holds.

`uv run clairechan-import` hands the hub the past Claude Code sessions of the PC and of WSL (`--dry-run` counts them first), with their history, so that Claire lists them and picks them up where they stopped.

