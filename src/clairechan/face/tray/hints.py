""" What each row of the tray menu does, told as the cursor stays on it. """
# Imports
from clairechan.face.tray.startup import START_LABEL

# Constants
HINTS: dict[str, str] = {
	"Open the session": "Opens the conversation your voice talks to.",
	"Session": "Your conversations, the context of the current one, and the usage of your plan and of the agents.",
	"Conversations": "Lists your conversations, the one your voice talks to marked.",
	"Session context": "How full the context window of the current conversation is.",
	"Plan usage": "How much of your 5-hour window and of your week is used.",
	"Agent usage": "Tokens the background agents used over the last day, by model.",
	"Character": "Who she is: name, skin, chimes, voice, personality and wake phrase at once.",
	"Skin": "Her drawings, in place of the character's.",
	"Size": "How big she is on screen.",
	"Text size": "Size of her speech bubble and its text.",
	"Bubble width": "How far the bubble reaches left of her before a line wraps, in pixels.",
	"Bubble height": "How tall its text gets before scrolling, in pixels.",
	"Typing speed": "Letters per second her bubble types at.",
	"Frame rate": "Frames per second of her windows. VSync follows the screen.",
	"Next screen": "Moves her to the next screen.",
	"Speak aloud": "Says her replies. Translating them takes a little of your plan's usage.",
	"Volume": "How loud she is. At 0%, her voice processes stop once the menu closes.",
	"Engine": "The program that turns her lines into sound.",
	"Says": "Her lines translated into Japanese, or said as they are written.",
	"Voice style": "Which voice of the engine she speaks with.",
	"Chimes": "Sounds as she starts listening and as a reply ends.",
	"Wake phrase": "Listens for her name. Off with push to talk keys set, only those keys reach her.",
	"Wake gate": "On: a small model waits for her name before Whisper hears anything, which spares the graphics card. "
		"Off: Whisper hears everything. Always on without an NVIDIA card.",
	"Push to talk": "Keys to hold while you speak, without the wake phrase. Click, then press them.",
	"Language": "Language of the speech recognition. Detect picks it on each sentence.",
	"Whisper model": "Speech recognition model. Bigger hears better and takes more memory. Applies at her next start.",
	"Pause": "Seconds of silence after which she sends what you said.",
	"Correct messages": "Experimental. Claude Haiku fixes the glossary's words Whisper misheard in what you say to her, "
		"on the PC and in the web app, before it is sent. Takes a little of your plan's usage.",
	"Correct dictation": "Experimental. Claude Haiku fixes the glossary's words Whisper misheard in what Ctrl held with "
		"the push to talk keys types, then typed a sentence at a time. Takes a little of your plan's usage.",
	"Microphones": "What a meeting transcription records. Default: the one of the system.",
	"Speakers": "What a meeting transcription records. Default: the one of the system.",
	"Name the voices": "Experimental. After a meeting, writes a copy that tells the voices apart.",
	"Close key": "Keys that do what the cross of her bubble does, from any window.",
	"On click": "What a click on her does.",
	"Session model": "The model that answers your requests.",
	"Session effort": "How hard it thinks, when its conversation picks none. Claude only, applies when she is idle.",
	"Agent model": "The default model of sister sessions.",
	"Commit her changes": "When she changes her own code, she commits it herself instead of leaving it for your review.",
	"Shorter outputs (RTK)": "Shortens what shell commands print before the model reads it, which saves tokens. Needs RTK.",
	"Tools": "Switches her tools and MCP servers on and off, by group.",
	"Whole group": "Switches the whole group on or off. The switches under it are kept for when it is back on.",
	"Its tools": "The tools of the row above, each switched on or off on its own.",
	"Open the config": "Opens config.toml, which holds every setting.",
	"View the log": "Opens her log, to see what went wrong.",
	"Open the folder": "Opens the folder of her settings and data.",
	START_LABEL: "Starts her when you sign in.",
}
""" What each row of the menu says as the cursor stays on it, by its label. """

