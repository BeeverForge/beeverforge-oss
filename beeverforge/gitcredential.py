"""Git is handed its sign-in by its environment: the one door every host git call that carries the
platform's own forge credential goes through (`signed`), and no configured credential helper is
asked to get, store or erase it (#744).

A forge answers an address with the credential in its userinfo (`https://x-access-token:<token>@…`,
`https://beeverforge:<token>@dev.azure.com/…`). `signed` takes such a call and answers it with every
address as anybody writes it, and the environment git signs in from. A clone made this way records
the plain address as its `origin`, so a later push to `origin` is handed the address it was cloned
from (`forge`).

WHY NO OTHER HELPER IS ASKED. A helper in the person's system or user git config is asked by every
git call that runs with that config in effect: to `get` a credential before an authenticated
request, to `store` the one that worked and to `erase` the one the forge refused. On macOS the
Command Line Tools' system gitconfig sets `credential.helper=osxkeychain`, so a clone or fetch made
with the deployment's token wrote that token into the operator's login keychain.
`GIT_TERMINAL_PROMPT=0` (#45) stops a prompt; it does not stop a helper from being asked. An empty
`credential.helper` at command scope resets the helper list read from the system, global and local
config, so no helper of theirs is asked at all.

`GIT_CONFIG_COUNT/KEY/VALUE` composes with the entries already counted there (a deployment's own),
and every git process that inherits it reads it, a partial clone's lazy blob fetches included.

Apart from `gitpin`, which pins transports and hooks by command-line `-c`: this is a setting
carried by the environment, with its own reason to change.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping, Sequence
from urllib.parse import unquote

#: A URL's userinfo, which is how both forges answer the platform's token. The scheme is captured,
#: so `USERINFO_URL.sub(r"\1", url)` is the URL with its credential taken out.
USERINFO_URL = re.compile(r"([a-z][a-z0-9+.-]*://)[^@/\s]+@", re.IGNORECASE)

#: An address with a name and a word to sign in with: its scheme, its userinfo, its host and port.
#: An `ssh` one has a user name there, which is part of where it is. Only an argument that IS one:
#: a message that quotes an address is a message.
_SIGNED_ADDRESS = re.compile(
    r"\A((?!(?:git\+)?ssh:)[a-z][a-z0-9+.-]*://)([^@/\s]+)@([^/?#\s]*)(?=\S*\Z)", re.IGNORECASE)

#: What `_ANSWERS` reads: the name and the word of the one call they are set for.
NAME_VARIABLE, WORD_VARIABLE = "BEEVERFORGE_GIT_NAME", "BEEVERFORGE_GIT_WORD"
#: The helper git asks for them, of the address's own host and no other. A name with no word beside
#: it is answered alone, and git goes on as it does for one.
_ANSWERS = ("!f() { test \"$1\" = get || exit 0; printf 'username=%s\\n' \"$" + NAME_VARIABLE
            + "\"; test -z \"$" + WORD_VARIABLE + "\" || printf 'password=%s\\n' \"$"
            + WORD_VARIABLE + "\"; }; f")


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
    """The argument of a git call that carries a credential, or None when none does."""
    return next((arg for arg in argv if carries_credential(arg)), None)


def plain(address: str) -> str:
    """`address` as anybody writes it: with the name and the word git would sign in with taken out.
    Anything else, an `ssh` address included, is answered as it is."""
    return _SIGNED_ADDRESS.sub(r"\1\3", address, count=1)


def _holds_a_word(address: str) -> bool:
    """Whether `address` holds a word to sign in with, and not a user name alone: a person's own
    remote may name its user (`https://org@dev.azure.com/…`), and their own helper answers it."""
    found = _SIGNED_ADDRESS.match(address)
    return bool(found and ":" in found[2])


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


def signed(argv: Sequence[str], env: Mapping[str, str] | None = None, *,
           forge: str | None = None, theirs: bool = False
           ) -> tuple[list[str], dict[str, str] | None]:
    """`(argv, env)` of a host git call as it is started: GIT IS HANDED ITS SIGN-IN BY ITS
    ENVIRONMENT. Every address in `argv` is the plain one, and `env`, the environment the call would
    otherwise run in (None is this process's), has what git signs in with and every configured
    credential helper cleared.

    The credential is the one of the first address that carries one: `forge`, for a push or a fetch
    that names only `origin`, else one in `argv`. A call that reaches none is answered as it is,
    `env` included: the person's own remote keeps their own configuration. `theirs` says the remote
    is a person's `origin`: one that names its user and nothing more is answered by their helper."""
    address = reached((forge or "", *argv))
    if address is None or (theirs and not _holds_a_word(address)):
        return list(argv), None if env is None else dict(env)
    out = dict(os.environ if env is None else env)
    out.update(helper_cleared(out))
    if found := _SIGNED_ADDRESS.match(address):
        scheme, userinfo, host = found.groups()
        name, _, word = userinfo.partition(":")
        out.update({NAME_VARIABLE: unquote(name), WORD_VARIABLE: unquote(word)})
        out.update(appended(out, f"credential.{scheme}{host}.helper", _ANSWERS))
        # THE ADDRESS STAYS THE ONE THE FORGE GAVE: a person's configuration may rewrite the host's
        # (`url.git@….insteadOf`), and git takes the longest match
        for rewrites in ("insteadOf", "pushInsteadOf"):
            out.update(appended(out, f"url.{plain(address)}.{rewrites}", plain(address)))
    return [plain(arg) for arg in argv], out
