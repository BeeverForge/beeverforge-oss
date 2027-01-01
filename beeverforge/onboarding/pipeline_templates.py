"""The files an Azure pipeline takes its steps from, opened and filled in, and nothing run.

A PIPELINE THAT `extends` A TEMPLATE HOLDS NO COMMAND: they are in a file of another repository,
under an alias `resources.repositories` maps to it. That repository is opened only when the product
declares it (`Elsewhere`, given by whoever onboards), at the branch or tag the pipeline pins, and
what could not be opened is said with its reason.

WHAT IS FILLED IN is what the files themselves say: a template's parameters (what the caller
passes, else their defaults) and the variables written in the files. A command that still holds an
expression after that is not proposed: cut or guessed, it would be a command nobody wrote.

A STEP UNDER A CONDITION IS READ AS A STEP, as `forge_steps` reads it: which way a condition goes is
the forge's to say at run time.
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from beeverforge.onboarding import script_lines

#: Opens another repository of the product: `(name, branch or tag)` to `(its checkout, "")`, or
#: `(None, why not)`.
Elsewhere = Callable[[str, str], tuple["Path | None", str]]

SELF = "self"
_EXPRESSION = re.compile(r"\$\{\{\s*(.*?)\s*\}\}")
_NAMED = re.compile(r"(parameters|variables)(?:\.([A-Za-z_][\w.]*)|\[\s*'([^']+)'\s*\])")
_MACRO = re.compile(r"\$\(([A-Za-z_][\w.]*)\)")
_CONDITION = re.compile(r"^\$\{\{\s*(?:if|else|elseif)\b")
#: Variables the service fills in with a place: the checkout, or somewhere to write beside it.
_PLACES = {"build.sourcesdirectory": ".", "build.repository.localpath": ".",
           "system.defaultworkingdirectory": ".", "agent.tempdirectory": "/tmp",
           "build.artifactstagingdirectory": "/tmp", "common.testresultsdirectory": "/tmp"}
_UNKNOWN = object()


@dataclass
class Opened:
    """One file of a pipeline, filled in, and where it stands."""

    doc: Any
    #: The file, and the checkout it is in.
    rel: str
    root: Path
    #: The repository's name, or "" for the one being read.
    repository: str = ""
    aliases: dict[str, tuple[str, str]] = field(default_factory=dict)
    #: The variables that hold in all of it (`everywhere`), for the templates it names.
    variables: dict[str, Any] = field(default_factory=dict)

    @property
    def said(self) -> str:
        """How a citation names it: `ci/build.yml`, or `acme/ci: build.yml` in another one."""
        return f"{self.repository}: {self.rel}" if self.repository else self.rel


def _listed(node: Any, key: str) -> list[Any]:
    """The list under `key`, or [] for any other shape: a client's file may hold anything there."""
    held = node.get(key) if isinstance(node, dict) else None
    return held if isinstance(held, list) else []


def aliases_of(doc: Any) -> dict[str, tuple[str, str]]:
    """`{alias: (repository, branch or tag)}` for every Git repository `resources` names on the
    forge's own service; one on another service is mapped to ("", its kind)."""
    listed = doc.get("resources") if isinstance(doc, dict) else None
    found: dict[str, tuple[str, str]] = {}
    for entry in _listed(listed, "repositories"):
        if not isinstance(entry, dict) or not entry.get("repository"):
            continue
        kind = str(entry.get("type") or "git").strip().lower()
        ref = re.sub(r"^refs/(?:heads|tags)/", "", str(entry.get("ref") or "").strip())
        found[str(entry["repository"])] = ((str(entry.get("name") or "").strip(), ref)
                                           if kind == "git" else ("", kind))
    return found


