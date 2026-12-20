"""Which of a card's failing tests are already red on the base (#1143, part a of #1123).

A test that fails on `main` parks every card that runs the suite, and no repair can fix it: the
agent is told not to touch tests, and the cause is not in its diff. When a gate fails, the failed
test IDs — and only those — are run again on the base commit, in the same box. A failure that is
red there too is not the card's.

THE ANSWER IS "UNKNOWN" MORE OFTEN THAN IT IS "RED", AND UNKNOWN IS NEVER A PASS. `compare`
returns None when the base cannot be checked out, the gate names no test (or not every one it
counts), the gate is not pytest, or the rerun errors or times out; the caller then treats the card
as failed, exactly as before this existed. A test that fails on the card and passes on the base —
a flaky one included — counts against the card.

THE BASE CHECKOUT IS A SIBLING WORKTREE, NEVER THE CARD'S: it is added detached under a name
hashed from the branch and the commit (so a retry meets its own leftover and clears it), and
removed in a `finally` on success, failure and timeout alike. The card's work tree is not read
or written.
"""

from __future__ import annotations

import hashlib
import json
import logging
import posixpath
import re
import shlex
import subprocess
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from beeverforge.adapters.sandbox.base import Workspace
from beeverforge.contracts import ValidationResult

log = logging.getLogger("beeverforge.base_red")

#: The most a rerun may take, whatever the gate's own budget.
RERUN_TIMEOUT = 600


