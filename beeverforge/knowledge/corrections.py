"""What a person said is wrong in a concept, or confirmed of one (#214).

THE BUNDLE STAYS GENERATED. A correction is an input of the pipeline, never an edit of its output:
it is kept here, in the product's state beside the request inbox (`knowledge/requests.py`), and the
pipeline applies it on its next pass. The concept pass is told what was refuted, the concept says
it was corrected, and its `status` says a person stands behind it.

A RECORD is the repository, the concept (its file in the bundle, its title and the module it
describes), the statement, the corrected wording (empty: there is none), who, when, and the
fingerprints of the files the concept cited when the person read it. A record with no statement is a
confirmation: the concept as it was read is right.

IT HOLDS WHILE THE CITED CODE IS THE SAME. When a cited file changes or goes, the record is marked
to be looked at again and is no longer applied. It is never removed for that: the index and
`knowledge check-concepts` go on naming it until a person records the statement again or confirms
the concept.

WHAT A CONCEPT IS AFTER IT:

    corrected, with wording   the module is described again by a pass told what was refuted; the
                              new concept carries the wording and is `stable`. Until a pass writes
                              it, or where none can, the old one carries a note and is `draft`:
                              its text still says what was refuted
    a statement with none     `deprecated`, with the refuted statement said under it
    confirmed                 `stable`

A concept that no longer matches the code goes back to `draft`, and is renewed like any other.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import NamedTuple

from beeverforge.knowledge import identity
from beeverforge.knowledge.contracts import Concept, Gap

log = logging.getLogger("beeverforge.knowledge.corrections")

CORRECTIONS_FILE = "knowledge-corrections.json"
WAIT_SECONDS = 10.0
#: The gap a record becomes when the code it was about has changed.
LOOK_AGAIN = "correction-to-look-at"


class CorrectionsUnreadable(ValueError):
    """The file of records is there and cannot be read. Its text names the file."""


def inbox_for(project) -> Path:
    """The corrections of `project`'s PRODUCT — beside its request inbox."""
    from beeverforge.knowledge import requests

    return requests.inbox_for(project).with_name(CORRECTIONS_FILE)


def _read(store: Path) -> list[dict]:
    """Every record. A file that is there and cannot be read RAISES: it holds what people said,
    and a write over it would lose that."""
    if not store.is_file():
        return []
    try:
        raw = json.loads(store.read_text(encoding="utf-8"))
        return [r for r in raw.get("corrections", []) if isinstance(r, dict)]
    except (OSError, ValueError, AttributeError, TypeError) as exc:
        raise CorrectionsUnreadable(f"the corrections people recorded, at {store}, cannot be read "
                                    f"({str(exc)[:160]}). Mend or restore that file; until then "
                                    f"no concept is refreshed, so none loses what a person "
                                    f"corrected") from exc


def _write(store: Path, rows: list[dict]) -> None:
    from beeverforge.product import stop
    from beeverforge.util.filelock import replace_atomically

    replace_atomically(store, json.dumps({"corrections": rows}, sort_keys=True, indent=1))
    stop.wrote()


def _held(store: Path):
    from beeverforge.util.filelock import lock_beside

    store.parent.mkdir(parents=True, exist_ok=True)
    return lock_beside(store).held(timeout=WAIT_SECONDS)


def records(store: Path, repo: str) -> list[dict]:
    """The records about `repo`, oldest first."""
    from beeverforge.product.config import repo_match

    return [r for r in _read(Path(store)) if repo_match(str(r.get("repo") or ""), repo)]


