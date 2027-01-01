"""What the forge runs on a pull request, held against what the box runs: three lists and no guess.

A CHECK ONLY THE FORGE RUNS IS MET AFTER THE WORK IS DONE. The box runs `validate:`, the change is
reviewed, the pull request opens, and the project's own required build then fails on a dependency
audit or a secret scan nobody ran before. So each step of the pipelines that gate a pull request is
read here and is one of:

    covered      the box runs the same check (`policy/scanners.same_as`), in `setup:` or a gate,
                 written out or behind a name (`read_through.py`: `make lint`, a package script)
    declared     `forge_only:` in the manifest names it, with a reason from a closed list
    undeclared   neither: `box prove` and the certificate say it by name
    maybe        a gate that could not be read through may run it: SAID, WITH THE GATE, and never
                 as run by nobody
    unread       this reader cannot say what it runs: a `task:`, an action, a template in a
                 repository the product does not declare. SAID AS UNREAD AND NEVER AS COVERED
                 (the templates of the repositories it declares are read: `pipeline_templates`)
    prepares     it installs or sets up and decides nothing (`setup:` is the box's own)

READ, NEVER RUN, AND NEVER A GATE. The files are read by the primitives of `onboarding/infer.py`,
the one reader of pipelines. What is found is told to a person: no card waits on it.

A STEP THAT DOES NOT RUN ON A PULL REQUEST, OR CANNOT FAIL ONE, IS NOT A STEP HERE: a stage whose
condition asks for the main branch, a job for pushes alone, `continueOnError`, a line that ends in
`|| true`.
"""

from __future__ import annotations

import logging
import posixpath
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from beeverforge.onboarding import pipeline_templates
from beeverforge.onboarding.infer import (
    _ADO_SCRIPT_KEYS,
    _ci_kind,
    _github_rank,
    _like,
    _line_of,
    _load_yaml,
    classify,
    infer,
    split_commands,
)
from beeverforge.onboarding.read_through import NOWHERE, stands_for, under
from beeverforge.policy.scanners import kind_of, kinds_in, same_as, words_of

log = logging.getLogger("beeverforge.onboarding.forge_steps")

COVERED, DECLARED, UNDECLARED, MAYBE, UNREAD, PREPARES = (
    "covered", "declared", "undeclared", "maybe", "unread", "prepares")

_DEEPEST = 4
#: Shell words that say nothing of which check a text holds: `grep` is in every second recipe.
_UTILITIES = frozenset({"grep", "test", "[", "[[", "find", "diff", "sed", "awk", "curl", "wc",
                        "cmp", "git", "bash", "sh", "head", "tail", "sort", "xargs"})
#: A shell handed its text on the command line: the text is what runs.
_INLINE = re.compile(r"^\s*(?:ba|z)?sh\s+-[a-z]*c\s+(['\"])(.*)\1\s*$")
_CD = re.compile(r"^cd\s+(.+)$")
#: Where a pipeline keeps values and not steps: a `script:` or a `template:` under one is data.
_NOT_STEPS = frozenset({"inputs", "env", "variables", "parameters", "resources", "trigger", "pr",
                        "pool", "with", "services", "on", "container"})
_MAIN_ONLY = re.compile(
    r"(?:eq\(|==)[^)&|]*refs/heads/|ne\([^)]*Build\.Reason[^)]*PullRequest"
    r"|eq\([^)]*Build\.SourceBranchName|github\.event_name\s*==\s*['\"](?!pull_request)",
    re.IGNORECASE)
#: What a shell line does besides running a check: words that decide nothing about the code.
_NOT_A_CHECK = re.compile(
    r"^(?:set|echo|printf|export|source|\.|cd|mkdir|rm|cp|mv|touch|chmod|chown|true|:|exit|sleep"
    r"|trap|unset|shopt|pwd|ls|cat|tee|for|while|case|esac|done|fi|else|then|do|\{|\}|\)"
    r"|docker\s+(?:network|rm|pull|logs|volume|login|stop|start)|docker\s+run\s+(?:\S+\s+)*?-d)"
    r"(?:\s|$)")
