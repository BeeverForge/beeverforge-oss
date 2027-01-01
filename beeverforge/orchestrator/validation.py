"""Resolve which components a diff touched, which validation commands apply, and
whether the diff outgrew what one ticket should be.

The diff is the source of truth for touched components (ADR-0001 D-6). Applicable
validation = repo-wide ∪ (for each touched component: its stack preset ∪ its own
overrides), with precedence preset < repo-wide < component-specific.

`scope_explosion` is D-6's OTHER half, and until it existed here it was a promise with
no code behind it: the manifest has carried `max_touched_components`/`max_diff_lines`
since before ADR-0013's transitional plan-gate rewrite, commented "abort to refinement
past this" — and nothing ever read them. ADR-0002 §3 names this explicitly as the
COMPLEMENT to the pre-execution plan gate: the plan gate catches an oversized ticket
before any code is written (a judgment about the request); this catches it after,
from what the ticket actually became (a fact about the diff) — the same discipline
D-6 applies to touched components applied to their COUNT.
"""

from __future__ import annotations

from beeverforge.contracts import Manifest
from beeverforge.policy import load_preset


def resolve_touched_components(diff_paths: list[str], manifest: Manifest) -> list[str]:
    touched: list[str] = []
    for name, comp in manifest.components.items():
        if any(_touches(p, comp.path) for p in diff_paths):
            touched.append(name)
    return touched


def _touches(path: str, pattern: str) -> bool:
    """Whether one diff path falls under one component's declared path.

    FOUND LIVE BY THE FIRST fx-mono RUN (F-03, 2026-08-04). `Component.path` is documented as a
    GLOB — the docs' own example is `services/api/**` — and this resolver treated it as a string
    prefix: no diff path starts with the literal characters `functions/**/`, so every component
    declared in the documented shape was INVISIBLE. The per-component gates never ran (the
    repo-wide one masked it), `touched_components` came back empty, and the scope-explosion cap
    had nothing to count. Silently, on every manifest that followed the documentation.

    Glob characters → fnmatch (whose `*` crosses `/`, so `dir/**` covers the whole subtree and
    `dir/*.py` reaches nested files too — the generous reading, documented rather than
    surprising). No glob characters → the original prefix rule, unchanged: `services/api` covers
    `services/api/routes.py` and never `services/api2/…`."""
    pattern = pattern.rstrip("/")
    if any(ch in pattern for ch in "*?["):
        from fnmatch import fnmatch

        # `dir/**` must also cover a file directly at `dir`'s root and the dir itself
        bare = pattern.rstrip("*").rstrip("/")
        return fnmatch(path, pattern) or path == bare or path.startswith(bare + "/")
    return path == pattern or path.startswith(pattern + "/")


def _set_end(pattern: str, at: int) -> int:
    """Where the `[...]` set opened at `pattern[at]` ends (the index of its `]`), or -1 when fnmatch
    reads that `[` as the character itself because nothing closes it. fnmatch's own scan: a `!`
    first negates, and a `]` first (after the `!`) is a member, not the end."""
    j = at + 1
    if j < len(pattern) and pattern[j] == "!":
        j += 1
    if j < len(pattern) and pattern[j] == "]":
        j += 1
    while j < len(pattern) and pattern[j] != "]":
        j += 1
    return j if j < len(pattern) else -1


def opens_a_set_it_never_closes(pattern: str) -> bool:
    """Whether some `[` of `pattern` opens a set nothing closes — which fnmatch reads as the
    character `[`, never what a person who wrote a set meant. A `]` with no `[` before it is the
    character too, and harmless: counting the two (`a]b[`: one of each) passed an open set."""
    i = 0
    while i < len(pattern):
        if pattern[i] == "[":
            end = _set_end(pattern, i)
            if end < 0:
                return True
            i = end
        i += 1
    return False


#: one piece of a path pattern: a one-character fnmatch pattern, or None for a `*`
_Piece = str | None


def _one(ch: str) -> str:
    """`ch` as a one-character fnmatch pattern that matches only itself."""
    return f"[{ch}]" if ch in "*?[" else ch


