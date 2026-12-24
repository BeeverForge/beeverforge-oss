"""One secret of a vault, by its whole address, read with this machine's own identity.

The one vault supported is Azure Key Vault. Another vendor's is another host here; whoever asks
(`memory/sealed.py`) knows only an address and a value."""

from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request

from beeverforge.adapters.credential import foundry

RESOURCE = "https://vault.azure.net"
HOST = ".vault.azure.net"
API = "7.4"
TIMEOUT = 10


class NoSecret(RuntimeError):
    """The secret cannot be had, said without its value."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # a token of this machine is sent to the address named and nowhere else


def secret(url: str) -> str:
    """The value of the secret at `url`. RAISES `NoSecret`."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or not (parts.hostname or "").endswith(HOST) \
            or not parts.path.startswith("/secrets/"):
        raise NoSecret(f"that is not a secret's address (https://<vault>{HOST}/secrets/<name>)")
    token = foundry.machine_token(RESOURCE, (os.environ.get(foundry.CLIENT_ID_ENV) or "").strip())
    if token is None:
        raise NoSecret("this machine's identity gave no token for it")
    query = urllib.parse.urlencode({"api-version": API})
    request = urllib.request.Request(f"{url.split('?')[0]}?{query}",
                                     headers={"Authorization": f"Bearer {token[0]}"})
    try:
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=TIMEOUT) as answer:
            value = json.loads(answer.read().decode("utf-8")).get("value")
    except (OSError, ValueError, AttributeError) as exc:
        status = getattr(exc, "code", "") or type(exc).__name__
        raise NoSecret(f"the vault did not answer ({status})") from None
    if not isinstance(value, str):
        raise NoSecret("the vault answered with no secret")
    return value
