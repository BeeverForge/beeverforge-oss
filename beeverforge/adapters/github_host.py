"""Which GitHub this deployment talks to: its host, its API, and the variable `gh` reads its token
from. One answer, asked by every GitHub adapter (#524, #151).

The host is `GH_HOST` (else `GITHUB_HOST`, else github.com). It was honoured where a URL was built
and nowhere else: on a GitHub Enterprise Server the token was handed to `gh` under a name `gh` does
not read for that host, the App was minted at api.github.com, and the push went to github.com.

`gh`'s OWN RULE DECIDES, read in its source (`cli/go-gh`, `pkg/auth/auth.go` and
`pkg/api/rest_client.go`) and measured with gh 2.83.2 on 2026-12-19, with no login and no network:

    host                   token variable         REST base
    github.com             GH_TOKEN               https://api.github.com
    <tenant>.ghe.com       GH_TOKEN               https://api.<tenant>.ghe.com
    a Server's own name    GH_ENTERPRISE_TOKEN    https://<host>/api/v3

GraphQL has no row: every GraphQL call here is `gh api graphql`, and `gh` finds its address.
"""

from __future__ import annotations

import os
import re

PUBLIC = "github.com"

#: The names `gh` does not take for a Server: GitHub's hosted service, a tenant of it, and the
#: local development host. Each is a suffix, as `gh` reads them.
_HOSTED = (".github.com", ".ghe.com", ".localhost")
#: The one name `gh` asks over plain http: a local stand-in (measured with gh 2.62.0).
_LOCAL_STAND_IN = "github.localhost"


def host(settings=None) -> str:
    """The host of this deployment's GitHub, in lower case. A name under github.com is github.com,
    as `gh` reads it. Read from this process's environment, or from `settings` for a caller that
    holds the deployment's own (`init`, from the file it is about to replace)."""
    settings = os.environ if settings is None else settings
    for name in ("GH_HOST", "GITHUB_HOST"):
        named = (settings.get(name) or "").strip().lower()
        if named:
            return PUBLIC if named.endswith("." + PUBLIC) else named
    return PUBLIC


def path_here(address: str) -> str:
    """What follows the host in an address on this deployment's GitHub, or "" for an address on
    any other host (#163, #533): what names a repository there names another one here."""
    found = re.match(rf"(?:https?://)?{re.escape(host())}/(.*)", address or "", re.IGNORECASE)
    return found.group(1) if found else ""


def is_server() -> bool:
    """Whether that host is a GitHub Enterprise Server, as `gh` decides it."""
    return not f".{host()}".endswith(_HOSTED)


def api_base() -> str:
    """The base of every REST URL, with no slash at the end."""
    if host() == _LOCAL_STAND_IN:
        return f"http://api.{_LOCAL_STAND_IN}"
    return f"https://{host()}/api/v3" if is_server() else f"https://api.{host()}"


def api_address() -> str:
    """`api_base` as a sentence says it to a person: `api.github.com`."""
    return api_base().partition("://")[2]


def token_variable() -> str:
    """The variable `gh` reads the token for this host from."""
    return "GH_ENTERPRISE_TOKEN" if is_server() else "GH_TOKEN"


def gh_env(token: str | None) -> dict[str, str]:
    """The environment a `gh` call runs in: this process's, with `token` under the name `gh` reads
    for this host. With no token, `gh` is left to its own login, as it always was.

    UNDER THAT NAME ONLY. `GH_TOKEN` is what `gh` presents to github.com, so a Server's token
    under it would leave for another host the day a call names a github.com address.

    `GH_HOST` IS SET WHENEVER THE HOST IS NOT github.com: `gh` does not read `GITHUB_HOST`, and
    outside a checkout nothing else tells it. On github.com the environment is what it was."""
    env = dict(os.environ)
    if host() != PUBLIC:
        env["GH_HOST"] = host()
    if token:
        env[token_variable()] = token
    return env
