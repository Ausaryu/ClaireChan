""" The conversations closed here that another session writes to. Claude Code keeps the message until their session runs again. """
# Imports
import logging
from typing import TYPE_CHECKING

from clairechan.claude_code import peers, terminal

if TYPE_CHECKING:
	from clairechan.app.hub_link.bridge import Core

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")


# Functions
def wake(core: Core, to: str) -> None:
	""" Opens the conversation a message was sent `to`, when it is closed. Claude Code gives it the message, once,
	which keeps it open for a day (`Conversation.awaited`): two conversations that answer one another wake each other once. """
	for conversation in core.registry.conversations:
		if conversation.id in core.sessions or conversation.blank or core.pool.find(conversation.account).engine != "claude":
			continue
		if peers.reaches(to, conversation.named or terminal.session_name(conversation.title), conversation.link):
			LOG.info("The conversation %s opens for the message of another session", conversation.id[:8])
			# On another account, its session would be a new one for Remote Control, without the message
			core.session_of(conversation, None if conversation.picked else core.pool.find(conversation.account))

