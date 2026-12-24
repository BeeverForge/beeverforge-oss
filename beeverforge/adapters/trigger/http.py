"""The `http` trigger row: an authenticated receiver for "project P changed" (#273).

The credential is the deployment credential `BEEVERFORGE_TRIGGER_TOKEN`, read through the
credential store at each build (so a mounted secret file or a rotated store answers as any other
deployment credential does). No credential configured refuses every caller. Neither the
configured secret nor the presented one is ever logged or put in an answer.
"""

from __future__ import annotations

import hmac
import logging

from beeverforge.actions.base import Outcome

log = logging.getLogger("beeverforge.trigger")

#: The deployment credential the receiver compares a caller's Bearer token with.
TOKEN_VARIABLE = "BEEVERFORGE_TRIGGER_TOKEN"


class HttpTrigger:
    kind = "http"
    receiver = True
    polling_fallback = True

    def __init__(self, *, token: str = "") -> None:
        self._token = str(token or "").strip()

    @classmethod
    def from_environment(cls) -> HttpTrigger:
        from beeverforge.adapters.credential_store import registry as credential_store

        found = credential_store.lookup(TOKEN_VARIABLE, quiet=True)
        if found.refused:
            log.warning("the HTTP trigger's credential %s is refused: %s", TOKEN_VARIABLE,
                        found.refused)
            return cls(token="")
        return cls(token=(found.value or "").strip())

    def __repr__(self) -> str:
        return f"HttpTrigger(configured={bool(self._token)})"

    def authorised(self, credential: str) -> bool:
        given = str(credential or "")
        left = given.encode("utf-8", "backslashreplace")
        right = self._token.encode("utf-8", "backslashreplace")
        return bool(self._token and given and hmac.compare_digest(left, right))

    async def project_changed(self, project: str) -> Outcome:
        from beeverforge import actions

        return await actions.perform(
            "scan",
            # THE OPERATOR'S ROLE AND NO MORE (#40): an actor with none would hold every role
            by=actions.Actor(id="trigger", display="the HTTP trigger", via="http",
                             admin=True, roles=frozenset({"operator"})),
            project=project,
        )