def _pieces(pattern: str) -> list[_Piece]:
    """`pattern` as fnmatch reads it, one piece per position: a one-character pattern (`?`, a set,
    or the character itself) for each character a path has there, and None for a `*` — any run of
    characters, `/` included."""
    out: list[_Piece] = []
    i = 0
    while i < len(pattern):
        ch = pattern[i]
        if ch == "*":
            if not out or out[-1] is not None:
                out.append(None)
        elif ch == "?":
            out.append("?")
        elif ch == "[" and (end := _set_end(pattern, i)) >= 0:
            out.append(pattern[i:end + 1])
            i = end
        else:
            out.append(_one(ch))
        i += 1
    return out


def _forms(pattern: str) -> list[list[_Piece]]:
    """The paths `_touches` lets fall under `pattern`, as the piece lists any of which they match:
    the glob as fnmatch reads it, plus — for a glob — its bare prefix and what is under it, or —
    for a plain path — the path itself and what is under it."""
    pattern = pattern.rstrip("/")
    if any(ch in pattern for ch in "*?["):
        bare: list[_Piece] = [_one(ch) for ch in pattern.rstrip("*").rstrip("/")]
        return [_pieces(pattern), bare, [*bare, "/", None]]
    plain: list[_Piece] = [_one(ch) for ch in pattern]
    return [plain, [*plain, "/", None]]


def _a_character_of_both(a: str, b: str) -> str | None:
    """A character both one-character patterns match, or None. A set is ranges and single
    characters, or the rest of them, so where two meet begins at the first character, at a
    character either names, or one past it: those are all that need asking."""
    from fnmatch import fnmatchcase

    named = set(a + b)
    asked = sorted({"\x00", *named, *(chr(ord(ch) + 1) for ch in named if ord(ch) < 0x10FFFF)})
    return next((ch for ch in asked if fnmatchcase(ch, a) and fnmatchcase(ch, b)), None)


def _a_path_matching_both(a: list[_Piece], b: list[_Piece]) -> str | None:
    """The shortest string both piece lists match, or None: a walk over the pairs of positions,
    where a `*` may end, or take the next character the other side's piece takes."""
    from collections import deque

    came: dict[tuple[int, int], tuple[tuple[int, int], str] | None] = {(0, 0): None}
    todo = deque([(0, 0)])
    while todo:
        i, j = here = todo.popleft()
        if i == len(a) and j == len(b):
            path: list[str] = []
            while (step := came[here]) is not None:
                here, ch = step
                path.append(ch)
            return "".join(reversed(path))
        pa = a[i] if i < len(a) else ""
        pb = b[j] if j < len(b) else ""
        steps: list[tuple[tuple[int, int], str | None]] = []
        if pa is None:
            steps.append(((i + 1, j), ""))                           # the star ends here
            if pb:
                steps.append(((i, j + 1), _a_character_of_both("?", pb)))  # it takes b's one
        if pb is None:
            steps.append(((i, j + 1), ""))
            if pa:
                steps.append(((i + 1, j), _a_character_of_both(pa, "?")))
        if pa and pb:
            steps.append(((i + 1, j + 1), _a_character_of_both(pa, pb)))
        for there, taken in steps:
            if taken is not None and there not in came:
                came[there] = (here, taken)
                todo.append(there)
    return None


def a_path_under_both(a: str, b: str) -> str | None:
    """A path that falls under both `a` and `b`, each read as `_touches` reads a component's path,
    or None when no path does. What `globs_overlap` decides by, named so a reader — or a test —
    can check it with `_touches` itself."""
    found = [p for x in _forms(a) for y in _forms(b)
             if (p := _a_path_matching_both(x, y)) is not None]
    return min(found, key=len) if found else None


def globs_overlap(a: str, b: str) -> bool:
    """Whether some path falls under both `a` and `b`, each read as `_touches` reads a component's
    path — WHICHEVER OF THE TWO IS WIDER (#1323, review F1). An area `app/**` and a serial path
    `app/composition.py` meet, and so do `migrations/versions/**` and `migrations`; `app/**` and
    `application/**` do not. Matching one way only, a glob wider than the path it was asked about
    never met it."""
    return a_path_under_both(a, b) is not None