def calls_in(node: Any) -> Iterator[tuple[str, dict[str, Any], str]]:
    """`(reference, the parameters passed, the job it is named in)` for every `template:` of a
    document, in order, each once."""
    seen: set[str] = set()

    def walk(obj: Any, job: str) -> Iterator[tuple[str, dict[str, Any], str]]:
        if isinstance(obj, list):
            for item in obj:
                yield from walk(item, job)
        elif isinstance(obj, dict):
            job = str(obj.get("job") or obj.get("deployment") or obj.get("stage") or job)
            ref = obj.get("template")
            if isinstance(ref, str) and ref not in seen:
                seen.add(ref)
                passed = obj.get("parameters")
                yield str(ref), passed if isinstance(passed, dict) else {}, job
            for value in obj.values():
                yield from walk(value, job)

    yield from walk(node, "")


def _block(block: Any) -> Iterator[tuple[str, Any]]:
    """`(name, value)` for every variable a `variables:` block may set, in order: `_UNKNOWN` for one
    that a condition sets, or whose value is not in the text."""
    if isinstance(block, dict):
        for name, value in block.items():
            if str(name).startswith("${{"):
                yield from ((inner, _UNKNOWN) for inner, _ in _block(value))
            else:
                yield str(name).lower(), value
    for item in block if isinstance(block, list) else ():
        if isinstance(item, dict) and "name" in item:
            yield str(item["name"]).lower(), item.get("value", _UNKNOWN)
        elif isinstance(item, dict):
            yield from ((inner, _UNKNOWN) for value in item.values() for inner, _ in _block(value))


def _sets(node: Any) -> Iterator[tuple[str, Any]]:
    """`_block` of a pipeline's, a stage's or a job's own variables, and `_UNKNOWN` for each one
    the legs of a job's matrix give a value: the job runs once with every one of them."""
    if not isinstance(node, dict):
        return
    yield from _block(node.get("variables"))
    strategy = node.get("strategy")
    matrix = strategy.get("matrix") if isinstance(strategy, dict) else None
    for leg in matrix.values() if isinstance(matrix, dict) else ():
        if isinstance(leg, dict):
            yield from ((str(name).lower(), _UNKNOWN) for name in leg)


def _scoped(held: dict[str, Any], node: Any) -> dict[str, Any]:
    """The variables that hold inside `node`: those of `held`, and its own in their place. One it
    sets without a value of its own text is not given there, and nor is one whose name says it is a
    secret: its value is copied into no proposal."""
    out = dict(held)
    for name, value in _sets(node):
        out.pop(name, None)
        if (isinstance(value, str | int | float) and not str(value).startswith("$[")
                and not script_lines.SECRET_NAME.search(name)):
            out[name] = value
    return out


def everywhere(doc: Any, held: dict[str, Any] | None = None) -> dict[str, Any]:
    """The variables that hold in all of the file `doc`, given `held`, for the templates it names:
    not one that a job or a stage of it sets again, for a template is not read once for each."""
    def again(node: Any) -> Iterator[str]:
        for inner in (node.values() if isinstance(node, dict) else
                      node if isinstance(node, list) else ()):
            yield from (name for name, _ in _sets(inner))
            yield from again(inner)

    theirs = set(again(doc))
    return {name: value for name, value in _scoped(held or {}, doc).items() if name not in theirs}


def _defaults(doc: Any) -> dict[str, Any]:
    named = doc.get("parameters") if isinstance(doc, dict) else None
    if isinstance(named, dict):
        return {str(k): v for k, v in named.items()}
    return {str(p["name"]): p["default"] for p in _listed(doc, "parameters")
            if isinstance(p, dict) and "name" in p and "default" in p}