def record(store: Path, *, repo: str, concept: Concept, statement: str, corrected: str,
           who: str, at: str) -> dict:
    """Keep what `who` said of `concept`, as read from the published bundle. The same statement of
    the same concept said again replaces the record; a confirmation replaces the concept's records
    that were waiting to be looked at again."""
    statement, corrected = statement.strip(), corrected.strip() if statement.strip() else ""
    row = {
        "id": hashlib.sha256("\n".join((repo, concept._file, statement, corrected, at))
                             .encode("utf-8")).hexdigest()[:12],
        "repo": repo, "concept": concept._file, "title": concept.title,
        "module": concept.module, "generated_at": concept.generated_at,
        "statement": statement, "corrected": corrected, "who": who, "at": at,
        "sources": [{"path": s.path, "fingerprint": s.fingerprint} for s in concept.sources],
        "changed": "",
    }

    def replaced(old: dict) -> bool:
        if old.get("repo") != repo or old.get("concept") != concept._file:
            return False
        return old.get("statement") == statement or (not statement and bool(old.get("changed")))

    with _held(Path(store)):
        _write(Path(store), [r for r in _read(Path(store)) if not replaced(r)] + [row])
    return row


def _docs_of(project) -> str:
    """The context repository of `project`, or ""."""
    return (getattr(getattr(project, "product", None), "docs_repo", "") or "").strip()


def say(project, concept: str, *, statement: str, corrected: str, who: str, at: str,
        repo: str = "") -> tuple[dict | None, str]:
    """Keep what `who` said of `concept` (its file in the bundle, or its title) of the published
    bundle of `repo`, the project's own repository when none is named. `(the record, "")`, or
    `(None, why)` when there is no such concept: a record about nothing would never be applied.
    A context repository that cannot be read RAISES `OSError`: that is not "no such concept"."""
    from beeverforge.adapters.forge.registry import clone_url_for, repo_of
    from beeverforge.credentials import deployment_forge_token, forge_token_for
    from beeverforge.knowledge.okf import read_concepts
    from beeverforge.knowledge.pipeline import discard_fetched_bundle, fetch_bundle, okf_subpath

    repo = repo.strip() or repo_of(project)
    docs = _docs_of(project)
    if not docs:
        return None, "this project has no context repository, so it has no concepts."
    token = forge_token_for(project) or deployment_forge_token(project) or ""
    fetched = fetch_bundle(clone_url_for(project, docs, token=token), subpath=okf_subpath(repo))
    if fetched.unreadable:
        raise OSError(f"the context repository could not be read ({fetched.unreadable[:160]})")
    if fetched.path is None:
        return None, f"{repo} has no published knowledge bundle."
    try:
        concepts = read_concepts(fetched.path)
    finally:
        discard_fetched_bundle(fetched.path)
    ref = concept.strip()
    found = [c for c in concepts if ref and c._file in (ref, f"concepts/{ref}")]
    found = found or [c for c in concepts if c.title.casefold() == ref.casefold()]
    if len(found) != 1:
        listed = ", ".join(c._file for c in (found or concepts)[:30]) or "none"
        return None, (f"{'several concepts are' if found else 'no concept is'} called {ref!r} "
                      f"in {repo}: name one by its file — {listed}.")
    return record(inbox_for(project), repo=repo, concept=found[0], statement=statement,
                  corrected=corrected, who=who, at=at), ""


def _update(store: Path, changes: dict[str, dict]) -> None:
    if not changes:
        return
    with _held(Path(store)):
        rows = _read(Path(store))
        for row in rows:
            row.update(changes.get(str(row.get("id")), {}))
        _write(Path(store), rows)


def code_changed(row: dict, source: Path) -> bool:
    """Whether a file the record was about is different, or gone, in the checkout at `source`."""
    from beeverforge.knowledge.check import MISSING, STALE, _check_source

    root = Path(source).resolve()
    return any(_check_source(root, s["path"], s.get("fingerprint", "")).verdict in (STALE, MISSING)
               for s in row.get("sources") or [])