_KEYWORD = re.compile(r"^(?:if|elif|while|until|then|do|else|!)\s+")
_ASSIGNS = re.compile(r"^[A-Za-z_]\w*=[\"']?\$\(")
_A_TOOL = re.compile(r"[a-z][a-z0-9-]*(?: [a-z][a-z0-9:-]*)?")
_CANNOT_FAIL = re.compile(r"\|\|\s*(?:true|:)\s*$")


@dataclass(frozen=True)
class Step:
    """One step of a pipeline that gates a pull request, and how the box stands to it."""

    file: str
    line: int | None
    name: str
    state: str = ""
    #: The reason, for a declared or an unread one.
    said: str = ""
    #: `audit` or `secret-scan`, else "".
    kind: str = ""
    commands: tuple[str, ...] = ()
    #: The commands of it the box does not run.
    missing: tuple[str, ...] = ()
    where: str = ""

    @property
    def at(self) -> str:
        return f"{self.file}:{self.line}" if self.line else self.file

    def words(self) -> str:
        """The step as a person finds it. A long script is named and never quoted: the half of a
        shell block cut out of it tells nobody anything."""
        told = self.said or (f"`{' '.join(self.missing[0].split())[:90]}`"
                             if len(self.missing) == 1 else "")
        return f"{self.name} ({self.at})" + (f": {told}" if told else "")

    def tool(self) -> str:
        """What the box does not run, by its tool alone — no path and no name of the project's, so
        it may be said where the repository may not be quoted. A shell fragment is "a script"."""
        what = same_as(next((c for c in self.missing if kind_of(c)), self.missing[0]))[0]
        return what if _A_TOOL.fullmatch(what) else "a script"


@dataclass(frozen=True)
class Reading:
    """Every step read, and whether the forge itself said which pipelines it requires."""

    steps: tuple[Step, ...]
    files: tuple[str, ...]
    #: False: no forge could say, so the pipelines that run this project's checks were read.
    required_known: bool
    #: `forge_only:` entries that name no step any more.
    stale: tuple[str, ...] = ()

    def of(self, state: str) -> list[Step]:
        return [s for s in self.steps if s.state == state]


def _runs_on_a_pull_request(node: dict) -> bool:
    asked = node.get("condition", node.get("if"))
    soft = node.get("continueOnError", node.get("continue-on-error"))
    return soft is not True and not _MAIN_ONLY.search(str(asked or ""))


def _unread(value: Any, rel: str, name: str, why: str) -> Step:
    return Step(rel, _line_of(value), name or str(value), UNREAD, why)


def _checks_in(text: str, at: str = "", recipe: bool = False,
               whatever_it_ends: bool = False) -> Iterator[tuple[str, str]]:
    """`(command, the directory it runs from)` for each command of a shell text that could fail a
    build for what the code is: one for each target of a `make` that names several. A `cd` holds
    for the lines after it, except in a `recipe`, whose every line is a shell of its own.

    `whatever_it_ends` KEEPS A LINE THAT ENDS IN `|| true`: such a line of the forge's is no check,
    and one of the box's is run all the same, so nobody may call it run by no gate."""
    here = at
    for line in re.sub(r"\\\n\s*", " ", text).splitlines():
        here = at if recipe else here
        if (quoted := _INLINE.match(line)) is not None:
            yield from _checks_in(quoted[2], here, whatever_it_ends=whatever_it_ends)
            continue
        if (_CANNOT_FAIL.search(line) and not whatever_it_ends) or _ASSIGNS.match(line.strip()):
            continue
        for part in split_commands(line):
            while (cut := _KEYWORD.match(part)) is not None:
                part = part[cut.end():]
            if (into := _CD.match(part)) is not None:
                here = under(here, into[1].strip().strip("\"'"))
            if _NOT_A_CHECK.match(part):
                continue
            words, named = words_of(part)
            targets = [w for w in words[1:] if "=" not in w] if words[:1] == ["make"] else []
            if len(targets) > 1:
                inside = f" -C {named}" if named else ""
                yield from ((f"make{inside} {target}", here) for target in targets)
            else:
                yield part, here


def _script(value: Any, rel: str, name: str, where: Any) -> Step:
    """One script step, with the commands of it that could fail a build for what the code is."""
    commands = [command for command, _ in _checks_in(str(value))]
    first = next((ln.strip() for ln in str(value).splitlines() if ln.strip()), "a step")
    return Step(rel, _line_of(value), name or first[:80], commands=tuple(commands),
                where=str(where or ""))