def as_gate(value):
    """A `Gate` from either shape a manifest may hold. One place, because a consumer that has to
    remember both is a consumer that will forget: `box prove`, the command hash, the runner and
    the conformance floor all read this map."""
    from beeverforge.contracts.manifest import Gate

    if isinstance(value, Gate):
        return value
    # A MAPPING, because a PRESET never passes through Manifest validation — `load_preset` is
    # `yaml.safe_load`, so its gates arrive as plain dicts. `Gate(command=str(value))` turned one
    # into `command="{'command': 'semgrep …', 'advisory': True}"` and the platform would have run
    # a dict's repr as a shell command: a silent, total failure of the gate, on the preset shipped
    # to make security free. Found by asserting the preset's property rather than reading it.
    if isinstance(value, dict):
        return Gate(**value)
    return Gate(command=str(value))


def gate_commands(gates: dict) -> dict[str, str]:
    """`{name: command}` — for the consumers that only ever wanted the string (the proof, the
    hash). Keeping them on strings is what makes the schema change invisible to them."""
    return {name: as_gate(g).command for name, g in (gates or {}).items()}


def advisory_gates(gates: dict) -> frozenset[str]:
    """The names a project declared ADVISORY — the sibling `gate_commands` deliberately drops.

    `gate_commands` returns `{name: command}` and says why: consumers that only ever wanted the
    string stay invisible to a schema change. `box prove` is one of them, and the flag going
    missing at that seam is #11's second half — the proof demanded rc==0 from a gate the project
    had already said should not stop anything, and `gate_reason` then held every card.

    Its own function rather than a widened return, because the hash `_hash_commands` builds from
    the commands must not move: a proof is invalidated when the COMMANDS change, and a project
    flipping a gate to advisory has not changed what the box runs."""
    return frozenset(name for name, g in (gates or {}).items() if as_gate(g).advisory)


def gate_timeout(value, default: int) -> int:
    """The seconds ONE gate is given: its declared `timeout_minutes`, else `default`.

    One formula for the job and the proof (#70). `box prove` used to run every gate with the box's
    own default and ignore the declaration, so a suite that needed longer passed in every job and
    could never be proven — and pickup stayed held behind a proof nobody could take."""
    minutes = as_gate(value).timeout_minutes
    return minutes * 60 if minutes else default


def gate_seconds(value, manifest) -> int:
    """The seconds a gate of `manifest` is given: its own, else the project's
    (`timeouts.gate_minutes`)."""
    return gate_timeout(value, manifest.timeouts.gate_minutes * 60)


def gate_time(name: str, value, manifest) -> tuple[int, str]:
    """The minutes gate `name` is given, and the key of the manifest that gives it more."""
    own = as_gate(value).timeout_minutes
    return (gate_seconds(value, manifest) // 60,
            f"validate.{name}.timeout_minutes" if own else "timeouts.gate_minutes")


def gate_stopped(name: str, value, manifest) -> str:
    """The line a gate that reached its time opens its output with: how long it had, and what gives
    it more."""
    minutes, key = gate_time(name, value, manifest)
    return (f"[stopped after {minutes} minutes, the longest this gate may take: it did not "
            f"say what it found. `{key}` in `.beeverforge/project.yaml` gives it more]\n")


#: What a POSIX shell answers when the command itself never ran: 127 = not found, 126 = found and
#: not executable. Both are the shell's verdict on the COMMAND, produced before the gate had a
#: chance to say anything about the code.
_NEVER_RAN_CODES = (126, 127)

#: A command the system killed (SIGKILL): 137 from a shell or `docker exec`, -9 when the process
#: is the one waited on. Usually the kernel taking memory back. OUR OWN wall never ends so: a box
#: answers it with `timeouts.TIMEOUT_EXIT` and its marker.
KILLED_EXITS = (137, -9)

