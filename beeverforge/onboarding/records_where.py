"""Where each project's design records live — `beeverforge records where` (read only).

DECIDED BY THE PRODUCT'S ARCHITECT AND THE OPERATOR: design records are product documents and live
in the product's context repository (`onboarding/move_records.py`). New projects are onboarded that
way; an existing project keeps its records where its manifest declares them until `records move`
takes them. This is how an operator finds the projects that have not been moved: it reads every
registered project's manifest, and says, in one of five words:

    CONTEXT   `docs.records: context` — in the context repository, with how many there;
    CODE      the manifest's `docs.constraints` names records in the code repository, with how
              many — and the dry run to read, `beeverforge records move <project>`;
    HALF      in BOTH: the move wrote every one of them into the context repository, and the card
              that takes them out of the code repository is not delivered — with that card, and NO
              move command: the move was made (2026-12-13). The dry run's own reading of it
              (`move_records.plan`, `Plan.half_done`), never a second one;
    NONE      the manifest declares none, or its folder holds no numbered record;
    UNREAD    could not be read, with why: a repository that does not clone, a manifest that does
              not load or is not there, a context repository nobody could count in. NEVER NONE:
              a project nobody could read is not a project without records.

It writes nothing: two shallow clones per project, removed before it returns, no card, no commit,
and no `--apply` printed. For a move half done, and only then, the project's tracker is asked which
card finishes it. A CODE project with no context repository has nothing to move, and says so
rather than printing a command that refuses.
"""

from __future__ import annotations

import logging
import shutil
from dataclasses import dataclass
from pathlib import Path

from beeverforge import namespace

log = logging.getLogger("beeverforge.onboarding.records_where")

CONTEXT, CODE, HALF, NONE, UNREAD = "context", "code", "half", "none", "unread"


@dataclass
class Where:
    """One project's answer. `count` is None when the state is known and the number is not (a
    context repository that could not be counted in); `why` says what could not be read."""

    project: str
    state: str
    count: int | None = None
    why: str = ""
    code_repo: str = ""
    context_repo: str = ""
    #: THE CARD THAT FINISHES A MOVE HALF DONE: its ref and address, "" when none is filed, None
    #: when the tracker could not say
    card: str | None = ""
    card_url: str = ""

    @property
    def move(self) -> str:
        """The dry run to read for a project that holds records in its code repository and has a
        context repository to take them to — never the one that writes."""
        return (f"beeverforge records move {self.project}"
                if self.state == CODE and self.context_repo else "")

    def line(self) -> str:
        said = {CONTEXT: self._context, CODE: self._code, HALF: self._half,
                NONE: lambda: "none declared",
                UNREAD: lambda: f"could not be read — {self.why}"}[self.state]()
        return f"  {self.project:<24} {said}"

    def _counted(self) -> str:
        return ("" if self.count is None
                else f" ({self.count} record{'' if self.count == 1 else 's'})")

    def _context(self) -> str:
        said = f"in the context repository{self._counted()}"
        return said + (f" — the count could not be read: {self.why}" if self.why else "")

    def _code(self) -> str:
        said = f"in the code repository{self._counted()}"
        if not self.context_repo:
            return said + " — no context repository is registered, so there is nothing to move"
        return said


    def _half(self) -> str:
        said = (f"move half done{self._counted()}: in both its context repository and its code "
                f"repository")
        if self.card is None:
            return said + (" — the tracker could not say which card takes them out of the code "
                           "repository")
        if not self.card:
            return said + " — and no card is filed to take them out of the code repository"
        ref = self.card if self.card.startswith("#") or not self.card.isdigit() else f"#{self.card}"
        return (said + f" — card {ref} takes them out of the code repository"
                + (f" ({self.card_url})" if self.card_url else "")
                + "; the move is finished when it is delivered")


def _first_line(exc: BaseException) -> str:
    return " ".join(str(exc).split())[:200] or type(exc).__name__


def read(project, *, code: Path, context: Path | None, why_no_context: str = "") -> Where:
    """The answer for `project`, read from a checkout of its code repository (`code`) and, when it
    has one, of its context repository (`context`). Writes nothing."""
    from beeverforge.contracts.manifest import Manifest
    from beeverforge.contracts.product import records_folder
    from beeverforge.onboarding.move_records import _not_a_record
    from beeverforge.orchestrator.context import _md_files
    from beeverforge.product import records as rec
    from beeverforge.product.loader import _read_docs_manifest
    from beeverforge.util import yaml_io

    name = getattr(project, "name", "?")
    docs = (getattr(getattr(project, "product", None), "docs_repo", "") or "").strip()
    found = Where(project=name, state=UNREAD, context_repo=docs)
    try:
        manifest_file = namespace.resolve(code, getattr(project, "manifest_path", None)
                                          or f"{namespace.DIR}/project.yaml", project=name)
        if not Path(manifest_file).is_file():
            found.why = f"its code repository has no manifest at {Path(manifest_file).name}"
            return found
        manifest = Manifest.model_validate(
            yaml_io.load(Path(manifest_file).read_text(encoding="utf-8")) or {})
    except Exception as exc:  # noqa: BLE001 — the sentence is the finding
        found.why = f"its manifest could not be read ({_first_line(exc)})"
        return found

    if manifest.docs.records == "context":
        if not docs:
            found.why = ("its manifest says `docs.records: context` but the registry names no "
                         "context repository")
            return found
        found.state = CONTEXT
        if context is None:
            found.why = why_no_context or "the context repository could not be cloned"
            return found
        declared, _unread = _read_docs_manifest(context)
        folder, unusable = records_folder(declared)
        if unusable:
            found.why = f"its context repository's records folder cannot be used ({unusable})"
            return found
        listed, past = rec.listing(context, folder)
        found.count = len(listed) + past
        return found

    glob = manifest.docs.constraints or ""
    files = _md_files(code, glob) if glob else []
    records = [p for p in files
               if not _not_a_record(p.name, rec.number_of(p.name))]
    found.count = len(records)
    found.state = CODE if records else NONE
    if records and context is not None:
        _half_done(project, found, code=code, context=context)
    return found


