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
from collections.abc import Mapping

#: A URL's userinfo, which is how both forges hand git the platform's token
#: (`https://x-access-token:<token>@…`, `https://beeverforge:<token>@dev.azure.com/…`). The scheme
#: is captured, so `USERINFO_URL.sub(r"\1", url)` is the URL with its credential taken out.
USERINFO_URL = re.compile(r"([a-z][a-z0-9+.-]*://)[^@/\s]+@", re.IGNORECASE)


def carries_credential(url: str | None) -> bool:
    """Whether `url` carries a credential in its userinfo. A path, or a URL with none, is the
    person's own remote, and their configuration (helper included) stays in effect for it."""
    return bool(USERINFO_URL.search(url or ""))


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


def forge_env(remote_url: str | None) -> dict[str, str] | None:
    """The whole environment for a host call that reaches the forge's `remote_url` when it carries
    the platform's own credential: the process environment with every configured credential
    helper cleared, so none is asked to get, store or erase the token. None (the process
    environment, and the person's own helper) when there is no forge URL and `origin` is used, or
    when the URL carries no credential (a `forge: local` path)."""
    if not carries_credential(remote_url):
        return None
    return {**os.environ, **helper_cleared(os.environ)}
