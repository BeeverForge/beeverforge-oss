"""A Claude Code project on Microsoft Foundry authenticates as the worker's machine, not with a key
(#1236).

Defender for Cloud raises "Foundry resources should have key access disabled" on a resource whose
local authentication is on, and the remedy is Entra ID as the only way in. Claude Code takes an
Entra ID access token as `ANTHROPIC_FOUNDRY_AUTH_TOKEN`: a bearer sent on every request, read ONCE
when the CLI starts, taking precedence over the key and over the SDK's default credential chain
(https://code.claude.com/docs/en/microsoft-foundry). It documents no way to renew one in flight.

So the worker mints it, and a box is handed the VALUE for one pass, exactly as #373 hands a remote
box the Azure DevOps token. The source is the identity the platform gave the machine (asked of the
metadata endpoint, with no proxy) and, failing that, a person's `az` login. The audience is
`https://ai.azure.com`: it is the resource Anthropic's own guide asks `az account get-access-token`
for, and a token for another audience is refused with a 401 that names nothing. The identity needs
the `Foundry User` (formerly `Azure AI User`) or `Cognitive Services User` role on the resource.

THE BOX NEVER SEES THE MACHINE. It is handed a token whose audience is Foundry's and nothing else:
no endpoint to ask for another one, no login, no variable of the SDK's chain. What a box on a
machine can REACH is the network's to bound, and the doctor measures it (`box_identity`).

THE PROJECT CHOOSES IT, BY NAMING `ANTHROPIC_FOUNDRY_AUTH_TOKEN` IN `box.env`. The CLI sends the
token in preference to the key, so a token handed to a project that names the key would move it
onto the identity without anybody having said so. A value the operator supplies for that name (in
the environment or the credential store) is the credential and nothing is minted; a name the store
refuses is refused, and not replaced by an identity nobody was asked about.

A PASS IS BOUNDED BY THE TOKEN. An Entra ID token lives about an hour for a login, and the pass wall
is four. `bound_pass` shortens the wall of a pass to the life its token has left, minus a margin,
and the wall's own sentence says so: a pass cut by it is an ordinary stop, resumed by the machinery
every stop already has, and the next pass is handed a token minted for it. Tokens are renewed
`MARGIN_SECONDS` before they expire so a pass starts with room. A box that cannot mint (a remote
box) holds the token it was launched with and nothing renews it: say so in the setup guide, not
here.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import subprocess
import time
import urllib.parse
import urllib.request
from collections.abc import Iterable

from beeverforge.adapters.credential.short_lived import ShortLivedToken
from beeverforge.adapters.sandbox.timeouts import timed_out

log = logging.getLogger("beeverforge.foundry")

#: What Claude Code reads for a bearer token, and for a key. Both are names the registry's
#: `box.env` carries; the value of the first is minted here and the second is never read here.
AUTH_TOKEN_ENV = "ANTHROPIC_FOUNDRY_AUTH_TOKEN"
API_KEY_ENV = "ANTHROPIC_FOUNDRY_API_KEY"

#: The audience of a token Foundry accepts (`az account get-access-token --resource …`).
AUDIENCE = "https://ai.azure.com"

#: The Azure SDK's own name for the client id of a user-assigned identity. A machine with more than
#: one identity needs the metadata endpoint told which; a machine with one needs nothing.
CLIENT_ID_ENV = "AZURE_CLIENT_ID"

#: Where an Azure machine asks for a token of the identity its platform gave it: link-local, a
#: constant of the platform (the same one `azure_devops._workload_mint` asks).
IMDS_TOKEN_URL = "http://169.254.169.254/metadata/identity/oauth2/token"
IMDS_API_VERSION = "2018-02-01"
_IMDS_TIMEOUT = 5

#: Seconds before a token's expiry at which another is minted. A pass starts with at least this much
#: life, and a pass is bounded to what is left, so a margin is the shortest pass a token can give.
MARGIN_SECONDS = 15 * 60

#: The shortest pass a token with little left is held to, so a pass is not cut before it can
#: begin; a token with less than this left bounds the pass to what it has.
MIN_PASS_SECONDS = 30

#: Seconds kept between the end of a bounded pass and the token's expiry, so the CLI's last request
#: is not the one that meets a clock a little out of step with the vendor's.
SAFETY_SECONDS = 60

IDENTITY = "the identity the platform gave this machine"
LOGIN = "this machine's `az` login"


def _identity_mint(client_id: str = "") -> tuple[str, float] | None:
    """One token of THIS MACHINE's own identity for Foundry → (token, epoch expiry), or None.

    THE SEAM THE TEST SUITE CLOSES: a developer on a cloud VM holds a live identity, and a laptop
    would wait out a timeout on an endpoint that is not there. NEVER THROUGH A PROXY, for the
    reason `azure_devops._workload_mint` gives: `urlopen` honours `http_proxy`, and a link-local
    address behind one is the identity's request handed to a third party."""
    return machine_token(AUDIENCE, client_id)


