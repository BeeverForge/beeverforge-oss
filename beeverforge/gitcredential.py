"""The environment that keeps a host git call carrying the platform's own forge credential from
consulting any configured credential helper (#744).

WHY. A helper in the person's system or user git config is asked by every git call that runs with
that config in effect: to `get` a credential before an authenticated request, to `store` the one
that worked and to `erase` the one the forge refused. On macOS the Command Line Tools' system
gitconfig sets `credential.helper=osxkeychain`, so a clone or fetch made with the deployment's
token in its URL wrote that token into the operator's login keychain. `GIT_TERMINAL_PROMPT=0`
(#45) stops a prompt; it does not stop a helper from being asked. An empty `credential.helper` at
command scope resets the helper list read from the system, global and local config, so no helper
is asked at all.

WHY THE ENVIRONMENT AND NOT `-c credential.helper=`. `GIT_CONFIG_COUNT/KEY/VALUE` composes with
the entries already counted there (a deployment's own, the repo cache's `insteadOf`), and every
git process that inherits it reads it — a partial clone's lazy blob fetches included, which no
command line reaches.

Apart from `gitpin`, which pins transports and hooks by command-line `-c`: this is a setting
carried by the environment, with its own reason to change.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping, Sequence

#: A URL's userinfo, which is how both forges hand git the platform's token
#: (`https://x-access-token:<token>@…`, `https://beeverforge:<token>@dev.azure.com/…`). The scheme
#: is captured, so `USERINFO_URL.sub(r"\1", url)` is the URL with its credential taken out.
USERINFO_URL = re.compile(r"([a-z][a-z0-9+.-]*://)[^@/\s]+@", re.IGNORECASE)


def carries_credential(url: str | None) -> bool:
    """Whether `url` carries a credential in its userinfo. A path, or a URL with none, is the
    person's own remote, and their configuration (helper included) stays in effect for it.

    Any userinfo counts, a user name alone included (`https://org@dev.azure.com/…`,
    `ssh://git@…`), on purpose: a forge token is also accepted as the user name alone
    (`https://<token>@github.com/…`), and a name cannot be told from a token. Every caller hands
    this a URL the platform's forge built; a caller that passes a person's own URL with a user
    name in it clears that person's helper for the call."""
    return bool(USERINFO_URL.search(url or ""))


def reached(argv: Sequence[str]) -> str | None:
    """The argument of a git command line that carries a credential — the forge a clone, a probe,
    a fetch or a push reaches with the platform's token — or None when none does. A module whose
    runner hands every command it runs to `forge_env(reached(argv))` covers each of its calls that
    names such a URL, the ones written later included.

    A BARE REMOTE NAME IS NOT A FORGE URL. `origin` carries no userinfo, so a push or fetch that
    names only `origin` is read as reaching none, even when `origin` was cloned from a
    credentialed URL. That is safe at each caller because none leaves such a call to this
    function alone: the runners that read the forge off the command line (the product role's,
    the manifest proposal's — the context onboarding included —, the boxed job's, the preview's)
    name the credentialed URL on every clone, probe, fetch and push they make (the manifest
    proposal and the boxed job also rewrite `origin` to a tokenless URL after cloning), and the
    modules that push to `origin` (the context's seeding, listing and declaration, the knowledge
    pipeline's publish) build their environment from the URL they cloned, or hand the runner
    that URL as its `forge`, so the push to `origin` clears the helper too."""
    return next((arg for arg in argv if carries_credential(arg)), None)


def appended(env: Mapping[str, str], key: str, value: str) -> dict[str, str]:
    """The entries to merge into `env` so git reads `key = value` at command scope: the pair at
    index n, where n is the `GIT_CONFIG_COUNT` already in `env` (missing or not an integer counts
    as 0), and the count raised to n + 1. Entries 0..n-1 are left as they are."""
    try:
        n = int(env.get("GIT_CONFIG_COUNT") or 0)
    except ValueError:
        n = 0
    return {"GIT_CONFIG_COUNT": str(n + 1),
            f"GIT_CONFIG_KEY_{n}": key,
            f"GIT_CONFIG_VALUE_{n}": value}


def helper_cleared(env: Mapping[str, str]) -> dict[str, str]:
    """The entries to merge into `env` so git asks no credential helper: `credential.helper` set
    to `""`, appended after the entries `env` already counts."""
    return appended(env, "credential.helper", "")


def forge_env(remote_url: str | None,
              env: Mapping[str, str] | None = None) -> dict[str, str] | None:
    """The whole environment for a host call that reaches the forge's `remote_url` when it carries
    the platform's own credential: `env` with every configured credential helper cleared, so none
    is asked to get, store or erase the token. `env` is the environment the call would otherwise
    run in — a module that builds its own passes it, and its entries are kept; None reads the
    process environment, `os.environ`. None (the call runs as it would have, the person's own
    helper included) when there is no forge URL and `origin` is used, or when the URL carries no
    credential (a `forge: local` path)."""
    if not carries_credential(remote_url):
        return None
    base = os.environ if env is None else env
    return {**base, **helper_cleared(base)}


def cleared_for(remote_url: str | None, env: Mapping[str, str]) -> dict[str, str]:
    """`env`, the environment a module built for a call that may reach `remote_url`, as the call
    runs with it: every configured credential helper cleared when the URL carries the platform's
    own credential (`forge_env`), and `env` as it is when it carries none."""
    return forge_env(remote_url, env) or dict(env)
