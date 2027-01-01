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
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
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
    #: The variables it was given by the file that names it.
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


#: In the place of a name: any variable may be set here, and the file does not say which.
_ANY = None


def _named(name: Any) -> str | None:
    return _ANY if "${{" in str(name) else str(name).lower()


def _unsaid(block: Any) -> Iterator[tuple[str | None, Any]]:
    return ((name, _UNKNOWN) for name, _ in _block(block))


def _block(block: Any) -> Iterator[tuple[str | None, Any]]:
    """`(name, value)` for every variable a `variables:` block may set, in order: `_UNKNOWN` for one
    that a condition sets, and `_ANY` for what a group, a template or an expression brings."""
    if isinstance(block, str):
        yield _ANY, _UNKNOWN
    elif isinstance(block, dict):
        for name, value in block.items():
            if str(name).startswith("${{"):
                yield from _unsaid(value)
            else:
                yield _named(name), value
    for item in block if isinstance(block, list) else ():
        if isinstance(item, dict) and "name" in item:
            yield _named(item["name"]), item.get("value", _UNKNOWN)
        elif isinstance(item, dict) and any(_CONDITION.match(str(key)) for key in item):
            for held in item.values():
                yield from _unsaid(held)
        elif isinstance(item, list):        # what a condition held, in a document filled in
            yield from _unsaid(item)
        else:
            yield _ANY, _UNKNOWN


def _under(node: Any, key: str) -> Iterator[tuple[Any, bool]]:
    """What a mapping may hold under `key`, each with whether the file says so: a key that is an
    expression writes what it holds into the mapping only when it applies, and a text in the place
    of a mapping is an expression that may hold anything."""
    if isinstance(node, str):
        yield node, False
    elif isinstance(node, dict):
        if key in node:
            yield node[key], True
        for name, held in node.items():
            if str(name).startswith("${{"):
                yield from ((found, False) for found, _ in _under(held, key))


def _legs(matrix: Any) -> Iterator[Any]:
    """The variables of every leg of a matrix, those an expression writes into it included."""
    if isinstance(matrix, str):
        yield matrix
    for name, held in matrix.items() if isinstance(matrix, dict) else ():
        if str(name).startswith("${{"):
            yield from _legs(held)
        else:
            yield held


def _sets(node: Any) -> Iterator[tuple[str | None, Any]]:
    """`_block` of a pipeline's, a stage's or a job's own variables, and `_UNKNOWN` for each one
    the legs of a job's matrix give a value: the job runs once with every one of them."""
    if not isinstance(node, dict):
        return
    for block, said in _under(node, "variables"):
        yield from _block(block) if said else _unsaid(block)
    for strategy, _ in _under(node, "strategy"):
        for matrix, _ in _under(strategy, "matrix"):
            for leg in _legs(matrix):
                yield from _unsaid(leg)


def _as_written(value: Any, held: dict[str, Any]) -> Any:
    return value


def _scoped(held: dict[str, Any], node: Any,
            said: Callable[[Any, dict[str, Any]], Any] = _as_written) -> dict[str, Any]:
    """The variables that hold inside `node`: those of `held`, and its own in their place, each as
    `said(its text, those set before it)`. One it sets without a value of its own text is not given
    there, and nor is one whose name says it is a secret: its value is copied into no proposal."""
    out = dict(held)
    for name, value in _sets(node):
        if name is _ANY:
            out.clear()
            continue
        value = said(value, out)
        out.pop(name, None)
        if (isinstance(value, str | int | float) and not str(value).startswith("$[")
                and not script_lines.SECRET_NAME.search(name)):
            out[name] = value
    return out


def given_to(ref: str, inside: Opened) -> dict[str, Any]:
    """The variables the file `inside` gives the template it names `ref`: those that hold, with one
    value, at every place that names it, for a template is read once."""
    def places(node: Any, held: dict[str, Any]) -> Iterator[dict[str, Any]]:
        if isinstance(node, dict):
            held = _scoped(held, node)
            if node.get("template") == ref:
                yield held
        for inner in (node.values() if isinstance(node, dict) else
                      node if isinstance(node, list) else ()):
            yield from places(inner, held)

    first, *others = [*places(inside.doc, inside.variables)] or [{}]
    return {name: value for name, value in first.items()
            if all(name in held and held[name] == value for held in others)}


#: How far one variable is followed into another, and how many values are written into one text:
#: variables may name each other in a circle, or many times over.
_DEEPEST, _MOST = 50, 1000