def standing(project, source: Path, *, at: str,
             repo: str = "") -> tuple[list[dict], list[dict]]:
    """`(holding, to look at again)` for `repo` (the project's own when none is named) against the
    checkout at `source`. A record whose code changed is marked so in the store, once, and stays
    marked. A caller with no registry project has no records."""
    if not hasattr(project, "product"):
        return [], []
    from beeverforge.adapters.forge.registry import repo_of

    store = inbox_for(project)
    rows = records(store, repo or repo_of(project))
    marks: dict[str, dict] = {}
    for row in rows:
        if not row.get("changed") and code_changed(row, source):
            row["changed"] = at
            marks[row["id"]] = {"changed": at}
    _update(store, marks)
    return ([r for r in rows if not r.get("changed")], [r for r in rows if r.get("changed")])


def targets(row: dict, concept: Concept) -> bool:
    """Whether `concept` is what `row` is about: the concept it names, and no other text of the same
    module. A file is used again (`okf.write_okf`): a concept of another module in it is another
    text. When a pass gives that one a new title, the new text needs no search: it is written told
    of the record and carries its id (`stamp`). A confirmation is of one text, as it was written."""
    ours, theirs = row.get("module"), concept.module
    if ours and theirs and ours != theirs:
        return False
    return concept._file == row.get("concept") and (
        bool(row.get("statement")) or concept.generated_at == row.get("generated_at", ""))


def of_module(rows: Iterable[dict], module: str, modules: Sequence[str]) -> list[dict]:
    """The holding corrections a pass describing `module` is told."""
    out = []
    for row in rows:
        if not row.get("statement"):
            continue
        where = row.get("module") or ""
        if not where:
            found = identity.owners(modules, [s["path"] for s in row.get("sources") or []])
            where = found[0] if len(found) == 1 else ""
        if where == module:
            out.append(row)
    return out


def refuted_lines(rows: Sequence[dict]) -> list[str]:
    """The prompt's account of what a person said is wrong."""
    if not rows:
        return []
    lines = ["## What a person said is WRONG about this area", "",
             "Each statement below is false. Do not state it again, in these words or others.",
             "Where the right wording is given, that is what is true: say it so.", ""]
    for row in rows:
        right = (f" → the right wording: {row['corrected']}" if row.get("corrected")
                 else " → there is no replacement; leave it out")
        lines.append(f"- ALREADY REFUTED ({row.get('who') or 'a person'}): "
                     f"{row['statement']}{right}")
    return [*lines, ""]


def note_of(row: dict) -> str:
    """The line a concept carries for one correction; "" for a confirmation."""
    if not row.get("statement"):
        return ""
    signed = f"({row.get('who') or 'a person'}, {str(row.get('at') or '')[:10]})"
    if row.get("corrected"):
        return f"{row['corrected']} {signed}"
    return f"Not true: «{row['statement']}» {signed}"


def stamp(concept: Concept, rows: Sequence[dict]) -> Concept:
    """A concept a pass just wrote, told of `rows`: it carries them, and a corrected wording makes
    it `stable`."""
    if not rows:
        return concept
    worded = [r for r in rows if r.get("corrected")]
    return concept.model_copy(update={
        "corrections": [r["id"] for r in rows],
        "corrected": [note_of(r) for r in worded],
        "status": "stable" if worded else concept.status,
    })


class Applied(NamedTuple):
    """What one pass did with the records, to the bundle already there."""

    changed: int = 0              # concept files rewritten in place
    owed: tuple[str, ...] = ()    # modules to describe again, for a corrected wording
    gaps: tuple[Gap, ...] = ()    # the records to look at again


