"""A private package feed, read by a box with the identity of the worker's machine.

A BUILD THAT RESTORES FROM A PRIVATE FEED NEEDS A CREDENTIAL, and the box is handed none of the
worker's. So the operator says which identity may read the project's feeds, in the registry
(`box.feeds`, the same two words an axis declares its identity with), and the worker mints a token
of it and hands the box the VALUE, as it hands a Foundry project's box the model's
(`foundry.py`): never the identity, and the box is cut off from the endpoint that mints it.

    box:
      feeds: {identity: workload, identity_client_id: <client id>}

ONE IDENTITY OF ITS OWN IS THE BOUND. A token of a managed identity cannot be narrowed to
"packages, read": it opens what the identity opens. Code the agent wrote runs under the gates that
hold it, so the identity named here is one that is a READER of the feeds and nothing else, and
`identity_client_id` is how it is named. The registry's, never the repository's.

NEVER THE ONE A FORGE OF THIS INSTALLATION PUSHES AND MERGES WITH: its token would hand the code
under those gates the repositories too. Refused by what the registry declares and by what the
minted token says of itself, because one identity answers under two spellings (its client id, and
the machine's own where it is the only one). Nothing is handed then, whoever asks.

WHICH COMMANDS HOLD IT. The ones the framework runs for the project (`handed_to`): `setup:`, the
gates, the test inventory, a comparison with the base. Never the agent's pass, whose environment is
the model's to read, and never the container's own environment. It is asked at each command, so a
job that outlives a token is handed the next one.

WHICH FEEDS. Only the ones a `nuget.config` of the checkout names, as it stands when the command
runs, and only at the addresses of the service the token is for: a feed the change moved to
another address is handed nothing.

NUGET READS `NuGetPackageSourceCredentials_<the feed's name>`
(https://learn.microsoft.com/nuget/consume-packages/consuming-packages-authenticated-feeds). A
name with a `-`, a `.` or a space makes a variable a POSIX shell drops before the tool starts, so
that feed cannot be handed a credential, and the proof of the box says to rename it.

THE VALUE IS WITHHELD FROM WHAT THE COMMAND PRINTS, line by line and before anything keeps it: the
gates' output reaches a card, a journal and a repair's brief.
"""

from __future__ import annotations

import base64
import contextlib
import json
import logging
import os
import re
import shlex
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from xml.etree import ElementTree

log = logging.getLogger("beeverforge.package_feeds")

PREFIX = "NuGetPackageSourceCredentials_"
#: What a withheld value reads as.
WITHHELD = "[package feed credential withheld]"
#: The feed service's own check of who asks is the password; this only names us in its log.
_USER = "beeverforge"
_CONFIG = "nuget.config"
_PRUNED = frozenset({".git", "node_modules", "bin", "obj", ".venv"})
_MOST_FOLDERS = 20_000
_LARGEST = 256 * 1024
_A_VARIABLE = re.compile(r"[A-Za-z0-9_]+")
_ANSWERED = re.compile(r"BEEVERFORGE_FEED:(\d{3})")


@dataclass(frozen=True)
class Feed:
    """A private feed a configuration of the repository names."""

    name: str
    url: str
    file: str

    @property
    def variable(self) -> str:
        return PREFIX + self.name

    @property
    def carries(self) -> bool:
        """Whether a variable named after it reaches the tool through a POSIX shell."""
        return bool(_A_VARIABLE.fullmatch(self.name))


#: The credential row whose identity these feeds are read with: they are a service of that forge's,
#: and take the same token.
_VENDOR = "azure_devops"


def _takes_the_token(url: str) -> bool:
    """Whether `url` is the service the minted token is for: Azure Artifacts, over TLS."""
    try:
        at = urlsplit(url)
        host = (at.hostname or "").lower()
    except ValueError:
        return False
    return (at.scheme == "https" and not at.username and at.port in (None, 443)
            and (host == "pkgs.dev.azure.com" or host.endswith(".pkgs.visualstudio.com")))


def _configurations(root: Path) -> Iterator[Path]:
    for seen, (folder, inside, files) in enumerate(os.walk(root)):
        if seen >= _MOST_FOLDERS:
            return
        inside[:] = sorted(d for d in inside if d not in _PRUNED)
        for name in sorted(files):
            path = Path(folder) / name
            if name.lower() == _CONFIG and not path.is_symlink():
                yield path


_VARIABLE = re.compile(r"%([A-Za-z0-9_]+)%")


def _expanded(value: str, environment: Mapping[str, str]) -> str:
    """`value` with each `%NAME%` replaced by what `environment` holds: the one spelling NuGet
    itself expands in a configuration. A name nobody set stays as written, and is no address."""
    return _VARIABLE.sub(lambda m: environment.get(m.group(1), m.group(0)), value)


