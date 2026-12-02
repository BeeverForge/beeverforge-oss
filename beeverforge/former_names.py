"""An OpenFactory 0.7 deployment's environment, read under BeeverForge's names until 1.1 (#264).

OpenFactory 0.7 was configured with `OPENFACTORY_*` variables; this platform reads
`BEEVERFORGE_*`. A deployment upgraded in place must start without editing anything first, so each
PROCESS ENTRY carries every `OPENFACTORY_<SUFFIX>` over to `BEEVERFORGE_<SUFFIX>` before it reads
its configuration, and the readers spread across the package keep asking for one spelling.

THE NEW NAME WINS. A variable already set under `BEEVERFORGE_<SUFFIX>` — empty included, since an
empty assignment is how a caller withholds one (`BEEVERFORGE_APPROVERS=`) — is never overwritten.

THE OLD NAME LEAVES THE PROCESS. Every `OPENFACTORY_*` is removed from the environment once it is
read, whichever name won. The worktree box scrubs credentials BY NAME, and its deny lists name the
spellings this platform reads: an `OPENFACTORY_FORGE_TOKEN` left beside its `BEEVERFORGE_` copy
would reach the agent under the name no list carries. Removed here, it reaches nothing this process
starts, and no deny list has to learn the old names.

AT AN ENTRY, NEVER AT IMPORT. Changing the environment when a module is imported is the side effect
`cli._load_environment` was written against; a process calls `carry_over` where it loads `.env`,
after the load, so a 0.7 `.env` is carried too.

ONE LINE SAYS IT, NAMES ONLY. Many of these variables hold credentials, so the warning names the
variables and never prints a value. A name set under both spellings with the SAME value says
nothing: that is a deployment that already renamed, or this process carrying a `.env` read again.

ONCE PER PROCESS, HOWEVER MANY LOADS (review of #499). A process loads `.env` more than once —
`serve` through the command line's callback and then the panel's own load, the worker in `born`
and again in `main` — and each load puts an `OPENFACTORY_*` from the file back, so `carry_over`
runs, and finds it, each time. It stays idempotent; `warn` remembers which names this process has
already said and says only the new ones. A login said from a mapping of its own (a measurement, a
file read aside) is remembered apart, so it never silences this process's own warning (#769).

THE LOGINS ARE NEVER READ (#739). Every variable that closes the panel (`CLOSING_ENVS`, kept in
the leaf `login_names` that `identity/local.py` reads too: the panel's, the product role's and the
board's tokens and rows) says who may sign in, and under its 0.7 name (`OPENFACTORY_PANEL_TOKEN`,
`OPENFACTORY_BOARD_TOKENS`, ...) it is withheld. Carried, it made another 0.7 install's logins this
deployment's whenever its environment reached this process, and nothing here can tell an upgrade's
environment from a neighbour's. So they leave the process like every former name and are never
written under the new one; the warning names them, and what to set instead. And `withheld()` is
what the panel asks: a login withheld here counts as configured and unusable, so the panel stays
CLOSED until its `BEEVERFORGE_*` name is set, rather than opening to everyone because nothing
seems configured.

The old names are read until the release `deprecations.py` registers for them, and removed then.
"""

from __future__ import annotations

import logging
import os
from collections.abc import MutableMapping
from dataclasses import dataclass, field

from beeverforge.deprecations import removed_in
from beeverforge.environ import ENV_PREFIX
from beeverforge.login_names import CLOSING_ENVS

log = logging.getLogger("beeverforge.environment")

#: The prefix an OpenFactory 0.7 deployment's variables carry.
FORMER_PREFIX = "OPENFACTORY_"

#: The prefix they are read under.
PREFIX = ENV_PREFIX

#: The release that stops reading the former names — the register's, not restated here.
LAST_READ_BEFORE = removed_in("openfactory-environment")

#: The former names this process has already warned about, carried or ignored. Bounded by the
#: environment, never by traffic: one entry per distinct `OPENFACTORY_*` name a load has found.
_REPORTED: set[str] = set()

#: Of those, the ones not read because their new name was set to another value. Bounded likewise.
_IGNORED: set[str] = set()

#: The former names that are logins, never read under the new name (#739): a deployment never
#: accepts another install's people. Derived from `CLOSING_ENVS`, every variable that closes the
#: panel, read from `login_names`, a leaf that imports nothing, so carrying the environment never
#: loads the identity package, and a login added there is withheld under its 0.7 name too.
#: Nothing here reads them; `carry_over` only removes them.
NEVER_CARRIED = tuple(sorted(FORMER_PREFIX + name[len(PREFIX):] for name in CLOSING_ENVS))

#: The logins withheld (`NEVER_CARRIED`) from this process's environment by `carry_over`, and
#: only those: `warn` says a login and records nothing. Bounded by that list.
_WITHHELD: set[str] = set()

#: The logins (`NEVER_CARRIED`) said from a mapping of its own, never this process's environment:
#: kept apart from `_REPORTED` so a measurement said first never silences this process's own
#: warning (#769). Bounded by that list.
_SAID_ASIDE: set[str] = set()