def _written_out(raw: str, held: dict[str, Any]) -> str:
    """`raw` with every `$(variable)` the files give written in, and those its value names in turn.
    One that leads back to itself is left as it is written."""
    left = _MOST

    def put(found: re.Match, inside: frozenset[str]) -> str:
        nonlocal left
        name = found[1].lower()
        got = _PLACES.get(name, held.get(name, _UNKNOWN))
        if (not isinstance(got, str | int | float) or name in inside or not left
                or len(inside) == _DEEPEST):
            return found[0]
        left -= 1
        return _MACRO.sub(lambda inner: put(inner, inside | {name}), str(got))

    return _MACRO.sub(lambda found: put(found, frozenset()), raw)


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

    def text(raw: Any, held: dict[str, Any], *, macros: bool = True) -> Any:
        """Its expressions first, which are written in before anything runs, and then `$(…)`."""
        if not isinstance(raw, str):
            return raw
        whole = _EXPRESSION.fullmatch(raw.strip())
        got = value(whole[1], held) if whole is not None else _UNKNOWN
        if got is _UNKNOWN:
            got = _EXPRESSION.sub(lambda found: put(found, held), raw)
        if not isinstance(got, str | int | float):
            return got
        new = _written_out(str(got), held) if macros else str(got)
        return raw if new == raw else like(new, raw)

    def put(found: re.Match, held: dict[str, Any]) -> str:
        got = value(found[1], held)
        return str(got) if isinstance(got, str | int | float) else found[0]

    def set_to(raw: Any, held: dict[str, Any]) -> Any:
        """A variable's own text. A `$(…)` in it stays: the place that uses the variable says what
        it is worth there."""
        return text(raw, held, macros=False)

    def own(block: Any, held: dict[str, Any]) -> Any:
        """A `variables:` block, each value from the variables set before it."""
        if isinstance(block, dict):
            out = {}
            for name, raw in block.items():
                out[name] = raw if str(name).startswith("${{") else set_to(raw, held)
                held = _scoped(held, {"variables": {name: raw}}, set_to)
            return out
        if isinstance(block, list):
            entries = []
            for entry in block:
                entries.append({**entry, "value": set_to(entry["value"], held)}
                               if isinstance(entry, dict) and "name" in entry and "value" in entry
                               else walk(entry, held))
                held = _scoped(held, {"variables": [entry]}, set_to)
            return entries
        return set_to(block, held)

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
            inside = _scoped(held, node, set_to)
            return {k: (v if k == "parameters" and node is doc else
                        own(v, held) if k == "variables" else walk(v, inside))
                    for k, v in node.items()}
        return node

    return walk(doc, variables)


#: `$(…)` of a program every shell has is the shell's own, not a variable nobody gave a value.
_PROGRAMS = frozenset({"pwd", "date", "nproc", "hostname", "whoami"})


def is_filled(command: str) -> bool:
    """Whether no expression of the pipeline's is left in `command`."""
    return not _EXPRESSION.search(command) and not (
        {m.lower() for m in _MACRO.findall(command)} - _PROGRAMS)


def apart(one: dict[str, Any], other: dict[str, Any]) -> set[str]:
    """The variables that two places do not give one value."""
    return {name for name in {*one, *other}
            if one.get(name, _UNKNOWN) != other.get(name, _UNKNOWN)}


def open_template(ref: str, passed: dict[str, Any], *, inside: Opened, entry: Opened,
                  elsewhere: Elsewhere | None, load: Callable[[Path], Any], like: Callable,
                  without: Mapping[tuple[str, str], set[str]] = MappingProxyType({}),
                  ) -> tuple[Opened | None, str]:
    """The file `ref` names from `inside`, filled in, or `(None, why it could not be read)`. `entry`
    is the pipeline itself: its aliases hold in every file it reaches. `without` names, for a file
    by its repository and path, the variables it is not given."""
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
    for target in dict.fromkeys((root / one).resolve() for one in tried):
        if not target.is_relative_to(root.resolve()) or not target.is_file():
            continue
        doc = load(target)
        if not isinstance(doc, dict):
            return None, "it is there, and is not a file this pass can parse"
        rel = target.relative_to(root.resolve()).as_posix()
        kept_out = without.get((repository, rel), ())
        given = {name: value for name, value in given_to(ref, inside).items()
                 if name not in kept_out}
        return Opened(filled(doc, passed, given, like), rel, root, repository,
                      aliases_of(doc), given), ""
    return None, (f"the repository `{repository}` holds no such file" if repository else
                  "it is not a readable file in this repository")