def _steps_of(node: Any, rel: str, repo: Path, depth: int,
              reach: _Reach | None = None) -> Iterator[Step]:
    """Every step under `node` of either vendor's document. ANY KEY IS FOLLOWED except the ones
    that hold values: a step under `${{ if … }}:` is a step."""
    if isinstance(node, list):
        for item in node:
            yield from _steps_of(item, rel, repo, depth, reach)
        return
    if not isinstance(node, dict) or not _runs_on_a_pull_request(node):
        return
    name = str(node.get("displayName") or node.get("name") or "")
    for key in (*_ADO_SCRIPT_KEYS, "run"):
        if isinstance(node.get(key), str):
            yield _script(node[key], rel, name,
                          node.get("workingDirectory") or node.get("working-directory"))
            return
    if isinstance(node.get("task"), str):
        yield _unread(node["task"], rel, name, f"`{node['task']}` is a task")
        return
    for key in ("template", "uses"):
        if isinstance(ref := node.get(key), str):
            yield from _elsewhere(ref, rel, repo, depth, name, reach)
            return
    for key, value in node.items():
        if str(key) not in _NOT_STEPS and key is not True:
            yield from _steps_of(value, rel, repo, depth, reach)


def _elsewhere(ref: str, rel: str, repo: Path, depth: int, name: str,
               reach: _Reach | None = None) -> Iterator[Step]:
    """The steps of the file `ref` names, when it is one of this repository's, else one step said as
    unread. A template's path is relative to the file that names it, or to the root with a `/`; a
    reusable workflow's is written from the root."""
    if ref.startswith("actions/checkout"):
        return
    if "@" in ref and reach is not None and reach.elsewhere is not None and depth < _DEEPEST:
        yield from _another_repository(ref, rel, repo, depth, name, reach)
        return
    inside = (ref.removeprefix("./") if ref.startswith("./") else
              ref.lstrip("/") if ref.startswith("/")
              else posixpath.normpath(posixpath.join(posixpath.dirname(rel), ref)))
    here = "@" not in ref and not inside.startswith("..") and ref.endswith((".yml", ".yaml"))
    doc = _load_yaml(repo / inside) if here and depth < _DEEPEST else None
    if not isinstance(doc, (dict, list)):
        yield _unread(ref, rel, name, f"`{ref}` is not a file this repository can be read for")
        return
    if reach is not None:
        named_in = reach.inside or reach.entry
        reach = replace(reach, inside=replace(
            named_in, doc=doc, rel=inside, variables=pipeline_templates.given_to(ref, named_in)))
    yield from _steps_of(doc, inside, repo, depth + 1, reach)


def _another_repository(ref: str, rel: str, repo: Path, depth: int, name: str,
                        reach: _Reach) -> Iterator[Step]:
    """The steps of a template that lives in another repository of the product
    (`pipeline_templates.open_template`, the reader `infer` uses), or one step said as unread with
    the reason it could not be opened."""
    opened, why = pipeline_templates.open_template(
        ref, {}, inside=reach.inside or reach.entry, entry=reach.entry,
        elsewhere=reach.elsewhere, load=_load_yaml, like=_like)
    if opened is None:
        yield _unread(ref, rel, name, f"`{ref}` could not be read: {why}")
        return
    yield from _steps_of(opened.doc, opened.said, opened.root, depth + 1,
                         _Reach(reach.elsewhere, reach.entry, opened))


@dataclass(frozen=True)
class _Reach:
    """What a read needs to follow a template into another repository of the product."""

    elsewhere: pipeline_templates.Elsewhere | None
    #: The pipeline itself: its aliases hold in every file it reaches.
    entry: pipeline_templates.Opened
    #: The file being read, when it is not the pipeline itself.
    inside: pipeline_templates.Opened | None = None


#: The pipelines of other services, which `infer` finds and this reader does not walk.
_OTHER_PIPELINES = frozenset({"gitlab", "circleci", "travis", "buildspec", "jenkins", "seen-only"})


