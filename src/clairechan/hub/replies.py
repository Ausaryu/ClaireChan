""" The pictures of a reply, which the hub keeps and its text then links to. """
# Imports
from clairechan.hub import to_client
from clairechan.hub.store import Store
from clairechan.hub_protocol import to_hub
from clairechan.hub_protocol.pictures import IMAGES, MARKDOWN


# Functions
def keep_reply(store: Store, reply: to_hub.Reply) -> to_client.Fields:
	names = {link: name for link, image in list(reply.images.items())[:IMAGES] for name in store.keep_pictures([image])}
	text = MARKDOWN.sub(lambda m: f"![{m['alt']}](/api/images/{names[m['path']]})" if m["path"] in names else m[0], reply.text)
	return {"text": text, "images": list(names.values()), "paths": {name: reply.images[link].path for link, name in names.items()}}

