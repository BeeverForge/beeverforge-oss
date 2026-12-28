"""The one rule every `gh` call this platform makes obeys: it names what it acts on.

`gh issue comment 12 --repo ""` DOES NOT FAIL. `gh` reads an empty `--repo` as no `--repo` at all,
and then resolves the repository from the git remote of the directory it runs in. A project whose
GitHub row carries no repository (a registry entry with no `repo`, a test's bare `Project`) was
therefore acted on in whatever checkout the process happened to start in.

MEASURED, NOT IMAGINED. From 2026-09-29 to 2026-10-01, the suite's two real-daemon preview tests
registered `Project(name="acme")`, which builds a GitHub tracker with `repo=""`, and the preview's
"Preview up" comment on card 12 went to `BeeverForge/beeverforge-oss` issue #12, the
repository the suite runs from, through the operator's own `gh` login: 31 comments in three days.
"""

from __future__ import annotations

import errno
import re
import subprocess
from typing import TYPE_CHECKING

from beeverforge.adapters.agent.base import MAX_ARG_STRLEN

if TYPE_CHECKING:
    import logging

#: THE LONGEST BODY GITHUB ACCEPTS, in characters (#624): an issue, pull request or comment body,
#: read by the tracker as `body_limit` and checked by the forge before a pull-request write. GitHub
#: does not document it; its API refuses a longer one with "body is too long (maximum is 65536
#: characters)", as reported in golang/go#45998 (2021) and w3c/webref#245. Not measured here: no
#: scratch repository was at hand on 2026-10-17.
BODY_LIMIT = 65_536

#: THE LONGEST TITLE GITHUB ACCEPTS for an issue or a pull request, in characters, checked by the
#: forge before a pull-request write. GitHub does not document it either; its API refuses a longer
#: one with "title is too long (maximum is 256 characters)", the validation message of its issue
#: and pull-request model. Not measured here: no scratch repository was at hand on 2026-11-19.
TITLE_LIMIT = 256

#: Every lone surrogate: what `surrogateescape` decodes a byte that is not UTF-8 into. A string
#: holding one cannot be written to `gh` as UTF-8, and `subprocess.run` raises `UnicodeEncodeError`.
_SURROGATE = re.compile("[\ud800-\udfff]")


def marked(text: str) -> str:
    """`text` with each lone surrogate replaced by U+FFFD, so a text holding bytes that were not
    UTF-8 is still sent and only those bytes are marked. A NUL or another control character is
    left as written: stdin carries any byte. Both GitHub adapters use it, the forge for a
    pull-request text and the tracker for a comment or a close reason (#128)."""
    return _SURROGATE.sub("\ufffd", text)


def body_too_long(text: str, what: str) -> str:
    """Why GitHub would not take `text` as a body, in one sentence with the remedy, or `""`:
    `what` (`"the comment"`) has more characters than `BODY_LIMIT`. The text is never cut to fit;
    the caller refuses it on its own failure path. Both GitHub adapters use it (#128)."""
    if len(text) > BODY_LIMIT:
        return (f"{what} has {len(text):,} characters, over the {BODY_LIMIT:,} GitHub accepts; "
                f"shorten the text, it is never cut.")
    return ""


#: The flags this platform passes from configuration whose EMPTY value `gh` fills in by guessing,
#: each with what it would guess from (review of #489). An empty `--head` on `pr create` is the
#: branch checked out in the working directory; an empty `--base` its default branch; an empty
#: `--owner` on a project board the authenticated account, whose projects are not the client's.
GUESSED = {
    "--repo": "the repository of the directory it runs in",
    "-R": "the repository of the directory it runs in",
    "--owner": "the account it is logged in as",
    "--head": "the branch checked out in the directory it runs in",
    "-H": "the branch checked out in the directory it runs in",
    "--base": "the repository's default branch",
    "-B": "the repository's default branch",
}


class LoginRefused(RuntimeError):
    """The credential a GitHub adapter was built to use is REFUSED by the credential store, so it
    runs nothing (#742): with no token, `gh` would run on whatever login the machine has — the
    ambient `GH_TOKEN`, a person's `gh auth login` — and a refusal is never answered by a login.
    A `RuntimeError`, as every other failure of a `gh` call these adapters raise is."""