def _pipelines(repo: Path, required: Iterable[str] | None) -> list[str]:
    """The files to read: the ones the forge requires, or, when it could not say, the ones that run
    on a pull request — and, of the kind that does not say so in the file, those with checks. A
    pipeline of another service, or one that would not parse, is among them, so that it is said as
    not read: "no build runs here" is the one thing that may not be said of it."""
    if required is not None:
        return sorted({p.strip().lstrip("/") for p in required if p.strip()})
    proposal = infer(repo)
    found = []
    for rel in proposal.ci_files_read:
        kind, doc = _ci_kind(rel), _load_yaml(repo / rel)
        if kind in _OTHER_PIPELINES:
            found.append(rel)
        elif not isinstance(doc, dict):
            continue
        elif kind == "github" and _github_rank(doc) == 0:
            found.append(rel)
        elif kind == "azure" and (doc.get("pr") not in (None, "none", "None")
                                  or rel in proposal.ci_files_with_checks):
            found.append(rel)
    return [*found, *proposal.ci_files_seen]


class _Box:
    """What the box runs: each check, written out or read through its name, and the text behind each
    name, for the checks such a text holds in a way this does not follow."""

    def __init__(self, root: Path, gates: Iterable[str | tuple[str, str]]) -> None:
        self.root = root
        self.runs: list[tuple[str, str]] = []
        self.behind: list[tuple[str, str | None]] = []
        for gate in gates:
            name, command = (gate, gate) if isinstance(gate, str) else gate
            self._follow(name, _checks_in(command, whatever_it_ends=True), _DEEPEST)

    def _follow(self, gate: str, checks: Iterable[tuple[str, str]], deeper: int) -> None:
        for command, here in checks:
            what, named = same_as(command)
            self.runs.append((what, under(here, named)))
            stands = stands_for(command, self.root, here) if deeper else None
            if stands is None:
                continue
            self.behind.append((gate, stands.text))
            if stands.text and stands.shell:
                self._follow(gate, _checks_in(stands.text, stands.at, stands.recipe,
                                              whatever_it_ends=True), deeper - 1)

    def holds(self, command: str, where: str, deeper: int = _DEEPEST) -> bool:
        """Whether the box runs `command`, or everything the name it is stands for."""
        if _is_run(command, where, self.runs):
            return True
        stands = stands_for(command, self.root, where) if deeper else None
        if stands is None or not stands.text or not stands.shell:
            return False
        inner = [c for c in _checks_in(stands.text, stands.at, stands.recipe)
                 if not _installs(c[0])]
        return bool(inner) and all(self.holds(c, at, deeper - 1) for c, at in inner)

    def may_hold(self, commands: list[str]) -> str:
        """The gate that may run every one of `commands` and could not be read for it, or ""."""
        return next((gate for gate, text in self.behind
                     if text is None or all(_mentions(text, c) for c in commands)), "")


def _mentions(text: str, command: str) -> bool:
    """Whether `text` names what `command` runs: the kind, for an audit or a secret scan, since
    "npm" alone would hide the one that matters; every word of the tool for any other, and never
    for a shell utility."""
    if kind := kind_of(command):
        return kind in kinds_in(text)
    words = same_as(command)[0].split()
    return bool(words) and words[0] not in _UTILITIES and all(
        re.search(rf"(?<![\w-]){re.escape(w)}(?![\w-])", text) for w in words)


def _is_run(command: str, where: str, box: list[tuple[str, str]]) -> bool:
    what, named = same_as(command)
    place = _last_part(named or where)
    return any(what == theirs and (not place or not (there := _last_part(at)) or place == there)
               for theirs, at in box)


def _last_part(path: str) -> str:
    """A directory by its own name — "" for the repository, and for one nobody can tell."""
    name = posixpath.basename(posixpath.normpath(path)) if path else ""
    return "" if name in (".", NOWHERE) else name


def _installs(command: str) -> bool:
    """An install prepares a step and decides nothing — unless it audits what it installs. Asked of
    the tool as well as of the line, since a directory may stand between them (`npm --prefix web
    ci`)."""
    return not kind_of(command) and "setup" in (classify(command), classify(same_as(command)[0]))