def filled(doc: Any, passed: dict[str, Any], variables: dict[str, Any], like: Callable, *,
           conditions: bool = True) -> Any:
    """`doc` with every parameter and variable the files give a value written in, a job's or a
    stage's own variables inside it alone. `like(new, old)` makes a string that stands on the line
    `old` did. With `conditions`, what a condition holds stands in its list, where a reader of steps
    finds it."""
    parameters = {**_defaults(doc), **passed}

    def value(expression: str, held: dict[str, Any]) -> Any:
        named = _NAMED.fullmatch(expression)
        if named is None:
            return _UNKNOWN
        key = named[2] or named[3]
        return (parameters.get(key, _UNKNOWN) if named[1] == "parameters"
                else held.get(key.lower(), _UNKNOWN))

    def text(raw: str, held: dict[str, Any]) -> Any:
        whole = _EXPRESSION.fullmatch(raw.strip())
        if whole is not None and (got := value(whole[1], held)) is not _UNKNOWN:
            return like(str(got), raw) if isinstance(got, str | int | float) else got

        def put(found: re.Match) -> str:
            got = value(found[1], held)
            return str(got) if isinstance(got, str | int | float) else found[0]

        def macro(found: re.Match) -> str:
            name = found[1].lower()
            got = _PLACES.get(name, held.get(name, _UNKNOWN))
            return str(got) if isinstance(got, str | int | float) else found[0]

        new = _MACRO.sub(macro, _EXPRESSION.sub(put, raw))
        return raw if new == raw else like(new, raw)

    def walk(node: Any, held: dict[str, Any]) -> Any:
        if isinstance(node, str):
            return text(node, held)
        if isinstance(node, list):
            # what a condition holds, and a list of steps passed as a parameter, stand where they
            # are written: a list in the list, which every reader of steps walks into
            return [walk(next(iter(item.values()))
                         if conditions and isinstance(item, dict) and len(item) == 1
                         and _CONDITION.match(str(next(iter(item)))) else item, held)
                    for item in node]
        if isinstance(node, dict):
            held = _scoped(held, node)
            return {k: (v if k == "parameters" and node is doc else walk(v, held))
                    for k, v in node.items()}
        return node

    return walk(doc, variables)


#: `$(…)` of a program every shell has is the shell's own, not a variable nobody gave a value.
_PROGRAMS = frozenset({"pwd", "date", "nproc", "hostname", "whoami"})


def is_filled(command: str) -> bool:
    """Whether no expression of the pipeline's is left in `command`."""
    return not _EXPRESSION.search(command) and not (
        {m.lower() for m in _MACRO.findall(command)} - _PROGRAMS)


def open_template(ref: str, passed: dict[str, Any], *, inside: Opened, entry: Opened,
                  elsewhere: Elsewhere | None, load: Callable[[Path], Any],
                  like: Callable) -> tuple[Opened | None, str]:
    """The file `ref` names from `inside`, filled in, or `(None, why it could not be read)`. `entry`
    is the pipeline itself: its aliases hold in every file it reaches."""
    path, _, alias = ref.partition("@")
    root, repository, beside = inside.root, inside.repository, posixpath.dirname(inside.rel)
    if alias == SELF:
        root, repository, beside = entry.root, entry.repository, ""
    elif alias:
        name, pinned = {**inside.aliases, **entry.aliases}.get(alias, ("", ""))
        if not name:
            return None, (f"`{alias}` is a repository on {pinned}, and only the ones of the "
                          f"pipeline's own service are read" if pinned else
                          f"`resources.repositories` maps `{alias}` to no repository")
        if elsewhere is None:
            return None, (f"it lives in the repository `{name}`, and this read looks at one "
                          f"repository alone")
        opened, why = elsewhere(name, pinned)
        if opened is None:
            return None, why
        root, repository, beside = opened, name, ""
    # THE SERVICE READS A PATH FROM THE FILE THAT NAMES IT; people also write it from the root
    tried = [path.lstrip("/"), posixpath.join(beside, path.lstrip("/"))]
    for target in dict.fromkeys((root / rel).resolve() for rel in tried):
        if not target.is_relative_to(root.resolve()) or not target.is_file():
            continue
        doc = load(target)
        if not isinstance(doc, dict):
            return None, "it is there, and is not a file this pass can parse"
        return Opened(filled(doc, passed, inside.variables, like),
                      target.relative_to(root.resolve()).as_posix(), root, repository,
                      aliases_of(doc), everywhere(doc, inside.variables)), ""
    return None, (f"the repository `{repository}` holds no such file" if repository else
                  "it is not a readable file in this repository")