#: And what it says while doing it — required as well as the code, because a gate is an arbitrary
#: command and may exit 127 for reasons of its own. Both together keep a real failure a real
#: failure. The wordings differ by shell and all of them contain one of these: dash says
#: `ruff: not found`, bash `ruff: command not found`, and an unexecutable file gives
#: `Permission denied` or `cannot execute`.
_NEVER_RAN_SAID = ("not found", "no such file or directory", "permission denied", "cannot execute")


def could_not_run(exit_code: int, output: str) -> str:
    """Why this gate says nothing of the code — the shell's line saying it never ran, or that it
    was killed (`KILLED_EXITS`) — and `""` when it ran and reported on the code.

    A GATE THAT COULD NOT RUN IS NOT A GATE THAT FAILED, and everything downstream was about to
    treat them identically: a non-zero gate sends the diff to `agent.repair`, and no agent can
    install a binary. It burns the project's repair budget on a file that is not the problem and
    then parks the job as *"validations failed after 3 repair attempt(s)"* — a sentence about the
    code, for a box that is missing a tool. The operator who reads it goes and looks at the diff.

    THE SAME QUESTION `box_prove` ASKS AT ONBOARDING, asked again at the only other moment it can
    change. That proof covers the gates a component declares when the image is built; this covers
    everything after — a gate added to the manifest since, a repo-wide role `component_gates`
    deliberately skips, an image rebuilt without a tool, a PATH that differs from the one the
    proof ran under.

    RETURNS THE LINE RATHER THAN A BOOLEAN because the line names the tool, and the whole value of
    the distinction is that the person told about it can act: `/bin/sh: 1: ruff: not found` is a
    sentence somebody can fix, and `True` is not.
    """
    if exit_code in KILLED_EXITS:
        return (f"it was killed (exit {exit_code}) before it could say what it found, most often "
                "for lack of memory")
    if exit_code not in _NEVER_RAN_CODES:
        return ""
    for line in (output or "").splitlines():
        if any(said in line.lower() for said in _NEVER_RAN_SAID):
            return line.strip()[:200]
    return ""


def applicable_validations(touched: list[str], manifest: Manifest) -> dict:
    cmds: dict[str, str] = {}
    # 1. preset base for each touched component's stack
    for name in touched:
        comp = manifest.components[name]
        cmds.update(load_preset(comp.stack).get("validate", {}))
    # 2. repo-wide overlays the presets (the project's explicit choice wins)
    cmds.update(manifest.validation)
    # 3. component-specific overrides win for their area
    for name in touched:
        cmds.update(manifest.components[name].validation)
    return cmds


def scope_explosion(touched: list[str], diff: str, manifest: Manifest) -> str:
    """Why this diff has grown past what one ticket should be, or "" when it hasn't.

    TWO SEPARATE SHAPES OF EXPLOSION, checked independently because either can happen
    without the other: a ticket can spread across many components while touching only a
    few lines in each (a rename that ripples), or grow enormous within a single
    component (one function nobody split). `max_touched_components` catches the first;
    `max_diff_lines` catches the second. Neither threshold is required — `None` (the
    manifest default) means this project has not opted in, and the check is silent.

    COUNTS `+`/`-` CONTENT LINES ONLY. `git diff`'s own `+++`/`---` file headers use the
    same prefix as an added/removed blank line; counting them would over-report by
    exactly the number of files touched, worst on a diff that adds many small files."""
    cap = manifest.max_touched_components
    if cap is not None and len(touched) > cap:
        return (f"the diff touches {len(touched)} components ({', '.join(sorted(touched))}) — "
                f"past this project's limit of {cap}. That is more than one outcome; split it.")
    limit = manifest.max_diff_lines
    if limit is not None:
        changed = sum(1 for line in diff.splitlines()
                     if line.startswith(("+", "-")) and not line.startswith(("+++", "---")))
        if changed > limit:
            return (f"the diff changes {changed} lines — past this project's limit of {limit}. "
                    f"That is more than one changeset a person can review; split it.")
    return ""