class LoginUnreachable(LoginRefused):
    """The store of that credential could not be reached, which says nothing about the credential.
    A `LoginRefused` to whoever catches one: `gh` runs on no other login here either."""


def credential_of(adapter) -> str | None:
    """`adapter`'s token, read now — its provider's, else its static one — or a `LoginRefused`
    when there is none and the store refused the one meant (`adapter.refused`). What each GitHub
    adapter's `token` is, so every `gh` call, every board read and every push asks it."""
    provider = getattr(adapter, "_token_provider", None)
    found = provider() if provider else getattr(adapter, "_static_token", None)
    refused = getattr(adapter, "refused", "")
    if not found and not refused and provider is not None:
        # A PROVIDER THAT ANSWERS NOTHING IS ASKED THE KEY'S REFUSAL NOW (review of 256c5b0): the
        # refusal handed at construction was the store's answer then. The shipped App mint holds
        # the key it was built with and never answers nothing — it mints or raises — so a key
        # file changed afterwards changes nothing it mints. A provider that does answer nothing,
        # an add-on credential row's, is asked the key's refusal again, so a refusal it meets
        # later is as final as one at construction; with nothing refused, this is the
        # development path it always was.
        from beeverforge.credentials import app_key_refusal

        refused = app_key_refusal()
    if not found and refused:
        raise LoginRefused(f"the GitHub credential {refused} — `gh` is not run on this machine's "
                           f"own login in its place")
    return found


def nothing_named(args: list[str]) -> str:
    """Why this `gh` call must not run, or `""` when it may: it passes one of `GUESSED`'s flags
    with nothing in it, which `gh` would fill in by guessing rather than refuse."""
    for i, arg in enumerate(args):
        flag, inline = (arg.split("=", 1) + [None])[:2] if arg.startswith("--") else (arg, None)
        if flag not in GUESSED:
            continue
        value = inline if inline is not None else (args[i + 1] if i + 1 < len(args) else "")
        if not str(value or "").strip():
            return (f"`gh {' '.join(args[:2])}` passes `{flag}` with nothing in it: the setting "
                    f"behind it is empty, and `gh` would act on {GUESSED[flag]} instead. Set it.")
    return ""


def refused(args: list[str], why: str) -> subprocess.CompletedProcess[str]:
    """A `gh` call that was never run, answered the way a failed one is: every caller already
    reads a non-zero exit as "the forge did not do it", and a write raises on it."""
    return subprocess.CompletedProcess(["gh", *args], 2, "", why)


def argv_too_long(args: list[str], exc: OSError,
                  log: logging.Logger) -> subprocess.CompletedProcess[str]:
    """An argv the kernel refused (`E2BIG`), answered as a failed call the way `refused()`
    answers one, so a text too long for one argument fails by name instead of as a traceback.
    Logged on the CALLER's logger (`log`), so each adapter's marker stays under its own name.
    Any other `OSError` is not this one and is raised unchanged."""
    if exc.errno != errno.E2BIG:
        raise exc
    command = " ".join(["gh", *args[:2]])
    if args[:2] == ["issue", "close"]:
        # `gh issue close` has no `--body-file` (only `-c/--comment`, `--duplicate-of`,
        # `-r/--reason`), so its remedy is the comment on stdin first, then the bare close.
        remedy = ("so the reason must be posted first as a comment on stdin "
                  "(`gh issue comment --body-file -`), then the issue closed without `--comment`")
    else:
        remedy = "so the text must go to `gh` on stdin with `--body-file -`"
    why = (f"`{command}` was refused by the kernel before it started (E2BIG): one argument is "
           f"over the {MAX_ARG_STRLEN:,}-byte argv ceiling, {remedy}.")
    log.warning("BEEVERFORGE_GH_ARGV_TOO_LONG %s: an argument over %s bytes (MAX_ARG_STRLEN)",
                command, f"{MAX_ARG_STRLEN:,}")
    return refused(args, why)
