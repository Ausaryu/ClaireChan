""" What the phones show of her. """
# Imports
import base64

from clairechan.config import Config
from clairechan.hub_protocol import to_hub
from clairechan.modules import skins


# Functions
def of(config: Config) -> to_hub.Appearance:
	""" Her name and the face of her skin, its round icon, and the glossary the hub's ears hear with. """
	worn = skins.load(config.skin)
	return to_hub.Appearance(
		name=config.name, skin=worn.id,
		face=f"data:image/png;base64,{base64.b64encode(skins.face_png(worn)).decode()}",
		icon=f"data:image/x-icon;base64,{base64.b64encode(skins.icon(worn)).decode()}",
		glossary=config.glossary, correct=config.correct_messages,
	)