def _sources(path: Path) -> tuple[dict[str, str], set[str]]:
    """`({name: address}, the names it switches off)` of one configuration."""
    try:
        raw = path.read_bytes()[:_LARGEST + 1]
        if len(raw) > _LARGEST or b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:
            return {}, set()
        top = ElementTree.fromstring(raw)
    except (OSError, ElementTree.ParseError):
        return {}, set()
    named = {str(a.get("key") or "").strip(): str(a.get("value") or "").strip()
             for a in top.iterfind("./packageSources/add")}
    off = {str(a.get("key") or "").strip() for a in top.iterfind("./disabledPackageSources/add")
           if str(a.get("value") or "").strip().lower() == "true"}
    return {k: v for k, v in named.items() if k}, off


def feeds_of(root: Path | str, environment: Mapping[str, str] | None = None) -> list[Feed]:
    """The private feeds the repository's own configurations name, by name. A name two of them give
    two addresses is one only when both are the service's: the variable is read by name alone.
    An address written as `%NAME%` is what `environment` (the box's) holds for it."""
    found: dict[str, Feed] = {}
    elsewhere: set[str] = set()
    off: set[str] = set()
    top = Path(root)
    for path in _configurations(top):
        named, disabled = _sources(path)
        off |= disabled
        for name, url in named.items():
            url = _expanded(url, environment or {})
            if _takes_the_token(url):
                found.setdefault(name, Feed(name, url, path.relative_to(top).as_posix()))
            else:
                elsewhere.add(name)
    return [found[n] for n in sorted(found) if n not in elsewhere | off]


def forge_identities(project: object) -> list[tuple[str, dict]]:
    """`(project, what its forge declares)` for every forge of this installation that pushes and
    merges as an identity of this machine: `project`'s own, and the ones beside it."""
    from beeverforge.adapters.credential.registry import declared_identity
    from beeverforge.registry import ProjectRegistry

    beside: list = []
    try:
        beside = ProjectRegistry().list()
    except Exception as exc:  # noqa: BLE001 — the project's own is still compared
        log.warning("BEEVERFORGE_FEEDS_IDENTITY_UNCOMPARED the other projects could not be read "
                    "(%s), so `box.feeds` is held against this project's forge alone",
                    type(exc).__name__)
    found: dict[str, dict] = {}
    for one in (project, *beside):
        options = dict(getattr(getattr(one, "forge", None), "options", None) or {})
        if declared_identity(options)[0]:
            found.setdefault(str(getattr(one, "name", "") or "?"), options)
    return list(found.items())


def _who(token: str) -> str:
    """The identity a minted token is of, as the token says it; `""` when it does not read."""
    try:
        claims = token.split(".")[1]
        held = json.loads(base64.urlsafe_b64decode(claims + "=" * (-len(claims) % 4)))
        return str(held.get("oid") or "")
    except (IndexError, ValueError, AttributeError):
        return ""


class PackageFeeds:
    """The credential of a project's private feeds, for the boxes of one project. `forges` are the
    identities it may not be (`forge_identities`)."""

    def __init__(self, declared: Mapping[str, Any],
                 forges: Iterable[tuple[str, Mapping[str, Any]]] = ()) -> None:
        from beeverforge.adapters.credential.registry import declared_identity

        self._options = {str(k): str(v or "").strip() for k, v in declared.items()}
        self._forges = [(name, dict(options)) for name, options in forges]
        chosen, self.problem = declared_identity(self._options)
        if not chosen and not self.problem:
            self.problem = "`box.feeds` names no identity: write `{identity: workload}`"
        for name, options in self._forges:
            if not self.problem and self._client_id(options) == self._client_id(self._options):
                self.problem = self._is_the_forges(name)

    @staticmethod
    def _client_id(options: Mapping[str, Any]) -> str:
        from beeverforge.adapters.credential.registry import IDENTITY_CLIENT_ID_OPTION

        return str(options.get(IDENTITY_CLIENT_ID_OPTION) or "").strip().casefold()

    def _is_the_forges(self, name: str) -> str:
        named = self._client_id(self._options)
        return (f"`box.feeds` names {f'the identity `{named}`' if named else 'this machine itself'}"
                f", which is the one the forge of {name} pushes and merges with. The gates hold "
                f"what it opens, and the tests the agent wrote run in them, so nothing is handed. "
                f"It needs a second identity, one that only reads the feeds")

    def token(self) -> str | None:
        """A token of the identity now, or None: minted, held and renewed by the one machinery the
        forge's own identity uses. None too, with `problem` saying why, for one that turns out to
        be a forge's. Never raises and never logs the value."""
        if self.problem:
            return None
        minted = self._minted(self._options)
        for name, options in self._forges if minted else ():
            theirs = self._minted(options) or ""
            if minted == theirs or (_who(minted) and _who(minted) == _who(theirs)):
                self.problem = self._is_the_forges(name)
                return None
        return minted

    @staticmethod
    def _minted(options: Mapping[str, Any]) -> str | None:
        from beeverforge.adapters.credential.registry import credential_row

        row = credential_row(_VENDOR)
        _, provider = row.source(options) if row and row.source else ("", None)
        return provider() if provider is not None else None

    def handed(self, root: Path | str,
               environment: Mapping[str, str] | None = None) -> dict[str, str]:
        """`{variable: value}` for the feeds `root` names, or {} when it names none or the identity
        does not answer: the tool then says what the feed refused, and the proof says why."""
        feeds = [f for f in feeds_of(root, environment) if f.carries]
        if not feeds:
            return {}
        token = self.token()
        if not token:
            log.warning("BEEVERFORGE_FEEDS_NO_TOKEN %s, so the feeds %s are asked with no "
                        "credential", self.problem or "the identity `box.feeds` names did not "
                        "answer", ", ".join(f.name for f in feeds))
            return {}
        return {f.variable: f"Username={_USER};Password={token};ValidAuthenticationTypes=Basic"
                for f in feeds}