def apply(project, bundle_dir: Path, source: Path, concepts: Sequence[Concept],
          verdicts: dict[str, str], modules: Sequence[str], *, at: str) -> Applied:
    """Apply the project's records to the concepts of the bundle at `bundle_dir` — front matter
    and the note under it, never the words a pass or a person wrote."""
    from beeverforge.knowledge.okf import amended

    holding, again = standing(project, source, at=at)
    by_id = {r["id"]: r for r in holding}
    bound: dict[str, dict] = {}
    for row in holding:
        if not row.get("module"):
            for c in concepts:
                found = identity.placed(c, modules)[0] if c._file == row.get("concept") else None
                if found:
                    row["module"] = found
                    bound[row["id"]] = {"module": found}
    gone = [r for r in holding if not r.get("statement")
            and not any(targets(r, c) for c in concepts)]
    for row in gone:                                  # the text confirmed was rewritten
        bound[row["id"]] = {"changed": at}
        again.append({**row, "changed": at})
        del by_id[row["id"]]
    if bound:
        _update(inbox_for(project), bound)

    changed = 0
    owed: list[str] = []
    for concept in concepts:
        path = Path(bundle_dir) / concept._file
        mine = [r for r in by_id.values() if targets(r, concept)]
        status, ids, notes = concept.status, list(concept.corrections), []
        lost = any(i not in by_id for i in ids)
        if status != "draft" and ids and (lost or verdicts.get(concept._file)
                                          in ("stale", "missing")):
            status = "draft"                          # no person stands behind it any more
        ids = [i for i in ids if i in by_id]          # nor does it claim a record that is not held
        confirmed = max((str(r.get("at")) for r in mine if not r.get("statement")), default="")
        for row in mine:
            if row["id"] in concept.corrections:
                continue
            if not row.get("statement"):
                status, ids = "stable", [*ids, row["id"]]
                continue
            notes.append(note_of(row))
            rewritable = (concept.generated_by or "").startswith(identity.MACHINE)
            if not row.get("corrected"):
                status, ids = "deprecated", [*ids, row["id"]]
                continue
            if rewritable and (module := identity.placed(concept, modules)[0]):
                owed.append(module)                   # a pass writes it, and the new one carries it
            if str(row.get("at")) > confirmed:
                status = "draft"                      # its text still says what was refuted
        text = path.read_text(encoding="utf-8-sig")
        new = amended(text, status=status, corrections=ids, notes=notes)
        if new is not None and (status != concept.status or ids != concept.corrections
                                or any(n not in text for n in notes)):
            path.write_text(new, encoding="utf-8")
            changed += 1
    # A TEXT CORRECTED AND GONE, with no other that carries the record (a newer one of the module
    # took its place, written by a pass that was not told): the module is described again, told
    carried = {i for c in concepts for i in c.corrections}
    owed += [r["module"] for r in by_id.values() if r.get("corrected")
             and r["id"] not in carried and not any(targets(r, c) for c in concepts)
             and r.get("module") in modules]
    gaps = tuple(
        Gap(kind=LOOK_AGAIN, path=r.get("concept", ""),
            detail=(f"'{r.get('title')}': " + (f"«{r['statement']}» was recorded as wrong"
                    if r.get("statement") else "it was confirmed")
                    + f" by {r.get('who') or 'a person'} and the code it was about has changed: "
                      f"look at it again"))
        for r in again)
    return Applied(changed, tuple(dict.fromkeys(owed)), gaps)


def report(rows: Sequence[dict], concepts: Sequence[Concept], source: Path) -> list[str]:
    """For `knowledge check-concepts`: the records no concept carries yet, and those whose code
    changed. It writes nothing."""
    carried = {i for c in concepts for i in c.corrections}
    out = []
    for row in rows:
        again = bool(row.get("changed")) or code_changed(row, source)
        if not again and row["id"] in carried:
            continue
        what = f"«{row['statement']}»" if row.get("statement") else "confirmed"
        word = "look again" if again else "open"
        out.append(f"  correction   {word:<10} {row.get('title')}  {what}  "
                   f"({row.get('who')}, {str(row.get('at'))[:10]})")
    return out


__all__ = ["CORRECTIONS_FILE", "LOOK_AGAIN", "Applied", "apply", "code_changed", "inbox_for",
           "note_of", "of_module", "record", "records", "refuted_lines", "report", "say", "stamp",
           "standing", "targets"]