def read(repo: Path | str, *, box: Iterable[str | tuple[str, str]], forge_only: Iterable[Any] = (),
         required: Iterable[str] | None = None,
         elsewhere: pipeline_templates.Elsewhere | None = None) -> Reading:
    """The steps of `repo`'s pull-request pipelines against `box`: every command the box runs, or
    `(the gate's name, its command)`.
    `required` is what the forge said it requires — `[]` is "nothing" — or None: it could not.
    `elsewhere` opens another repository the product declares, for a template that lives there."""
    root = Path(repo)
    runs = _Box(root, box)
    files = _pipelines(root, required)
    found: list[Step] = []
    for rel in files:
        doc = None if _ci_kind(rel) in _OTHER_PIPELINES else _load_yaml(root / rel)
        reach = _Reach(elsewhere, pipeline_templates.Opened(
            doc, rel, root, aliases=pipeline_templates.aliases_of(doc))) if elsewhere else None
        found += (_steps_of(doc, rel, root, 0, reach) if isinstance(doc, dict) else
                  [Step(rel, None, rel, UNREAD, "the file is not here, or is not one to read")])
    declared = [(" ".join(str(d.step).split()).lower(), str(d.reason)) for d in forge_only]
    used: set[str] = set()
    out: list[Step] = []
    # ONE STEP ONCE, however many pipelines share the template it is in, and once for each command
    # that the values of those who name it make of it
    for step in {(s.file, s.line, s.name, s.commands): s for s in found}.values():
        kind = next((k for c in step.commands if (k := kind_of(c))), "")
        missing = [c for c in step.commands
                   if not _installs(c) and not runs.holds(c, step.where)]
        named = {" ".join(step.name.split()).lower(),
                 *(" ".join(c.split()).lower() for c in step.commands)}
        reason = next((why for text, why in declared if text in named), "")
        if reason:
            used |= named
            step = replace(step, state=DECLARED, said=reason, kind=kind)
        elif step.state != UNREAD:
            checks = [c for c in step.commands if not _installs(c)]
            state = UNDECLARED if missing else COVERED if checks else PREPARES
            if missing and (gate := runs.may_hold(missing)):
                step = replace(step, said=f"may be run by `{gate}`, not read")
                state = MAYBE
            step = replace(step, state=state, kind=kind, missing=tuple(missing))
        out.append(step)
    return Reading(tuple(out), tuple(files), required is not None,
                   tuple(text for text, _ in declared if text not in used))


def of_project(project: Any, repo: Path | str, manifest: Any) -> Reading | None:
    """`project`'s steps against the box its `manifest` declares, or None when they could not be
    read — said in the log, and never read as "nothing is missing". One read of the forge, for the
    pipelines it requires on the base branch; a forge that cannot say leaves the files to say it."""
    from beeverforge.adapters.forge.base import required_pipelines_of
    from beeverforge.adapters.forge.registry import build_forge
    from beeverforge.box_prove import component_gates
    from beeverforge.credentials import forge_token_for
    from beeverforge.orchestrator.validation import gate_commands

    try:
        required = required_pipelines_of(build_forge(project, token=forge_token_for(project)),
                                         manifest.base_branch)
    except Exception as exc:  # no forge to ask is "it could not say", and the files are read
        log.info("could not ask the forge which pipelines it requires (%s)", str(exc)[:160])
        required = None
    others = _the_products_repositories(project)
    try:
        return read(repo, required=required, forge_only=manifest.forge_only, elsewhere=others,
                    box=[*manifest.setup, *gate_commands(manifest.validation).items(),
                         *gate_commands(component_gates(manifest)).items()])
    except Exception as exc:  # a pipeline this cannot walk is said as unread, never as covered
        log.warning("could not read the steps the forge runs (%s)", str(exc)[:160])
        return None
    finally:
        if others is not None:
            others.close()


def _the_products_repositories(project: Any):
    """What opens, read only, the other repositories the product declares, for a template that
    lives there (the opener onboarding gives `infer`); None when it cannot be built, and the
    templates are then said as unread."""
    from beeverforge.adapters.forge.registry import repo_of
    from beeverforge.credentials import deployment_forge_token, forge_token_for
    from beeverforge.onboarding.onboard import _TheProductsRepositories

    try:
        return _TheProductsRepositories(
            project, [repo_of(project)],
            token=forge_token_for(project) or deployment_forge_token(project))
    except Exception as exc:  # noqa: BLE001 — said, and the templates stay unread
        log.info("could not prepare to read the product's other repositories (%s)", str(exc)[:160])
        return None