def machine_token(resource: str, client_id: str = "") -> tuple[str, float] | None:
    """One token of this machine's own identity for `resource` (see `_identity_mint`)."""
    query = {"api-version": IMDS_API_VERSION, "resource": resource}
    if client_id:
        query["client_id"] = client_id
    request = urllib.request.Request(f"{IMDS_TOKEN_URL}?{urllib.parse.urlencode(query)}",
                                     headers={"Metadata": "true"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=_IMDS_TIMEOUT) as resp:
            got = json.loads(resp.read().decode() or "{}")
    except (OSError, ValueError) as exc:
        # NOT AN ERROR LINE PER CALL: a laptop has no such endpoint, and the doctor says so once.
        log.debug("the machine's identity did not answer for %s (%s)", resource,
                  type(exc).__name__)
        return None
    token = str(got.get("access_token") or "").strip()
    if not token:
        return None
    try:
        expires = float(got.get("expires_on") or 0)
    except (TypeError, ValueError):
        expires = 0.0
    return token, expires or _expiry_in(token)


def _login_mint() -> tuple[str, float] | None:
    """One token from THIS MACHINE's `az` login for Foundry → (token, epoch expiry), or None.

    The seam the suite closes, like `_identity_mint`. No `az` is an ordinary state: it is the normal
    one for a deployed worker, which holds an identity and no login."""
    try:
        done = subprocess.run(
            ["az", "account", "get-access-token", "--resource", AUDIENCE, "-o", "json"],
            capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        log.debug("`az account get-access-token` exited %s", done.returncode)
        return None
    try:
        got = json.loads(done.stdout or "{}")
        token = str(got.get("accessToken") or "").strip()
        # `expires_on` and not `expiresOn`: epoch seconds, where the other is local wall time with
        # no zone (the reason `azure_devops._az_mint` reads it).
        expires = float(got.get("expires_on") or 0)
    except (ValueError, TypeError):
        return None
    if not token:
        return None
    return token, expires or _expiry_in(token)


def _expiry_in(token: str) -> float:
    """The token's own `exp` when it carries one, else an hour from now."""
    return expires_at(token) or time.time() + 3600


#: Which source answered last: what the doctor says the credential is.
_SOURCE = ""

#: Seconds a machine that answered NOTHING is not asked again. A box asks for its environment at
#: every command it runs (the gates, git, the harness), and a machine with no identity answers an
#: ask by timing out: the metadata endpoint's five seconds and the login's thirty, paid by every
#: command of every job of a project that named the token. The doctor says that machine is
#: misconfigured; this keeps a job from crawling until somebody reads it.
RETRY_SECONDS = 60

#: When a mint last found no source, as epoch seconds; 0 when none has. A later answer needs no
#: reset: the wait ends on its own, and a machine that answers again is asked again once it has.
_FAILED_AT = 0.0


def _mint() -> tuple[str, float] | None:
    global _SOURCE, _FAILED_AT
    if time.time() < _FAILED_AT + RETRY_SECONDS:
        return None
    client_id = (os.environ.get(CLIENT_ID_ENV) or "").strip()
    for source, mint in ((IDENTITY, lambda: _identity_mint(client_id)), (LOGIN, _login_mint)):
        minted = mint()
        if minted is not None:
            _SOURCE = source
            return minted
    _FAILED_AT = time.time()
    return None


_HELD = ShortLivedToken(lambda: _mint(), margin=MARGIN_SECONDS)


def token() -> str | None:
    """A token of this machine for Foundry, or None — held and renewed `MARGIN_SECONDS` early, never
    raising, never logging the value."""
    return _HELD()


def source() -> str:
    """What answered for the token last minted: `IDENTITY`, `LOGIN`, or `""` when nothing has."""
    return _SOURCE


def expires_at(token: str | None) -> float | None:
    """The `exp` claim of a JWT, as epoch seconds, or None when `token` is not one. Read WITHOUT
    verifying anything: the claim is only used to size a pass, and the vendor is the one who
    refuses a token that lies."""
    parts = (token or "").split(".")
    if len(parts) != 3:
        return None
    try:
        padded = parts[1] + "=" * (-len(parts[1]) % 4)
        exp = json.loads(base64.urlsafe_b64decode(padded)).get("exp")
        return float(exp) if isinstance(exp, int | float) and not isinstance(exp, bool) else None
    except (ValueError, TypeError, AttributeError):
        return None


def chosen(names: Iterable[str]) -> bool:
    """Whether a project that names `names` in its `box.env` chose the machine's identity."""
    return AUTH_TOKEN_ENV in set(names or ())


#: What the sentence of a pass bounded by its token begins with, so the harness adapter reads the
#: stop back as what it was (`ended_at_the_token`) instead of as the four-hour wall.
TOKEN_WALL = "BEEVERFORGE_FOUNDRY_TOKEN:"


def ended_at_the_token(out: str | None) -> bool:
    """Whether a wall's output opens with the sentence `bound_pass` adds: the pass was stopped by
    its token's expiry, not by the wall that says an agent is stuck. At the START of the output and
    nowhere else — the output is the stream of a repository's work, and a word in it is not ours."""
    return (out or "").startswith(TOKEN_WALL)


def bound_pass(timeout: int, minted: str | None) -> tuple[int, str]:
    """`(the wall this pass runs under, the sentence that says why it is shorter)`.

    A pass that outlives its token ends in a 401 the CLI reports as an authentication failure,
    which reads as a wrong credential. So the wall is the life the token has left minus
    `SAFETY_SECONDS`, and the sentence names the token. A token with no readable expiry, or one that
    has already expired (nothing here renews a token a box holds), bounds nothing: the harness then
    says what it was refused, in its own words."""
    exp = expires_at(minted)
    left = int(exp - time.time()) if exp is not None else 0
    # A TOKEN NEARLY SPENT STILL BOUNDS THE PASS, to what it has left: a source can hand back a
    # token it cached with a minute to run, and a pass that began on it and was not bounded would
    # fail half way with a 401, where one that is bounded ends here and is continued on the next
    room = max(left - SAFETY_SECONDS, min(left, MIN_PASS_SECONDS))
    if left <= 0 or room >= timeout:
        return timeout, ""
    return room, (f"{TOKEN_WALL} this pass was given {room}s, not {timeout}s: the Entra ID token "
                  f"it carries expires then, and the harness reads its token once at start. A "
                  f"resumed pass is handed a new one.")


def said_at_the_wall(result: tuple[int, str], note: str) -> tuple[int, str]:
    """`result`, with `note` first when it is the wall that ended the pass. The wall's own
    marker stays where `timed_out` looks for it, so every reader that recognised the wall still
    does; the note only says whose it was."""
    rc, out = result
    return (rc, f"{note}\n{out}") if note and timed_out(rc, out) else result


__all__ = ["API_KEY_ENV", "AUDIENCE", "AUTH_TOKEN_ENV", "IDENTITY", "LOGIN", "MARGIN_SECONDS",
           "MIN_PASS_SECONDS", "SAFETY_SECONDS", "TOKEN_WALL", "bound_pass", "chosen",
           "ended_at_the_token", "expires_at", "said_at_the_wall", "source", "token"]