def _half_done(project, found: Where, *, code: Path, context: Path) -> None:
    """`found` said as a move HALF DONE, when that is what it is, with the card that finishes it —
    as the dry run of the move reads it, from the same two checkouts: nothing here decides it a
    second way. Asked only where the context repository holds a record at all. NEVER RAISES: what
    cannot be planned is listed as it was found, said in the log."""
    from beeverforge.contracts.product import records_folder
    from beeverforge.onboarding import move_records
    from beeverforge.product import records as rec
    from beeverforge.product.loader import _read_docs_manifest

    try:
        folder, _unusable = records_folder(_read_docs_manifest(context)[0])
        if not folder or not rec.listing(context, folder)[0]:
            return
        planned = move_records.plan(project, code=code, context=context,
                                    code_repo=found.code_repo or "its code repository",
                                    context_repo=found.context_repo)
        if planned.refused or not planned.half_done:
            return
        move_records.the_card_that_finishes(project, planned)
        found.state, found.card, found.card_url = HALF, planned.card, planned.card_url
    except Exception as exc:  # noqa: BLE001 — see the docstring
        log.warning("BEEVERFORGE_RECORDS_WHERE_UNPLANNED project=%s (%s) — whether its move is "
                    "half done could not be read; it is listed by where its manifest says",
                    found.project, _first_line(exc))


def where(project) -> Where:
    """`read`, from fresh clones of the project's repositories, removed before this returns. A
    repository that is a checkout on this machine is read where it is, never cloned."""
    from beeverforge.adapters.forge.registry import clone_url_for, repo_of
    from beeverforge.credentials import deployment_forge_token, forge_token_for
    from beeverforge.onboarding.move_records import is_this_machine
    from beeverforge.onboarding.propose_manifest import clone_for_proposal, scrub
    from beeverforge.product.onboard import context_clone_url

    name = getattr(project, "name", "?")
    docs = (getattr(getattr(project, "product", None), "docs_repo", "") or "").strip()
    clones: list[Path] = []
    try:
        code_repo = ""
        if is_this_machine(project):
            code = Path(str(getattr(project, "repo_path", "") or "")).expanduser()
            if not code.is_dir():
                return Where(project=name, state=UNREAD, context_repo=docs,
                             why=f"its repository {code} is not on this machine")
        else:
            code_repo = repo_of(project)
            token = forge_token_for(project) or deployment_forge_token(project) or ""
            try:
                cloned, why = clone_for_proposal(
                    clone_url=clone_url_for(project, code_repo, token=token))
            except Exception as exc:  # noqa: BLE001 — a clone that raised is a clone that failed
                cloned, why = None, scrub(_first_line(exc))
            if cloned is None:
                said = " ".join(scrub(why).split())[-160:]
                return Where(project=name, state=UNREAD, code_repo=code_repo, context_repo=docs,
                             why=f"could not clone {code_repo} ({said})")
            clones.append(cloned)
            code = cloned
        context, why = None, ""
        if docs:
            try:
                context, why = clone_for_proposal(
                    clone_url=context_clone_url(project, docs),
                    base=getattr(getattr(project, "product", None), "declared_docs_branch", ""))
            except Exception as exc:  # noqa: BLE001
                context, why = None, scrub(_first_line(exc))
            if context is not None:
                clones.append(context)
            else:
                why = f"could not clone {docs} ({' '.join(scrub(why).split())[-160:]})"
        found = read(project, code=code, context=context, why_no_context=why)
        found.code_repo = code_repo or found.code_repo
        return found
    finally:
        for path in clones:
            shutil.rmtree(path, ignore_errors=True)


def lines(found: list[Where]) -> list[str]:
    """What the command prints: one line per project, the dry runs to read, and the count."""
    out = ["Design records — where each project keeps them:", ""]
    out += [w.line() for w in found]
    held = [w for w in found if w.state in (CODE, HALF)]
    to_move = [w for w in held if w.move]
    unread = [w for w in found if w.state == UNREAD]
    if to_move:
        out += ["", "Still in their code repository — each command is a dry run that writes "
                    "nothing; read it before deciding:"]
        out += [f"  {w.move}" for w in to_move]
    out += ["", f"{len(held)} of {len(found)} project(s) hold design records in their code "
                f"repository."]
    if unread:
        out.append(f"{len(unread)} could not be read, and are not counted as having none: "
                   + ", ".join(w.project for w in unread) + ".")
    return out


__all__ = ["CODE", "CONTEXT", "HALF", "NONE", "UNREAD", "Where", "lines", "read", "where"]
