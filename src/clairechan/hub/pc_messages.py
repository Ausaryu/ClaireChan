""" What only the PC tells the hub: the paths of dropped items, its tool matrix, her appearance and its agents' usage. """
# Imports
from typing import TYPE_CHECKING, assert_never

from clairechan.hub import appearance, mcp
from clairechan.hub_protocol import to_hub

if TYPE_CHECKING:
	from clairechan.hub.server import Hub


# Functions
async def on_message(hub: Hub, message: to_hub.Located | to_hub.Matrix | to_hub.Appearance | to_hub.Agents) -> None:
	""" Handles what only the PC tells: the paths of dropped items, its tool matrix, her appearance and its agents' usage. """
	match message:
		case to_hub.Located():
			await hub.broadcast(message)
		case to_hub.Matrix():
			mcp.keep_pc_tools(hub, message.remote)
			await appearance.on_matrix(hub, message)
		case to_hub.Appearance():
			await appearance.on_appearance(hub, message)
		case to_hub.Agents(agents=agents):
			hub.store.set_agents(agents)
		case _:
			assert_never(message)