@dataclass(frozen=True)
class CarriedOver:
    """What one `carry_over` did, by NAME (a value never enters it)."""

    #: former names read under the new name, which was unset
    carried: tuple[str, ...] = ()
    #: former names not read, because the new name was set to another value
    ignored: tuple[str, ...] = ()
    #: former names never read, because they are logins (`NEVER_CARRIED`)
    withheld: tuple[str, ...] = ()
    #: carried from this process's own environment, not a mapping of its own (#769); says nothing
    own: bool = field(default=False, compare=False)

    def __bool__(self) -> bool:
        return any((self.carried, self.ignored, self.withheld))

    def sentence(self) -> str:
        """The one warning line, or "" when there is nothing to say."""
        parts = []
        if self.carried:
            parts.append(f"read {', '.join(self.carried)} as their {PREFIX}* names")
        if self.ignored:
            parts.append(f"ignored {', '.join(self.ignored)} because their {PREFIX}* names are "
                         f"set")
        parts += _withheld_parts(self.withheld)
        if not parts:
            return ""
        return (f"the environment still uses OpenFactory's names: {'; '.join(parts)} — rename "
                f"them to {PREFIX}*, because {FORMER_PREFIX}* names are read only until "
                f"BeeverForge {LAST_READ_BEFORE}")


def _withheld_parts(names: tuple[str, ...]) -> list[str]:
    """The warning's part for the logins `carry_over` withheld, names only; none without any."""
    if not names:
        return []
    renamed = ", ".join(PREFIX + n[len(FORMER_PREFIX):] for n in names)
    return [f"did not read {', '.join(names)}: they are logins, and another install's are never "
            f"accepted — set {renamed} to this deployment's own"]


def _withhold(env: MutableMapping[str, str]) -> tuple[str, ...]:
    """Remove every login of `NEVER_CARRIED` from `env` unread, record them when `env` is this
    process's, and say which were there. Its value is never taken: a scrub, not a read."""
    withheld = tuple(old for old in NEVER_CARRIED if old in env)
    for old in withheld:
        env.pop(old)
    if env is os.environ:
        # THIS PROCESS'S logins, recorded here and not by `warn`: the panel stays closed while
        # one has no new name set, whether or not the entry said what it carried. A mapping of
        # its own is a measurement, and closes nothing.
        _WITHHELD.update(withheld)
    return withheld


def carry_over(environ: MutableMapping[str, str] | None = None) -> CarriedOver:
    """Read every `OPENFACTORY_<SUFFIX>` in `environ` (this process's by default) as
    `BEEVERFORGE_<SUFFIX>`, the new name winning, and remove the former names from it."""
    env = os.environ if environ is None else environ
    withheld = _withhold(env)
    carried, ignored = [], []
    former = sorted(k for k in list(env) if k.startswith(FORMER_PREFIX) and k != FORMER_PREFIX)
    for old in former:
        value = env.pop(old)
        new = PREFIX + old[len(FORMER_PREFIX):]
        if new not in env:
            env[new] = value
            carried.append(old)
        elif env[new] != value:
            ignored.append(old)
    return CarriedOver(carried=tuple(carried), ignored=tuple(ignored), withheld=withheld,
                       own=env is os.environ)


def found() -> tuple[str, ...]:
    """The former names this process has found and said, carried or ignored (the withheld
    logins are `withheld()`'s) — for the doctor's
    list of former names still in use. Every entry calls `warn` after `carry_over`, and
    `carry_over` has removed them from the environment by then, so this is where they are left."""
    return tuple(sorted(_REPORTED.difference(NEVER_CARRIED)))


def ignored() -> tuple[str, ...]:
    """Of `found()`, the names not read because their new name holds another value: these are
    removed, not renamed — renaming one would overwrite the value that is read."""
    return tuple(sorted(_IGNORED))


def withheld() -> tuple[str, ...]:
    """The logins `carry_over` withheld (`NEVER_CARRIED`) from this process's own environment
    (`_WITHHELD`), never from a mapping of its own; `found()` leaves them out (#769). There is
    nothing to rename them to but this deployment's own login. The panel's identity provider asks
    it too, and keeps the panel closed while one of these has no `BEEVERFORGE_*` name set
    (`identity/local.py`)."""
    return tuple(sorted(_WITHHELD))


def _said_logins(done: CarriedOver) -> set[str]:
    """Where the withheld logins of `done` are remembered as said: `_REPORTED` for this process's
    own environment, `_SAID_ASIDE` for a mapping of its own, which never silences it (#769)."""
    return _REPORTED if done.own else _SAID_ASIDE


def _unsaid(done: CarriedOver) -> CarriedOver:
    """Of what `carry_over` did, what this process has not said yet."""
    said = _said_logins(done)
    new = CarriedOver(carried=tuple(n for n in done.carried if n not in _REPORTED),
                      ignored=tuple(n for n in done.ignored if n not in _REPORTED),
                      withheld=tuple(n for n in done.withheld if n not in said), own=done.own)
    return new


def warn(done: CarriedOver, logger: logging.Logger | None = None) -> None:
    """Log what `carry_over` did as ONE warning, naming only what this process has not said yet.

    A deployment that asked for JSON lines has its log set up first, so the line is one JSON
    object like the rest of its log and not a bare line among them."""
    new = _unsaid(done)
    if not new:
        return
    _REPORTED.update(new.carried + new.ignored)
    _IGNORED.update(new.ignored)
    # SAID, NOT RECORDED: only `carry_over` on this process's environment records a withheld
    # login (`_withhold`); a mapping of its own, said here, closes no panel.
    _said_logins(done).update(new.withheld)
    from beeverforge.observability import logs

    if logs.structured():
        logs.configure()
    (logger or log).warning(new.sentence())
