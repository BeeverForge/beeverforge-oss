"""What this platform still reads that a later release drops: old names and replaced ways (#264).

ONE REGISTER, SO A CUT CANNOT FORGET ONE, AND NO RELEASE'S NOTES EITHER. Every version's notes
list each entry's `said` with its `removed_in` (`scripts/release_notes.py` reads this file with
`ast`, never imports it), so the names stay announced in every release up to the one that drops
them, not only in the release that kept them. A compatibility path promised "until 1.1" in a release
note is a promise only while something remembers it at 1.1. Each entry here is that memory:
`tests/test_what_a_release_removes_is_registered.py` fails once the package's own version reaches
an entry's `removed_in`, naming the entry, so the release that is meant to drop it cannot be cut
with it still in.

Adding an entry is one line in `REMOVALS`; the code that serves the old name reads its release
from here (`removed_in(...)`) instead of spelling it again.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Removal:
    #: the key code asks by (`removed_in(key)`)
    key: str
    #: the release that no longer has it: "1.1" means every 1.1 version, its pre-releases included
    removed_in: str
    #: what goes, for the person cutting that release
    what: str
    #: what is still read, as a reader of the release notes says it: every version's notes list
    #: it with `removed_in` until that release (`scripts/release_notes.py`, #264). No full stop,
    #: no source path
    said: str = ""
    #: the shipped files that still say the old name for it, by path from the repository's root:
    #: removing the entry removes the name from each, and the guard that holds new code to
    #: BeeverForge's names allows an `openfactory` name only in a file an entry or its own list
    #: of names kept with no end names (`tests/test_new_code_says_no_openfactory_name.py`)
    paths: tuple[str, ...] = ()


REMOVALS: tuple[Removal, ...] = (
    Removal("openfactory-command", "1.1",
            "OpenFactory 0.7's `openfactory` console script, an alias of `beeverforge` "
            "(`beeverforge/former_command.py`, its `[project.scripts]` row in pyproject.toml)",
            said="the `openfactory` command, an alias of `beeverforge`",
            paths=("beeverforge/former_command.py", "pyproject.toml",
                   "beeverforge/former_in_use.py")),
    Removal("openfactory-import", "1.1",
            "OpenFactory 0.7's `openfactory` import name, an alias of the `beeverforge` package "
            "(`openfactory/__init__.py`, its `packages.find` entry in pyproject.toml and its "
            "COPY in the three Dockerfiles)",
            said="the `openfactory` import name, an alias of the `beeverforge` package",
            paths=("openfactory/__init__.py", "pyproject.toml", "docker/cli.Dockerfile",
                   "docker/sandbox.Dockerfile", "docker/worker.Dockerfile",
                   "beeverforge/former_in_use.py")),
    Removal("openfactory-environment", "1.1",
            "OpenFactory 0.7's `OPENFACTORY_*` environment names, read as `BEEVERFORGE_*` "
            "(`beeverforge/former_names.py`)",
            said="`OPENFACTORY_*` environment variables, read as their `BEEVERFORGE_*` names",
            paths=("beeverforge/former_names.py", "beeverforge/former_in_use.py")),
    Removal("openfactory-adapters", "1.1",
            "OpenFactory 0.7's `openfactory.adapters` entry-point group, scanned after "
            "`beeverforge.adapters` (`FORMER_GROUP` in `beeverforge/plugins.py`)",
            said="add-ons registered under the `openfactory.adapters` entry-point group, "
                 "now `beeverforge.adapters`",
            paths=("beeverforge/plugins.py", "beeverforge/former_in_use.py")),
    Removal("openfactory-documents", "1.1",
            "OpenFactory 0.7's evidence pack and thresholds file, `openfactory.certify/1` and "
            "`openfactory.certify.thresholds/1`, read by `beeverforge certify verify` "
            "(`FORMER_PACK_SCHEMA` and its `enum` entry in `beeverforge/certify/schema.py` and "
            "`pack.schema.json`, `FORMER_THRESHOLDS_SCHEMA` in `beeverforge/certify/verify.py`)",
            said="OpenFactory 0.7's evidence packs and thresholds files, `openfactory.certify/1` "
                 "and `openfactory.certify.thresholds/1`, read by `beeverforge certify verify`",
            paths=("beeverforge/certify/schema.py", "beeverforge/certify/verify.py",
                   "beeverforge/certify/pack.schema.json")),
    Removal("openfactory-handoff", "1.1",
            "OpenFactory 0.7's handoff contract name, `openfactory.handoff/1`, and a handoff's "
            "`.openfactory/` folder, read by the handoff check (`FORMER_SCHEMA` in "
            "`beeverforge/contracts/handoff.py`, `namespace.FORMER_DIR` in "
            "`beeverforge/handoff.py`)",
            said="OpenFactory 0.7's handoff contract name, `openfactory.handoff/1`, and a "
                 "handoff's `.openfactory/` folder, read by `beeverforge handoff check`",
            paths=("beeverforge/contracts/handoff.py", "beeverforge/handoff.py")),
    Removal("openfactory-temporal-names", "1.0",
            "OpenFactory 0.7's Temporal task queue, polled by a second worker, and its "
            "`openfactory-` workflow ids, read beside BeeverForge's "
            "(`FORMER_TASK_QUEUE` and `FORMER_WORKFLOW_ID_PREFIX` in "
            "`beeverforge/runtime/temporal/__init__.py`)",
            said="work an OpenFactory 0.7 deployment left in Temporal, on its `openfactory-jobs` "
                 "task queue and under its `openfactory-` workflow ids",
            paths=("beeverforge/runtime/temporal/__init__.py",
                   "beeverforge/runtime/temporal/schedule.py")),
    Removal("approver-store", "1.1",
            "the approver store: `beeverforge/approvals.py`, the `beeverforge approver` commands, "
            "and the name and password `approve_prod` and `promote` still read "
            "(`_the_old_way` in `beeverforge/actions/catalog.py`, ADR-0057 D5); the password "
            "hashing `beeverforge/identity/people.py` takes from `approvals.py` stays",
            said="the approver store (`~/.beeverforge/approvers.json`, `BEEVERFORGE_APPROVERS`, "
                 "`BEEVERFORGE_APPROVERS_FILE` and `beeverforge approver`), now the `approver` "
                 "role granted in the registry's `roles:` or by the identity provider's groups"),
)


def removed_in(key: str) -> str:
    """The release that removes `key`'s entry. A key nobody registered is a programming error."""
    for entry in REMOVALS:
        if entry.key == key:
            return entry.removed_in
    raise KeyError(f"no removal registered as {key!r} in beeverforge/deprecations.py")


def _release(version: str) -> tuple[int, ...]:
    """The numeric release of a version, trailing zeros dropped: `0.2.0.dev0` → (0, 2),
    `1.1.0` → (1, 1). Dropped so `1.1.0` and `1.1` are ONE release: as tuples `(1, 1, 0)` is
    greater than `(1, 1)`, which would read the removing release as already past it."""
    found = re.match(r"\d+(?:\.\d+)*", version.strip())
    if not found:
        raise ValueError(f"{version!r} is not a version")
    parts = [int(p) for p in found.group(0).split(".")]
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def due(version: str) -> list[Removal]:
    """The entries `version` must no longer carry: those whose `removed_in` it has reached. A
    pre-release of the removing release counts — its code is the release's code."""
    return [e for e in REMOVALS if _release(version) >= _release(e.removed_in)]