def rerun_timeout(gate_seconds: int) -> int:
    """What a rerun is given: half of the gate's own timeout, never more than `RERUN_TIMEOUT` —
    so it is strictly under the budget it answers, even for a gate declared under ten minutes."""
    return max(1, min(RERUN_TIMEOUT, (gate_seconds - 1) // 2))

_SEPARATORS = {"&&", ";", "||", "|"}
_CONFIG_FLAGS = {"-c", "--config-file", "--rootdir", "-p", "-o"}
_HEADER = re.compile(r"^_{3,} (.+?) _{3,}$")
_SECTION = re.compile(r"^={3,}")
_NOT_FOUND = re.compile(r"not found: (\S+)")
#: How many ids the base may lack before the rerun gives up: each costs one more (fast) run.
_MAX_ABSENT = 20
_SUMMARY = re.compile(r"^(?:FAILED|ERROR) (\S+)")


class _Box(Protocol):
    def run(self, *, workspace: Workspace, command: str, timeout: int) -> tuple[int, str]: ...


@dataclass(frozen=True)
class BaseComparison:
    """What the rerun on the base says about a gate's failing tests."""

    #: Red on the gate AND on the base, and not named by the card's criteria — not the card's.
    base_red: tuple[str, ...] = ()
    #: Every other failing test: the card answers for these.
    owed: tuple[str, ...] = ()
    #: The (file, name) pairs behind `base_red`, for cutting them out of a repair brief.
    base_red_pairs: frozenset[tuple[str, str]] = frozenset()
    #: `(gate_key, test id)` for each of `base_red`: the gate it failed in, which a project hold
    #: keeps so a later prove is read against the same gate and no other.
    base_red_gates: tuple[tuple[str, str], ...] = ()

    @property
    def settled(self) -> bool:
        """The gate is red only on tests that are red on the base: no repair is owed."""
        return bool(self.base_red) and not self.owed


def test_id(file: str, name: str) -> str:
    return f"{file}::{name}" if name else file


def runner_of(command: str) -> str | None:
    """The part of a gate's command that runs pytest, without its other arguments — or None when
    the gate is not a pytest invocation (`make test`), which this cannot rerun by ID."""
    try:
        tokens = shlex.split(command)
    except ValueError:
        return None
    for i, tok in enumerate(tokens):
        if tok.rsplit("/", 1)[-1] == "pytest":
            start = max((j + 1 for j, t in enumerate(tokens[:i]) if t in _SEPARATORS), default=0)
            head = tokens[start:i + 1] + _config_flags(tokens[i + 1:])
            return shlex.join(head)
    return None


def workdir_of(command: str) -> str | None:
    """The directory a gate `cd`s into before it runs pytest, relative to the tree ("" for none) —
    or None when it is one the rerun cannot stand in on the base (absolute, or out of the tree)."""
    try:
        tokens = shlex.split(command)
    except ValueError:
        return None
    where = ""
    for i, tok in enumerate(tokens):
        if tok.rsplit("/", 1)[-1] == "pytest":
            break
        if tok == "cd" and (i == 0 or tokens[i - 1] in _SEPARATORS) and i + 1 < len(tokens):
            where = posixpath.normpath(posixpath.join(where or ".", tokens[i + 1]))
            if where == ".":
                where = ""
            if where.startswith(("/", "..", "~", "$", "-")):
                return None
    return where


def _config_flags(rest: list[str]) -> list[str]:
    """The gate's options that decide WHICH config pytest reads, so the rerun reads it too."""
    kept: list[str] = []
    i = 0
    while i < len(rest):
        tok = rest[i]
        if tok in _CONFIG_FLAGS and i + 1 < len(rest) and rest[i + 1] not in _SEPARATORS:
            kept += [tok, rest[i + 1]]
            i += 2
            continue
        if tok in _SEPARATORS:
            break
        if tok.startswith(("--rootdir=", "--config-file=")):
            kept.append(tok)
        i += 1
    return kept


def _named(file: str, name: str, criteria: str) -> bool:
    """Whether the card's criteria name this test, or a file it lives in."""
    base = file.rsplit("/", 1)[-1]
    if re.search(rf"(?<![\w.-]){re.escape(base)}(?![\w.])", criteria):
        return True
    func = name.split("::")[-1].split("[")[0]
    return bool(func) and re.search(rf"(?<!\w){re.escape(func)}(?!\w)", criteria) is not None


def _checkout_dir(branch: str, ref: str, scope: str = "") -> str:
    """The base checkout's folder: one per job. `scope` is the project and the job, because two
    projects can hold the same branch name and the same base commit at once."""
    digest = hashlib.sha256(f"{scope}\0{branch}\0{ref}".encode()).hexdigest()[:16]
    return f"{tempfile.gettempdir()}/beeverforge-base-{digest}"


def _anchored(runner: str, workdir: str = "") -> str:
    """`runner` with a relative interpreter (`.venv/bin/python`) made absolute against the card's
    own tree — the base checkout has no `.venv` of its own. `$root` is the card's tree, taken
    before the `cd`, so this holds on any box whatever its path to the tree. A gate that `cd`s
    first wrote the interpreter relative to THAT directory, so it is anchored there."""
    tokens = shlex.split(runner)
    if tokens and "/" in tokens[0] and not tokens[0].startswith(("/", "~", "$", "-")):
        rest = shlex.join(tokens[1:])
        base = f"{shlex.quote(workdir)}/" if workdir else ""
        return f'"$root"/{base}{shlex.quote(tokens[0].removeprefix("./"))} {rest}'.rstrip()
    return runner


def _rerun(box: _Box, ws: Workspace, ref: str, runner: str, ids: list[str],
           parse: Callable[[str], set[tuple[str, str]]], timeout: int, workdir: str = "",
           scope: str = "") -> set[tuple[str, str]] | None:
    """The tests among `ids` that fail on `ref`, or None when that could not be established."""
    branch = ws.branch
    where = shlex.quote(_checkout_dir(branch, ref, scope))
    # only the entry for the tree THIS code added is dropped: a prune would also forget every
    # other worktree whose folder happens to be missing at the moment
    drop = f"git worktree remove --force {where} >/dev/null 2>&1; rm -rf {where}"
    try:
        box.run(workspace=ws, command=drop, timeout=60)  # a leftover of an earlier try
        rc, out = box.run(workspace=ws, timeout=120,
                          command=f"git worktree add --detach {where} {shlex.quote(ref)}")
        if rc != 0:
            log.warning("could not check %s out to compare against it: %s", ref, out[-200:])
            return None
        remaining = list(ids)
        # ONE DEADLINE FOR THE WHOLE COMPARISON, so the runs after a usage error together stay
        # inside what the first was given
        deadline = time.monotonic() + timeout
        inside = f"{where}/{shlex.quote(workdir)}" if workdir else where
        for _ in range(_MAX_ABSENT + 1):
            if not remaining:
                return set()  # none of them exists on the base: none of them is red there
            left = int(deadline - time.monotonic())
            if left < 1:
                log.warning("the rerun on %s ran out of time — no comparison", ref)
                return None
            quoted = " ".join(shlex.quote(i) for i in remaining)
            rc, out = box.run(
                workspace=ws, timeout=left,
                command=(f'root="$PWD"; cd {inside} && {_anchored(runner, workdir)} -q '
                         f"-p no:cacheprovider -rfE {quoted}"))
            if rc == 0:
                return set()
            if rc == 1:
                return parse(out) or None  # a reading that might be partial is not a reading
            # 4 is a usage error: pytest names the first id the base does not have (a test the
            # card added). It cannot be red there, so it is left out and the rest are rerun.
            missing = _NOT_FOUND.search(out) if rc == 4 else None
            arg = missing.group(1) if missing else ""
            gone = [i for i in remaining if arg.endswith(i)] if arg else []
            if not gone:
                log.warning("the rerun on %s exited %s — no comparison", ref, rc)
                return None
            remaining = [i for i in remaining if i not in gone]
        return None
    except Exception as exc:  # a timeout or a dead box is "unknown", never a pass
        log.warning("the rerun on the base failed (%s) — no comparison", str(exc)[:160])
        return None
    finally:
        try:
            box.run(workspace=ws, command=drop, timeout=60)
        except Exception as exc:  # logged: the sibling is the only thing left
            log.warning("could not remove the base checkout %s (%s)", where, str(exc)[:160])


_FULL_SHA = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")
_SHORT_SHA = re.compile(r"[0-9a-f]{4,63}")


def gate_key(name: str, command: str) -> str:
    """What a stored red set is filed under: the gate's name, its command and the directory it
    runs from. A test id is relative to that directory, so two gates can share an id and not a
    test; the set of one is never the set of the other."""
    return json.dumps([name, command, workdir_of(command)])


def normalised_commit(text: str | None) -> str:
    """`text` as a full lower-case commit id, or "" when it is not one (a short id, a branch)."""
    got = (text or "").strip().lower()
    return got if _FULL_SHA.fullmatch(got) else ""


def full_commit(ref: str, cwd: Path | str | None = None) -> str:
    """The full commit `ref` names, or "" when it names none or that cannot be asked: a full id is
    taken as it is, a short hex id is resolved by `git rev-parse` in `cwd` — the HOST checkout,
    and never the orchestrator's own directory when none is named — a branch name is no commit pin
    and gives "". Platform action: resolve the base commit; a failure is unknown, and the caller
    then reruns on the base."""
    got = (ref or "").strip().lower()
    if _FULL_SHA.fullmatch(got):
        return got
    if not _SHORT_SHA.fullmatch(got) or cwd is None or not Path(cwd).is_dir():
        return ""
    return _named_in(cwd, got)


def _named_in(cwd: Path | str, name: str) -> str:
    """The full id `name` stands for in the host checkout `cwd`, "" when it stands for none.

    NAMED, AND NEVER OPENED (#382). A job has written this checkout's git configuration by now.
    Asked for `<name>^{commit}`, git opens the commit, and one that is missing is fetched from a
    remote the configuration names, by a program the configuration names
    (`remote.<any>.uploadpack`): it ran here with the worker's token in its environment (git
    2.50.1). The bare name is looked up and nothing is opened, so nothing is fetched."""
    try:
        done = subprocess.run(["git", "rev-parse", "--verify", "--quiet", name],
                              cwd=cwd, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("could not resolve %s to a commit (%s)", name, str(exc)[:160])
        return ""
    return normalised_commit(done.stdout) if done.returncode == 0 else ""


def resolve_in_checkout(ref: str, cwd: Path | str | None) -> str:
    """The full commit a branch (or any ref) names in the HOST checkout `cwd`, or "" when it names
    none or that cannot be asked. Platform action: resolve the base commit (`git rev-parse` on the
    host, never in the box); a failure is unknown, and the caller then reruns on the base."""
    name = (ref or "").strip()
    if not name or name.startswith("-") or cwd is None or not Path(cwd).is_dir():
        return ""
    return _named_in(cwd, name)


def stored_red_set(project: str, ref: str, *, root: Path | None = None,
                   cwd: Path | str | None = None) -> dict[str, frozenset[str]] | None:
    """The test ids `box prove` measured as red on the base, per gate (`gate_key`), when `ref` IS
    the commit it measured them at AND in the image the box runs now (#1144) — else None: no
    proof, a proof from before the red set existed, a damaged one, another commit (a short id of
    the same commit counts as it), another image, or `ref` a branch name rather than a commit.
    None is never "nothing is red"; the caller reruns on the base.

    Platform actions relied on: read the proof record (`box_prove.load`, which treats an
    unreadable file as absent), resolve the base commit (`full_commit`), read the image digest
    (`box_prove.current_image`, a local read); each failing to None."""
    commit = full_commit(ref, cwd)
    if not commit:
        return None
    try:
        from beeverforge import box_prove

        proof = box_prove.load(project, root=root)
        if proof is None or proof.red_gates is None or proof.red_commit != commit:
            return None
        if proof.red_image != box_prove.current_image(proof):
            return None
    except Exception as exc:  # unknown is "rerun", never a pass
        log.warning("could not read the stored red set of %s (%s)", project, str(exc)[:160])
        return None
    return {k: frozenset(v) for k, v in proof.red_gates.items()}


def compare(*, sandbox: _Box, ws: Workspace, ref: str, failing: list[ValidationResult],
            parse: Callable[[str], set[tuple[str, str]]], criteria: str,
            timeout: int | None = None, gate_seconds: dict[str, int] | None = None,
            scope: str = "",
            stored: dict[str, frozenset[str]] | None = None) -> BaseComparison | None:
    """Rerun the failed test IDs of each failing gate on `ref`; None when it cannot be said.

    `stored` is what `box prove` measured at `ref` itself (`stored_red_set`), per gate: for a
    failing gate that HAS an entry, a failing test is red on the base exactly when it is in that
    entry — never in another gate's — and the box is not called. A gate with no entry is rerun.

    Each rerun gets `rerun_timeout` of ITS gate's own timeout (`gate_seconds`, by gate name), so it
    is strictly under it; `timeout` fixes it instead."""
    if not failing:
        return None
    base_red: set[tuple[str, str]] = set()
    owed: set[tuple[str, str]] = set()
    by_gate: set[tuple[str, str]] = set()
    for gate in failing:
        tests = parse(gate.output_tail)
        runner = runner_of(gate.command)
        workdir = workdir_of(gate.command)
        if not tests or runner is None or workdir is None:
            return None
        ids = sorted(test_id(f, n) for f, n in tests)
        budget = timeout if timeout is not None else rerun_timeout(
            (gate_seconds or {}).get(gate.name, 2 * RERUN_TIMEOUT))
        on_base: set[tuple[str, str]] | None
        entry = stored.get(gate_key(gate.name, gate.command)) if stored is not None else None
        if entry is not None:
            on_base = {t for t in tests if test_id(*t) in entry}
        else:
            on_base = _rerun(sandbox, ws, ref, runner, ids, parse, budget, workdir, scope)
        if on_base is None:
            return None
        for t in tests:
            if t in on_base and not _named(*t, criteria):
                base_red.add(t)
                by_gate.add((gate_key(gate.name, gate.command), test_id(*t)))
            else:
                owed.add(t)
    return BaseComparison(
        base_red=tuple(sorted(test_id(*t) for t in base_red)),
        owed=tuple(sorted(test_id(*t) for t in owed)),
        base_red_pairs=frozenset(base_red), base_red_gates=tuple(sorted(by_gate)))


def without(output: str, base_red: frozenset[tuple[str, str]] | set[tuple[str, str]]) -> str:
    """`output` of a pytest run with the base-red tests' tracebacks and summary lines cut out, so
    a repair brief names only what the card owes."""
    ids = {test_id(*t) for t in base_red}
    dotted = {n.replace("::", ".") for _, n in base_red if n}
    kept: list[str] = []
    skipping = False
    for line in output.splitlines():
        header = _HEADER.match(line)
        if header:
            skipping = header.group(1) in dotted
        elif _SECTION.match(line):
            skipping = False
        summary = _SUMMARY.match(line)
        if skipping or (summary and summary.group(1) in ids):
            continue
        kept.append(line)
    return "\n".join(kept) + ("\n" if output.endswith("\n") else "")
