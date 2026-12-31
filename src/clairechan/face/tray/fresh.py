""" Brings the tray menu up to date with the config as it opens, whoever changed a setting since. """
# Imports
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from PySide6.QtCore import QRect

from clairechan.config import Config
from clairechan.face.menu.rows import Submenu

if TYPE_CHECKING:
	from clairechan.face.tray import Tray

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")


# Functions
def toggle(tray: Tray, anchor: QRect) -> None:
	""" Opens the menu by `anchor` with the settings as they stand, or closes it while it is up. """
	if not tray.menu.isVisible():
		try:
			show(tray, Config.load())
		# Whatever the user wrote there, which her face tells them as the file changes
		except Exception as error:  # noqa: BLE001
			LOG.warning("The menu keeps the settings it had: %s", error)
	tray.menu.toggle_by(anchor)


def show(tray: Tray, config: Config) -> None:
	""" Has every row of the menu show its setting of `config`. """
	tray.meeting_microphones, tray.meeting_speakers = config.meeting_microphones, config.meeting_speakers
	if config.voice_style not in dict(tray.styles):
		tray.styles = [(config.voice_style, f"#{config.voice_style}"), *tray.styles]
		tray.voice_style.options = tuple(text for _, text in tray.styles)
	tray.voice_style.index = [style for style, _ in tray.styles].index(config.voice_style)
	tray.discord.after.on, tray.discord.hub_dms.on = config.discord_transcribe_after, config.discord_hub_dms
	pages = {
		"Appearance": tray.appearance, "Voice": tray.voice, "Listening": tray.listening, "Meetings": tray.meetings,
		"Controls": tray.controls,
	}
	for section in tray.menu.sections:
		for row in section:
			if isinstance(row, Submenu) and row.label in pages:
				row.sections[:] = pages[row.label](config)

