""" The names no file that goes to Discord may have. """
# Imports
import re

# Constants
PRIVATE_NAME: re.Pattern[str] = re.compile(
	r"\.(?:env|envrc|npmrc|pypirc|netrc|git-credentials)(?:\..*)?|\.(?:ssh|gnupg|aws|azure|kube|docker|git|claude.*|codex.*)"
	r"|id_(?:rsa|dsa|ecdsa|ed25519).*|.*\.(?:env|pem|key|pfx|p12|ppk|kdbx|jks|keystore|ovpn|rdp)|.*(?:credential|secret|password|passwd).*",
	re.IGNORECASE,
)
""" The names of the files and folders that hold keys and passwords, never sent whatever the user is asked. """