def withholding(handed: Mapping[str, str]) -> Callable[[str], str] | None:
    """What takes the values of `handed` out of a line, as given and as a request carries them, or
    None when there is nothing to withhold."""
    secrets: set[str] = set()
    for value in handed.values():
        user, _, rest = value.removeprefix("Username=").partition(";Password=")
        if token := rest.partition(";")[0]:
            secrets |= {token, base64.b64encode(f"{user}:{token}".encode()).decode()}
    if not secrets:
        return None
    pattern = re.compile("|".join(re.escape(s) for s in sorted(secrets, key=len, reverse=True)))
    return lambda line: pattern.sub(WITHHELD, line)


@contextlib.contextmanager
def handed_to(box: object) -> Iterator[None]:
    """The commands `box` runs inside this block are handed the credential of the project's feeds;
    no other command of it is. A box with no feeds declared is left exactly as it was."""
    if getattr(box, "feeds", None) is None:
        yield
        return
    before, box.hands_feeds = box.hands_feeds, True  # type: ignore[attr-defined]
    try:
        yield
    finally:
        box.hands_feeds = before  # type: ignore[attr-defined]


def environment_of(box: object) -> Mapping[str, str]:
    """What a configuration's `%NAME%` reads in `box`: its image's own variables where it has an
    image, else this machine's environment."""
    asked = getattr(box, "image_environment", None)
    return asked() if callable(asked) else dict(os.environ)


def for_a_command(box: object, workspace: Any) -> dict[str, str]:
    """What the command `box` is about to run in `workspace` is handed for the project's feeds: {}
    outside `handed_to`, which is every command of an agent's. The configurations are read in the
    checkout as this process sees it, which is not where the box does."""
    feeds = getattr(box, "feeds", None)
    if feeds is None or not getattr(box, "hands_feeds", False):
        return {}
    return feeds.handed(getattr(workspace, "host_path", None) or workspace.path,
                        environment_of(box))


# ── asking the feeds, for the proof of the box ─────────────────────────────────────────────────

REFUSED, UNREACHED, OTHER, ANSWERS = "refused", "unreached", "other", "answers"


def question(feed: Feed) -> str:
    """The command that asks `feed` for its index from inside the box, with the credential the box
    holds for it. The value goes from the shell to `curl` through a pipe: never an argument, never
    a file."""
    held = f"${{{feed.variable}:-}}" if feed.carries else ""
    return (f'v="{held}"; u="${{v#Username=}}"; p="${{u#*;Password=}}"; u="${{u%%;*}}"; '
            f'p="${{p%%;*}}"; {{ if [ -n "$v" ]; then printf \'user = "%s:%s"\\n\' "$u" "$p"; fi; '
            f"}} | curl -g -sS --max-time 20 -o /dev/null -w 'BEEVERFORGE_FEED:%{{http_code}}' "
            f"-K - {shlex.quote(feed.url)}")


def answer(rc: int, out: str) -> tuple[str, str]:
    """`(what it means, the words of it)` for what `question` printed. A service that sends a
    reader to a sign-in page (203, 302) refused who asked, as a 401 does."""
    code = (found[-1] if (found := _ANSWERED.findall(out or "")) else "")
    if code in ("401", "403", "203", "302"):
        return REFUSED, f"HTTP {code}"
    if rc != 0 or code in ("", "000"):
        said = [ln.strip() for ln in _ANSWERED.sub("", out or "").splitlines() if ln.strip()]
        return UNREACHED, (said[-1] if said else f"curl exited {rc}")[:200]
    return (ANSWERS, "") if code == "200" else (OTHER, f"HTTP {code}")


__all__ = ["ANSWERS", "Feed", "OTHER", "PREFIX", "PackageFeeds", "REFUSED", "UNREACHED",
           "WITHHELD", "answer", "environment_of", "feeds_of", "for_a_command",
           "forge_identities", "handed_to", "question", "withholding"]
