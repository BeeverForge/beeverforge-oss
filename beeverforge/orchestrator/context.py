"""Assemble the AgentContext — the "manual" the worker wears (ADR-0001 D-2/D-9/D-10).

- constraints (ADRs): every record read, each cut at `_MAX_DOC_CHARS` characters (the
  constitution).
- guidelines: the small house rules the agent can't guess (e.g. "100% coverage is
  enforced" — the thing that makes the difference between a passing and a failing run).
- both reach the prompt under ONE budget, `BEEVERFORGE_PROMPT_BUDGET` (ADR-0056): the brief fills
  it project-first and newest-record-first, and names by path every document it leaves out or
  cuts (`adapters.agent.base.fit_documents`).
- doc_index: a *derived* table-of-contents of the large architecture docs (glob +
  each doc's front-matter summary / first heading), which the agent pulls from on
  demand — never a hand-maintained index (D-10).
"""

from __future__ import annotations

import errno
import logging
import os
import stat
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

import yaml

from beeverforge.adapters.agent.base import (
    CONTEXT_RECORDS,
    PROMPT_BUDGET_VARIABLE,
    AgentContext,
    DocumentFit,
    DocumentsDelivery,
    InlinedDocument,
    ProductInReach,
    _fill_order,
    _size,
    with_the_requirement_that_fits,
)
from beeverforge.contracts import Manifest, Ticket
from beeverforge.knowledge import load_agent_knowledge
from beeverforge.observability import limits
from beeverforge.orchestrator import operator_guidelines
from beeverforge.orchestrator.session_tests import how_to_test
from beeverforge.orchestrator.size_rule import read_size_rule, rule_block
from beeverforge.policy.profiles import ResolvedProfile
from beeverforge.product.readiness import docs_folders, document_in_the_repository
from beeverforge.util import yaml_io

_log = logging.getLogger("beeverforge.orchestrator.context")
_DEFAULT_TOOLS = ["Read", "Edit", "Write", "Bash", "Grep", "Glob"]
_MAX_DOC_CHARS = 8000

#: The operator setting that bounds a pass's prompt, and its default (ADR-0056). About 40,000
#: tokens at ~4 bytes a token — a fifth of a 200,000-token window, the smallest default among the
#: harnesses the worker image pins — and a third of the 477,369-byte brief this repository's own
#: documents made at d29b94a, which every turn of every pass re-read.
ENV_VAR_PROMPT_BUDGET = PROMPT_BUDGET_VARIABLE
DEFAULT_PROMPT_BUDGET = 160_000
#: The value that turns the budget off: every document inlined, as before #364.
PROMPT_BUDGET_OFF = "off"


class PromptBudgetError(ValueError):
    """`BEEVERFORGE_PROMPT_BUDGET` holds a value nobody can read. One sentence, naming the
    variable, the value and the forms it takes — a job holds on it and `doctor` fails on it,
    because reading it as the default would leave an operator believing a budget is set."""


def prompt_budget(env: dict[str, str] | None = None) -> int | None:
    """The bytes a pass's brief and plan may take together, or None when the operator turned the
    budget off. Unset or blank is `DEFAULT_PROMPT_BUDGET`; anything but a positive whole number or
    `off` raises `PromptBudgetError`.

    AN OPERATOR SETTING, read from the worker's environment and never from a manifest: the
    manifest lives in the repository the agent edits, and what every pass costs is not that
    repository's to decide (ADR-0056)."""
    raw = ((env if env is not None else os.environ).get(ENV_VAR_PROMPT_BUDGET) or "").strip()
    if not raw:
        return DEFAULT_PROMPT_BUDGET
    if raw.lower() == PROMPT_BUDGET_OFF:
        return None
    if raw.isascii() and raw.isdigit() and int(raw) > 0:
        return int(raw)
    raise PromptBudgetError(
        f"{ENV_VAR_PROMPT_BUDGET} is {raw!r}, which is neither a number of bytes nor "
        f"`{PROMPT_BUDGET_OFF}` — set it to a positive whole number of bytes (unset means "
        f"{DEFAULT_PROMPT_BUDGET:,}) or to `{PROMPT_BUDGET_OFF}` to inline every document.")


def _md_files(repo: Path, glob: str | None) -> list[Path]:
    """The `.md` files a manifest glob names — resolved by THE ONE RESOLVER of `docs.constraints`
    (`records.declared`), which every reader of the glob shares. A trailing `**` once turned CI red
    on 3.12 here (it yields only folders there); normalised in one place, it is normalised for
    Documents, the move and the conformance check too."""
    from beeverforge.product.records import declared

    return [p for p in declared(repo, glob) if p.suffix == ".md"]


ORG_DEFAULTS_DIR = Path(__file__).resolve().parent.parent / "org_defaults"

#: WHAT BECAME OF A DOCUMENT the cascade considered (#81). `beeverforge explain` prints these, and
#: they are written by the reads below — the job's own — and never derived a second time, so the
#: explanation cannot disagree with the prompt it explains.
KEPT = "kept"
WAIVED = "waived"
REPLACED = "replaced"
REFUSED = "refused"
MISSING = "missing"
#: An operator directory that is configured, present, and holds no `.md` at all.
EMPTY = "empty"
#: The operator's `reference/` documents, when the box cannot open them and they are not indexed.
UNREACHABLE = "unreachable"
#: A document that could not be decoded as UTF-8 — left out, never a traceback (#427).
UNREADABLE = "unreadable"

#: The layers that are not a manifest key. A project's own entries are traced under the key that
#: names them (`docs.guidelines`, `components.<name>.guidelines`, `docs.constraints`), the same key
#: `declared_guidelines` carries and the doctor prints.
FRAMEWORK = "framework"
#: The manifest key that names the project's size rule — traced like the other keys (#1146).
SIZE_RULE_LAYER = "docs.size_rule"
PROFILE = "profile"
OPERATOR = "operator"


@dataclass(frozen=True)
class Traced:
    """One document the cascade considered, where it came from and what became of it (#81).

    `name` is the document AS ITS LAYER ADDRESSES IT: a bare filename for the framework and the
    operator tier — the name a profile's `waive:`/`replace:` uses — and the checkout-relative path
    for everything the project names. `detail` is the profile chain that waived it, the path that
    replaced it, or why it was refused. `text` is exactly what was inlined, None when nothing was:
    the texts of a trace, in order, ARE the context's documents (the guide's guard holds that)."""

    layer: str
    name: str
    fate: str
    detail: str = ""
    text: str | None = None


def _read(path: Path, *, source: str, name: str, open_at: str | None) -> InlinedDocument:
    """One document as a pass may inline it: cut at `_MAX_DOC_CHARS`, with the length it had on
    disk so the cut can be named, and where the agent can open it (None: nowhere — pinned).

    Decoded as `utf-8-sig` exactly as `_doc_summary` does (#427): the locale never decides whether
    a document is readable, and a byte-order mark is not kept in the prompt."""
    full = path.read_text(encoding="utf-8-sig")
    return InlinedDocument(source=source, path=name, open_at=open_at,
                           text=full[:_MAX_DOC_CHARS], chars_on_disk=len(full),
                           whole=full if len(full) > _MAX_DOC_CHARS else "")


def _not_utf8(name: str, exc: UnicodeDecodeError) -> str:
    return f"{name} is not UTF-8 ({exc.reason}) — save it as UTF-8"


def _read_or_dropped(path: Path, *, source: str, name: str, open_at: str | None,
                     trace: list[Traced] | None, layer: str,
                     catch_oserror: bool = True) -> InlinedDocument | None:
    """`_read`, or a document left out and named (#427, #1008): a constraint or guideline that is
    not UTF-8, or that the worker may not open, costs itself, never the job — the agent runs
    without it and both the trace and the log say which file, why and the remedy.

    `catch_oserror=False` lets a caller that names the manifest guideline itself record the
    `OSError`'s own class in the prompt's unread list."""
    try:
        return _read(path, source=source, name=name, open_at=open_at)
    except UnicodeDecodeError as exc:
        _log.warning("%s — the agent runs WITHOUT it.", _not_utf8(name, exc))
        _dropped(trace, layer, name, UNREADABLE, f"not UTF-8 ({exc.reason}) — save it as UTF-8")
        return None
    except OSError as exc:
        if not catch_oserror:
            raise
        _log.warning("%s names %r, which could not be read (%s) — the agent runs WITHOUT it; "
                     "make it readable by the worker.", layer, name, exc)
        _dropped(trace, layer, name, UNREADABLE, "could not be read")
        return None


def _kept(trace: list[Traced] | None, layer: str, name: str, doc: InlinedDocument, *,
          fate: str = KEPT, detail: str = "") -> InlinedDocument:
    """`doc`, which the caller inlines — and its text traced, when a trace is asked for."""
    if trace is not None:
        trace.append(Traced(layer, name, fate, detail, doc.text))
    return doc


def _dropped(trace: list[Traced] | None, layer: str, name: str, fate: str,
             detail: str = "") -> None:
    """Trace a document the job does NOT inline, and why."""
    if trace is not None:
        trace.append(Traced(layer, name, fate, detail))


#: Where a document of a NAMED tier (framework, operator) can be opened from the box, or None.
OpenAt = Callable[[Path], str | None]


def _nowhere(_path: Path) -> str | None:
    """The framework baseline: in the installed package, in no checkout and no mount."""
    return None


def _read_all(docs: list[Path], trace: list[Traced] | None, layer: str,
              open_at: OpenAt = _nowhere) -> list[InlinedDocument]:
    """Every file of `docs`, truncated as the prompt carries it, each one traced KEPT — or dropped
    and named when it is not UTF-8 (#427)."""
    out: list[InlinedDocument] = []
    for p in docs:
        doc = _read_or_dropped(p, source=layer, name=p.name, open_at=open_at(p), trace=trace,
                               layer=layer)
        if doc is not None:
            out.append(_kept(trace, layer, p.name, doc))
    return out


#: Why `resolve_inside` refuses an entry. The job's warning branches on them and the doctor's
#: `guidelines` line says them, so the two surfaces cannot drift into two vocabularies (#350).
OUTSIDE = "outside the repository"
ITSELF = "the repository itself, not a file"


def _resolved(path: Path, named: Path | str) -> Path:
    """`path` with its links followed, or `OSError` when a link loops — on every supported Python.

    A link that loops (a guideline linked to itself, or a path through such a link) has no place
    it leads, and Python's `resolve()` stopped agreeing on that (review of #1149): 3.12 raises
    `RuntimeError`, while 3.13 returns the looping path as if it were a file — which is inside the
    repository, so the doctor passed it and the job read it as an `OSError` instead of refusing
    it. So the loop is detected here, not left to the interpreter: a path that resolution has
    left still standing on a link, or that the system cannot stat for too many links (ELOOP), is
    one. A path that is merely MISSING resolves as before and is no loop — its reader says
    "missing", which is a different thing to fix."""
    try:
        resolved = path.resolve()
    except RuntimeError as exc:
        raise OSError(errno.ELOOP, f"{str(named)!r} could not be resolved: {exc}") from exc
    try:
        st = os.lstat(resolved)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise OSError(errno.ELOOP, f"{str(named)!r} could not be resolved: it links to "
                                       f"itself") from exc
        return resolved                     # missing, or not ours to stat: its reader says which
    if stat.S_ISLNK(st.st_mode):
        raise OSError(errno.ELOOP, f"{str(named)!r} could not be resolved: it links to itself")
    return resolved


def resolve_inside(repo_path: Path, relative: str) -> tuple[Path, str]:
    """Where `relative` resolves in the checkout, and why the job refuses it — `""` if it does not.

    THE RULE WITHOUT ITS VOICE (#350). `_inside` is the job's door and says each refusal in its
    log; `beeverforge doctor` asks this same function of the project's checkout before the first
    job and says the answer in its `guidelines` line. The doctor used to read the manifest's text
    alone, so a guideline committed as a link out of the repository passed there while every job
    refused it here and the agent ran without it — the shape of a deployment that symlinks its
    central standards into each repository, the workaround #318 was filed about. One function
    decides for both, so they cannot disagree again.

    The resolved path comes back even when refused, so a refusal can say where a link leads.
    Raises `OSError` when the join cannot be resolved (`_resolved`); `_inside` reads that as a
    refusal."""
    root = _resolved(repo_path, repo_path)
    candidate = _resolved(repo_path / relative, relative)
    if candidate == root:
        # THE ROOT IS NOT OUTSIDE, and saying so would send somebody looking for an escape that
        # is not there (review of #346): `.`, `docs/..` or an empty entry names the repository
        # itself, which is no file to read
        return candidate, ITSELF
    if not candidate.is_relative_to(root):
        return candidate, OUTSIDE
    return candidate, ""


def _inside(repo_path: Path | None, relative: str, *, named_by: str = "a profile") -> Path | None:
    """`repo_path / relative`, or None if that escapes the checkout.

    A profile is an asset and assets are read into the PROMPT. `../../../etc/passwd` as a
    `replace:` target would put whatever it found in front of the model, so the join is contained
    the way `util/scratch.py` contains its own: resolve, then require the result to still be under
    the root (`resolve_inside`). Resolving is what also refuses a link committed inside the
    repository that points out of it.

    `docs.guidelines` goes through the same door (#329). It is the repository's own content — the
    manifest lives in the tree the agent edits — so an absolute entry, or one that climbs out,
    named any readable file on the worker and had it inlined into the prompt. Refusing it is LOUD,
    never a quiet absence: the job's log names the entry and where central guidelines belong, and
    `beeverforge doctor` fails the project before the first job (`doctor._guidelines`).
    """
    if repo_path is None:
        return None
    try:
        candidate, refused = resolve_inside(repo_path, relative)
    except OSError as exc:
        _log.warning("%s names %r, which could not be resolved (%s) — REFUSED, and the agent "
                     "runs WITHOUT it.", named_by, relative, exc)
        return None
    if refused == ITSELF:
        _log.warning(
            "%s names %r, which is the repository itself, not a file — REFUSED, and the agent "
            "runs WITHOUT it; name the guideline's file.", named_by, relative)
        return None
    if refused == OUTSIDE:
        _log.warning(
            "%s names %r, which resolves outside the checkout — REFUSED, and the agent runs "
            "WITHOUT it. Guideline paths are read into the agent's prompt, so they stay inside "
            "the repository; an organisation's central guidelines belong in %s, which the "
            "operator sets.", named_by, relative, operator_guidelines.ENV_VAR)
        return None
    return candidate


def _why_refused(repo_path: Path | None, relative: str) -> str:
    """The reason `_inside` refused `relative`, for the trace — asked of the same `resolve_inside`
    it asked, so the two cannot name different reasons."""
    if repo_path is None:
        return "no checkout"
    try:
        return resolve_inside(repo_path, relative)[1] or "could not be resolved"
    except OSError:
        return "could not be resolved"


def declared_guidelines(manifest) -> list[tuple[str, str]]:
    """Every guideline path the manifest names, with the key that names it — `docs.guidelines`
    first, then each component's — for the job that reads them and the doctor that checks them."""
    named = [("docs.guidelines", g) for g in manifest.docs.guidelines]
    for name, comp in manifest.components.items():
        named += [(f"components.{name}.guidelines", g) for g in comp.guidelines]
    return named


def _resolve_tier(docs: list[Path], profile: ResolvedProfile | None,
                  repo_path: Path | None, *, source: str, layer: str = FRAMEWORK,
                  trace: list[Traced] | None = None,
                  open_at: OpenAt = _nowhere) -> list[InlinedDocument]:
    """Read an ordered list of NAMED guideline files, applying the profile's waive/replace.

    ONE MECHANISM, TWO TIERS. The framework baseline (`org_defaults/*.md`) and the operator's own
    guidelines are both addressed by filename, and a profile waives or replaces either the same
    way (#318). `source` names where a KEPT file comes from — "framework's own", "operator's own" —
    for the one warning that mentions it: a replacement that is not in the checkout must not
    subtract the standard it was meant to replace.

    Does NOT warn about a waive/replace naming a file no tier has: that is decided ONCE, across
    both tiers together, by `_unknown_names` — a name unknown here may be known there.

    `trace`, when given, receives every file under `layer` with what became of it (#81) — from
    the branch that decided it, so `beeverforge explain` reads the decision and not a copy of it.

    `open_at` says where the box can open a file of this tier (#364). A replacement is in the
    checkout, so it opens at the path the profile named — except the framework's, which stays
    pinned like the rest of the baseline (ADR-0056)."""
    if profile is None:
        return _read_all(docs, trace, layer, open_at)
    waived = set(profile.waived_guidelines())
    replaced = profile.replaced_guidelines()
    chain = " → ".join(profile.names)
    out: list[InlinedDocument] = []
    for p in docs:
        if p.name in waived:
            _dropped(trace, layer, p.name, WAIVED, chain)
            continue
        substitute = replaced.get(p.name)
        unreadable_replacement = False
        if substitute is not None:
            doc = _inside(repo_path, substitute)
            try:
                present = doc is not None and doc.is_file()
            except OSError:
                present = doc is not None
            if present:
                at = None if layer == FRAMEWORK else substitute
                try:
                    replacement = _read(doc, source=layer, name=p.name, open_at=at)
                except UnicodeDecodeError as exc:
                    unreadable_replacement = True
                    _log.warning("%s — the %s %s is used instead; check the format.",
                                 _not_utf8(substitute, exc), source, p.name)
                    _dropped(trace, layer, substitute, UNREADABLE, _not_utf8(substitute, exc))
                except OSError as exc:
                    unreadable_replacement = True
                    _log.warning("%s names %r, which could not be read (%s) — the %s %s is used "
                                 "instead; make it readable by the worker.",
                                 layer, substitute, exc, source, p.name)
                    _dropped(trace, layer, substitute, UNREADABLE, "could not be read")
                else:
                    out.append(_kept(trace, layer, p.name, replacement, fate=REPLACED,
                                     detail=substitute))
                    continue
            if not unreadable_replacement:
                # THE ORIGINAL FILE STAYS. A replacement that is not there must not subtract: the
                # project asked for a different rule, not for no rule, and honouring half of that
                # would silently drop a standard on a bad path.
                _log.warning(
                    "profile %s replaces %r with %r and no such file exists in the checkout — the "
                    "%s %s is used instead; check the path.",
                    " → ".join(profile.names), p.name, substitute, source, p.name)
        # `detail` ON A KEPT FILE is the replacement a profile named and the checkout lacks — the
        # trace says why the original is still there, as the warning above does. An unreadable
        # replacement has already been traced UNREADABLE: the original is simply kept.
        original = _read_or_dropped(p, source=layer, name=p.name, open_at=open_at(p),
                                    trace=trace, layer=layer)
        if original is not None:
            out.append(_kept(trace, layer, p.name, original,
                             detail="" if unreadable_replacement else (substitute or "")))
    return out


def _unknown_names(profile: ResolvedProfile, known: set[str],
                   trace: list[Traced] | None = None) -> None:
    """Warn for every waived/replaced name no waivable tier actually has.

    A profile that waives or replaces a file no tier defines is a declaration written against a
    platform that has moved — the file was renamed, or the name was a guess. It reads as though a
    rule was dropped when the rule is still being injected, which is the most expensive shape of
    silence here: the operator believes the class is looser than it is. Decided across BOTH the
    framework baseline and the operator tier, so waiving an operator guideline by name is not
    mistaken for a typo. Traced MISSING under the profile layer, `detail` the line that names it."""
    named = set(profile.waived_guidelines()) | set(profile.replaced_guidelines())
    for name in sorted(named - known):
        # THE WHOLE CHAIN, NOT THE LEAF. These entries accumulate from every profile in the
        # `extends` chain, so naming only the profile the manifest wrote sends an operator to grep
        # the one file that does not contain the line.
        _log.warning(
            "profile %s names %r and no such framework or operator guideline exists — the "
            "deployment ships %s. That line of the profile changes NOTHING; check the name.",
            " → ".join(profile.names), name, ", ".join(sorted(known)) or "none")
        _dropped(trace, PROFILE, name, MISSING,
                 "waive" if name in profile.waived_guidelines() else "replace")


def _org_defaults(profile: ResolvedProfile | None = None,
                  repo_path: Path | None = None,
                  extra_known: set[str] | None = None,
                  trace: list[Traced] | None = None) -> list[InlinedDocument]:
    """Framework-owned baseline guidelines (beeverforge/org_defaults/*.md).

    THIS USED TO SAY "injected into EVERY job regardless of project", and that sentence was the
    measurement of what the platform could not express. A throwaway proof-of-concept and a
    regulated bank's legacy monolith received the same twelve engineering rules and the same TDD
    mandate, because the platform had no word for what a project IS. The profile is that word, and
    this is the first place it changes anything.

    WITH NO PROFILE NOTHING MOVES. `None` returns exactly what this function always returned, so a
    project that declares no class is unaffected — most will not declare one, and a dimension that
    quietly re-rules existing projects would be a migration disguised as a feature.

    THE DIRECTION A PROFILE MAY MOVE THESE. Guidelines are prose — the weak form of a rule by this
    platform's own thesis — so a class may drop and substitute them; that is the declaration doing
    its job rather than bureaucracy. Gates are the strong form and a profile cannot reach them: the
    floor stays unconditional, and removing a floor gate is an exception, which is a waiver with a
    name and an expiry on it.

    `extra_known` names the OPERATOR tier's filenames, so a profile waiving one of them is not
    warned about here as though the name were a typo — the unknown-name warning spans both
    waivable tiers.
    """
    baseline = [p for p in sorted(ORG_DEFAULTS_DIR.glob("*.md")) if p.is_file()]
    if profile is None:
        return _read_all(baseline, trace, FRAMEWORK)

    known = {p.name for p in baseline} | (extra_known or set())
    _unknown_names(profile, known, trace)
    out = _resolve_tier(baseline, profile, repo_path, source="framework's own", trace=trace)

    for extra in profile.extra_guidelines():
        doc = _inside(repo_path, extra)
        try:
            present = doc is not None and doc.is_file()
        except OSError:
            present = doc is not None
        if present:
            read = _read_or_dropped(doc, source=PROFILE, name=extra, open_at=extra, trace=trace,
                                    layer=PROFILE)
            if read is not None:
                out.append(_kept(trace, PROFILE, extra, read))
        else:
            _log.warning(
                "profile %s extends the guidelines with %r and no such file exists in the "
                "checkout — the agent runs WITHOUT it; check the path.",
                " → ".join(profile.names), extra)
            if doc is None:
                _dropped(trace, PROFILE, extra, REFUSED, _why_refused(repo_path, extra))
            else:
                _dropped(trace, PROFILE, extra, MISSING)
    return out


def _warn_if_a_name_lives_in_both_tiers(profile: ResolvedProfile | None,
                                        operator: operator_guidelines.OperatorTier) -> None:
    """Say so when a profile addresses a filename that BOTH tiers carry (review of #328).

    Guidelines are addressed by bare filename, and `_resolve_tier` runs the same profile against
    the framework baseline and the operator tier. So an organisation that ships its own `tdd.md` —
    a name `org_defaults/` already uses — finds that one `waive: [tdd.md]` drops BOTH files, and
    one `replace:` injects the substitute twice. The profile is written for one of them and
    silently acts on two, which is the ambiguity this names.

    A WARNING RATHER THAN A RULE, deliberately: which of the two the author meant cannot be read
    off the file, and guessing would be worse than saying so. Namespacing the operator's names
    (`operator:tdd.md`) would remove the ambiguity instead of reporting it, and that is a contract
    change with a migration behind it, not a line in this function."""
    if profile is None or not operator.guideline_docs:
        return
    addressed = set(profile.waived_guidelines()) | set(profile.replaced_guidelines())
    if not addressed:
        return
    baseline = {p.name for p in ORG_DEFAULTS_DIR.glob("*.md") if p.is_file()}
    both = sorted(({p.name for p in operator.guideline_docs} & baseline) & addressed)
    if both:
        _log.warning(
            "profile %s names %s, and %s carries a file with that name as well as the framework "
            "baseline — a guideline is addressed by bare filename, so the profile acts on BOTH "
            "copies. Rename one of them if only one was meant.",
            " → ".join(profile.names), ", ".join(repr(n) for n in both),
            operator_guidelines.ENV_VAR)


def _operator_open_at(operator_root: str | None) -> OpenAt:
    """Where the box opens an operator guideline: `<operator_root>/<file>`, or nowhere (pinned)
    when the box did not answer — a container that does not mount the directory, a box from
    outside this tree, a context built with no box at all (`explain`, the sizer)."""
    if not operator_root:
        return _nowhere
    return lambda p: f"{operator_root.rstrip('/')}/{p.name}"


def _doc_summary(path: Path) -> str:
    # `utf-8-sig`: a document saved with a byte-order mark puts U+FEFF in front of `---` or `#`,
    # and it would be named by its file name instead of its summary or heading (#321).
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        # A DOCUMENT THAT IS NOT UTF-8 COSTS ITS SUMMARY, NOT THE BRIEF (#325): a UTF-16 file, or
        # one in Latin-1, is indexed by its file name, and the log names it and its remedy.
        _log.warning("%s is not UTF-8 (%s) — it is indexed by its file name; save it as UTF-8",
                     path.name, exc.reason)
        return path.stem
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            try:
                fm = yaml_io.load(parts[1]) or {}
            except yaml.YAMLError as exc:
                # A FRONT MATTER THAT CANNOT BE READ COSTS ITS SUMMARY, NOT THE BRIEF (#1005): the
                # document is named by its heading, and the log says why.
                _log.warning("the front matter of %s could not be read (%s) — it is named by its "
                             "heading", path.name, str(exc).splitlines()[0][:160])
                fm = {}
            if isinstance(fm, dict) and fm.get("summary"):
                return str(fm["summary"])
    for line in text.splitlines():
        if line.startswith("#"):
            return line.lstrip("# ").strip()
    return path.stem


def _constraint_documents(manifest: Manifest, repo_path: Path,
                          trace: list[Traced] | None = None,
                          records=None) -> list[InlinedDocument]:
    """The project's declared decision records as a pass inlines them: each cut at
    `_MAX_DOC_CHARS`, traced when a trace is asked for. The ONE reader — `build_context` and
    `review_constraints` both come here (#81).

    `records` is the product's design records as the run was lent them from its context repository
    (T7, `product_material.lent_records`): the ones the card cites come FIRST, whole and never left
    out (`InlinedDocument.cited`); a record of the code repository whose file name is one of them
    was moved there, and the lent copy is the one read."""
    moved = records.names if records is not None else set()
    documents = []
    if records is not None:
        for record in records.cited:
            documents.append(_kept(trace, CONTEXT_RECORDS, record.path, InlinedDocument(
                source=CONTEXT_RECORDS, path=record.path, open_at=records.open_at(record),
                text=record.text, chars_on_disk=len(record.text), cited=True)))
    for p in _md_files(repo_path, manifest.docs.constraints):
        relative = p.relative_to(repo_path).as_posix()
        name = p.name
        p = _inside(repo_path, relative, named_by="docs.constraints")
        if p is None:
            _dropped(trace, "docs.constraints", relative, REFUSED,
                     _why_refused(repo_path, relative))
            continue
        if name in moved:
            _dropped(trace, "docs.constraints", relative, REPLACED,
                     f"read from the product's context repository ({records.folder}/{name})")
            continue
        read = _read_or_dropped(p, source="docs.constraints", name=relative, open_at=relative,
                                trace=trace, layer="docs.constraints")
        if read is not None:
            documents.append(_kept(trace, "docs.constraints", relative, read))
    return documents


def _with_moved_records_followed(ticket, records):
    """`ticket` naming each design record that moved where it is now — for the one question of
    whether the card delivers a document of the CODE repository: a card that cites
    `docs/adr/0037-x.md` was read as one that writes it there."""
    if records is None or not records.moved:
        return ticket

    def now(text):
        for was, is_at in records.moved:
            text = str(text or "").replace(was, is_at)
        return text

    return ticket.model_copy(update={
        "title": now(ticket.title), "objective": now(ticket.objective),
        "in_scope": [now(x) for x in ticket.in_scope],
        "acceptance_criteria": [c.model_copy(update={"text": now(c.text)})
                                for c in ticket.acceptance_criteria]})


def records_index(records) -> list[str]:
    """The product's design records a pass does NOT inline, each `<where the box opens it> —
    <title>` (T7), and a last line counting those past the bound that were not read — every record
    named, none left out of a pass unnamed. `[]` when the records are not in the context
    repository."""
    if records is None:
        return []
    root = f"{records.open_root.rstrip('/')}/" if records.open_root else ""
    # FIRST, THE ONES THE CARD NAMES WHERE THEY NO LONGER ARE: a builder that looked for the path
    # the card cites found nothing there, and could write the record again
    lines = [f"`{was}`, which this card names, moved: it is `{root}{now}`. Read it there; nothing "
             f"is written at `{was}` in the code repository" for was, now in records.moved]
    lines += [f"`{records.open_at(r)}` — {r.title}" for r in records.others]
    if records.not_read:
        lines.append(f"…and {records.not_read} more under `{records.open_root.rstrip('/')}/"
                     f"{records.folder}/`, not read for this brief: list the folder")
    return lines


#: What a pass says in the log when the manifest keeps the design records in the product's context
#: repository and the pass was not lent them.
RECORDS_NOT_LENT = (
    "docs.records says the design records are in the product's context repository, and "
    "this pass was not lent them — the agent runs WITHOUT them; see the product material "
    "lines above (BEEVERFORGE_PRODUCT_MATERIAL_*).")

#: `review_constraints`' default: the budget is the operator's, read as the brief reads it.
_THE_OPERATORS = object()


def _records_alone(texts: list[str]) -> int:
    """`review_constraints`' default measure: the records' own bytes, nothing around them."""
    return sum(_size(t) for t in texts)


def _not_shown(left_out: list[InlinedDocument]) -> str:
    """The last entry when the budget left records out: each by path and size, as the brief's notice
    names a document it leaves out (ADR-0056), and read from the base, which the change's own
    tree may not be."""
    named = ", ".join(f"{d.path} ({d.chars_on_disk:,} characters)" for d in left_out)
    return (f"Not shown, under the prompt budget ({PROMPT_BUDGET_VARIABLE}), as the base branch "
            f"has them (the copy in the change's own tree may be edited by the change): {named}")


def review_constraints(manifest: Manifest, repo_path: Path, *,
                       measure: Callable[[list[str]], int] = _records_alone,
                       budget: int | None | object = _THE_OPERATORS,
                       records=None, project: str = "") -> list[str]:
    """The decision records the reviewer checks the change against (#81, ADR-0001 D-9): the texts
    `build_context` resolves from `docs.constraints` — and, of one longer than a brief inlines,
    the whole of it where the budget has room (`_fit`).

    Read from `repo_path` — the commit the job started from (`base_rules`), which is what
    `build_context` reads — and never from the job's own worktree, so a change cannot rewrite the
    record it is checked against. A project that declares none gets `[]`, and the review prompt it
    always had.

    UNDER THE OPERATOR'S PROMPT BUDGET (ADR-0056, `BEEVERFORGE_PROMPT_BUDGET`), OVER THE WHOLE
    PROMPT: `measure(texts)` is the size of the prompt that carries `texts` as its records — the
    review's card, diff and validations already in it (`adapters.reviewer.fit.records_for`) — so
    the fixed parts are counted first and the records fill what is left, as the brief does.
    Records are tried in the order the brief fills them (`_fill_order`: within one source the last
    first, so a numbered record that amends an earlier one is the one kept), each kept while the
    whole still fits, the notice naming the rest included in every trial. A budget turned off
    keeps every record.

    THE PRODUCT'S DESIGN RECORDS, WHEN ITS CONTEXT REPOSITORY KEEPS THEM (`records`): the ones
    the card cites first, whole and always kept, and every other one named by title and path in a
    last entry the budget never removes."""
    return _fit(_constraint_documents(manifest, repo_path, records=records), measure, budget,
                named=_records_named(records), limit="review.records", project=project)


def _fit(documents: list[InlinedDocument], measure: Callable[[list[str]], int],
         budget: int | None | object, unread: list[str] | None = None, *,
         named: list[str] | None = None, limit: str = "", project: str = "",
         whole_within: int = 1) -> list[str]:
    """`documents` kept in the order the brief fills them while `measure` of the whole stays within
    `budget`; the notice naming what was left out, and `unread` (documents that could not be read,
    each already said), included in every trial. A budget turned off keeps every document. A
    document the card cites is always kept, and `named` — the entry that names the documents not
    handed whole — is a last entry the budget never removes.

    A LONG ONE IS HANDED WHOLE WHERE THERE IS ROOM. Each document is first fitted as the brief
    inlines it (`_MAX_DOC_CHARS`), so as many are shown as ever were; then each cut one is made
    whole, in the same order, while the prompt stays within `budget // whole_within`. What stays
    cut ends with the words that say how much is missing: a record read to its eight thousandth
    character read like one that ends there, and the rule past it was never checked. It is counted
    as `limit` of `project`."""
    named = list(named or [])
    if budget is _THE_OPERATORS:
        budget = prompt_budget()
    notes = [_unread_notice(unread)] if unread else []
    if budget is None:
        return [d.whole or d.text for d in documents] + named + notes
    kept: set[int] = {i for i, d in enumerate(documents) if d.cited}
    whole: set[int] = set()

    def shown(i: int) -> str:
        d = documents[i]
        if not d.whole or i in whole:
            return d.whole or d.text
        return (f"{d.text}\n[… cut here: {limits.left_out(len(d.text), len(d.whole))}; the whole "
                f"of it is `{d.path}`, as the base branch has it]")

    def chosen() -> list[str]:
        texts = [shown(i) for i in range(len(documents)) if i in kept]
        left_out = [d for i, d in enumerate(documents) if i not in kept]
        return texts + ([_not_shown(left_out)] if left_out else []) + named + notes

    for i in _fill_order(documents):
        kept.add(i)
        if measure(chosen()) > budget:
            kept.discard(i)
    for i in _fill_order(documents):
        if i in kept and documents[i].whole:
            whole.add(i)
            if measure(chosen()) > budget // whole_within:
                whole.discard(i)
                limits.reached(limit, project, shown=len(documents[i].text),
                               of=len(documents[i].whole))
    return chosen()


def _records_named(records) -> list[str]:
    """The review's entry naming the product's design records it is not handed whole."""
    lines = records_index(records)
    if not lines:
        return []
    return ["The product's other design records, in its context repository, not shown here — "
            "named by where they are and their title: " + "; ".join(lines)]


def _unread_notice(unread: list[str]) -> str:
    """The entry naming guidelines the reviewer was not handed because they could not be read."""
    return "Not shown, could not be read: " + "; ".join(unread)


def _left_out(named_by: str, guideline: str, why: str, unread: list[str]) -> None:
    """A guideline the reviewer is not handed: kept for the notice, and said in the log."""
    unread.append(f"{guideline} ({why})")
    _log.warning("%s names %r, which could not be shown to the reviewer (%s) — the review runs "
                 "without it.",
                 named_by, guideline, why)


def read_guidelines(named: Iterable[tuple[str, str]], repo_path: Path
                    ) -> Iterator[tuple[str, str, InlinedDocument | None, str]]:
    """`(named_by, path, its document, "")` for each `(named_by, path)` of `named`, in order, or
    `(named_by, path, None, why)`: read from `repo_path` and contained in it (`resolve_inside`). A
    file that is missing, refused or not UTF-8 costs itself alone. ONE AT A TIME, so a reader that
    keeps no text never holds them all."""
    for named_by, g in named:
        # The job's door (`_inside`) says a refusal as the AGENT's ("runs WITHOUT it"); each reader
        # of this one says it as its own, so the refusal is handed over, through the same rule.
        try:
            inside, refused = resolve_inside(repo_path, g)
        except (OSError, ValueError):       # ValueError: a NUL byte in the path
            inside, refused = None, "could not be resolved"
        if refused or inside is None:
            yield named_by, g, None, refused or "could not be resolved"
            continue
        try:
            document = _read(inside, source=named_by, name=g, open_at=g)
        except FileNotFoundError:
            yield named_by, g, None, MISSING
        except UnicodeDecodeError as exc:
            yield named_by, g, None, f"not UTF-8 ({exc.reason}) — save it as UTF-8"
        except OSError as exc:
            yield named_by, g, None, type(exc).__name__
        else:
            yield named_by, g, document, ""


def _guideline_documents(manifest: Manifest, repo_path: Path) -> tuple[list[InlinedDocument],
                                                                       list[str]]:
    """The guidelines the manifest names, read from `repo_path` through the door the job's own
    context uses (`_inside`: contained in the repository), and the ones that could not be read,
    each as `path (why)`. A file that is missing, refused or not UTF-8 costs itself, never the
    review. Raises `OSError` when the clone itself is not a directory."""
    named = declared_guidelines(manifest)
    if named and not repo_path.is_dir():
        raise FileNotFoundError(f"the base clone {repo_path} is not a directory")
    documents: list[InlinedDocument] = []
    unread: list[str] = []
    for named_by, g, document, why in read_guidelines(named, repo_path):
        if document is None:
            _left_out(named_by, g, why, unread)
        else:
            documents.append(document)
    return documents, unread


def review_guidelines(manifest: Manifest, repo_path: Path, *,
                      measure: Callable[[list[str]], int] = _records_alone,
                      budget: int | None | object = _THE_OPERATORS,
                      project: str = "") -> list[str]:
    """The project's own guidelines the reviewer is handed (#1149): `docs.guidelines`, then each
    component's, fitted under the prompt budget like `review_constraints` (ADR-0056) — a long one
    whole only while the prompt stays under HALF of it, because the decision records are fitted
    into what the guidelines leave.

    Read from `repo_path` — the commit the job started from (`base_rules`) — and never from the
    job's worktree, so a change cannot rewrite the rule it is checked against. A project that
    declares none gets `[]`. A guideline that cannot be read is named in the last entry, not raised.
    Raises `OSError` when `repo_path` cannot be read at all, and `PromptBudgetError` when the budget
    cannot."""
    documents, unread = _guideline_documents(manifest, repo_path)
    if not documents and not unread:
        # NOTHING TO FIT IS NOTHING TO SAY (review of #1149): the budget is not read for a project
        # that names no guideline, so an unreadable one cannot hand its review a note about
        # guidelines it never had
        return []
    return _fit(documents, measure, budget, unread, limit="review.guidelines", project=project,
                whole_within=2)


def build_context(
    manifest: Manifest, repo_path: Path, ticket: Ticket, *, knowledge_map: str | None = None,
    knowledge_path: Path | None = None, knowledge_bundle_dir: Path | None = None,
    profile: ResolvedProfile | None = None, reference_root: str | None = None,
    trace: list[Traced] | None = None, operator_root: str | None = None,
    product: ProductInReach | None = None, records=None,
    delivery: DocumentsDelivery | None = None, index_path: Path | None = None,
) -> AgentContext:
    """The context a pass carries. `trace`, when given, receives one `Traced` per document the
    cascade considered, in the order the brief inlines them — the constraints, then every
    guideline tier — with what became of each (#81). `beeverforge explain` is its reader; a job
    passes none and nothing about the job changes.

    The documents land in `documents`, each with where the agent can open it, and the budget the
    brief fills them under is the operator's (`prompt_budget()`, ADR-0056); raises
    `PromptBudgetError` when that setting cannot be read. `operator_root` is where THIS box can open
    the operator's directory — the box's `guidelines_path` answer — and None pins the operator tier,
    because a document the agent cannot open must not be left out.

    `product` is the product's context repository as the runner lent it to this job's box
    (`runtime/product_material.py`), carried as it is; and the context says why the card's
    deliverable is a document in the repository when it is one (`document`), so the brief points the
    builder at its role's section for that (builder-has-the-product, rules 1 and 2).

    `records` is the product's design records as that box was lent them (T7,
    `product_material.lent_records`): the cited ones whole and first, the others named
    (`records_index`); None reads the code repository's as always. `delivery` is what the card
    delivers into the context repository and where the builder writes it, None for code.

    `repo_path` is where the project's rules are read from — its decision records, its guidelines,
    the files a profile names, its size rule: for a job, its base commit's (`base_rules`).
    `index_path` is the tree the agent opens files in, when that is another one: the index of
    `docs.architecture` names that tree's."""
    budget = prompt_budget()
    constraints = _constraint_documents(manifest, repo_path, trace, records=records)
    if getattr(manifest.docs, "records", None) == "context" and records is None:
        # THE MANIFEST SAYS ITS RECORDS ARE IN THE PRODUCT'S CONTEXT REPOSITORY, and this pass was
        # not lent them: said, never a pass that quietly runs without the constitution
        _log.warning(RECORDS_NOT_LENT)
        _dropped(trace, "docs.records", "context", UNREACHABLE)
    # A declared doc-role that resolves to zero files is almost always a bug (bad glob or
    # missing docs), and it degrades the agent SILENTLY — it just runs with less project
    # knowledge. Surface it (→ stdout → CloudWatch) instead of swallowing it. (This is how
    # a Python-3.12 glob change once dropped every project's constraints unnoticed.)
    if manifest.docs.constraints and not [d for d in constraints if d.source != CONTEXT_RECORDS] \
            and not (records is not None and records.names):
        _log.warning(
            "docs.constraints %r matched no .md files — the agent runs WITHOUT the "
            "project's constraints (ADRs); check the path/glob.", manifest.docs.constraints
        )
        _dropped(trace, "docs.constraints", manifest.docs.constraints, MISSING)

    guideline_paths = declared_guidelines(manifest)
    # The DEPLOYMENT's own guidelines (#318) — an organisation's central standards, contained.
    # A missing or empty directory WARNS the way `docs.constraints` does above: a setting nobody
    # honours degrades the agent silently otherwise.
    operator = operator_guidelines.gather()
    if operator.missing:
        _log.warning(
            "%s names %s and no such directory exists — every job runs WITHOUT the operator's "
            "central guidelines; check the path.", operator_guidelines.ENV_VAR, operator.dir)
        _dropped(trace, OPERATOR, str(operator.dir), MISSING)
    elif operator.empty:
        _log.warning(
            "%s names %s and it holds no .md guidelines — every job runs WITHOUT the operator's "
            "central guidelines; check the directory.", operator_guidelines.ENV_VAR, operator.dir)
        _dropped(trace, OPERATOR, str(operator.dir), EMPTY)
    _warn_if_a_name_lives_in_both_tiers(profile, operator)
    # THE ORDER IS THE WEIGHT (#318): framework baseline first (shaped by the project's class, if
    # it declares one), THEN the operator's own guidelines, THEN the project's own house rules —
    # so a class outranks the framework, the deployment outranks the class, and the project keeps
    # the last word. A profile waives/replaces the operator tier by name exactly as it does the
    # framework's, so its filenames join the known set the unknown-name warning checks against.
    guidelines = _org_defaults(profile, repo_path,
                               {p.name for p in operator.guideline_docs}, trace)
    guidelines += _resolve_tier(operator.guideline_docs, profile, repo_path,
                                source="operator's own", layer=OPERATOR, trace=trace,
                                open_at=_operator_open_at(operator_root))
    unread: list[str] = []
    for named_by, g in guideline_paths:
        # CONTAINED (#329): the manifest is the repository's, so what it names is read from it
        doc = _inside(repo_path, g, named_by=named_by)
        if doc is None:
            why = _why_refused(repo_path, g)
            unread.append(f"{g} ({why})")
            _dropped(trace, named_by, g, REFUSED, why)
            continue
        try:
            if not doc.is_file():
                unread.append(f"{g} (missing)")
                _dropped(trace, named_by, g, MISSING)
                # Same rule as the two globs above, which had the warning while this list dropped
                # entries in silence (v2 verification pass, 2026-08-10): a guideline the manifest
                # NAMES and the checkout lacks degrades the agent quietly — a rule the team wrote
                # down and nobody is following, with nothing saying so.
                _log.warning(
                    "%s names %r and no such file exists in the checkout — the agent runs WITHOUT "
                    "that guideline; check the path.", named_by, g
                )
                continue
            # A FILE THAT CANNOT BE READ COSTS ITSELF, NEVER THE PASS (#1008): one saved in Latin-1
            # raised out of here and left every card of the project unsized and every job without a
            # context. Not UTF-8 is `_read_or_dropped`'s (#427, traced and logged there); a file the
            # worker cannot open (or stat) is this one's. Each is named in the prompt as unread.
            read = _read_or_dropped(doc, source=named_by, name=g, open_at=g,
                                    trace=trace, layer=named_by, catch_oserror=False)
        except OSError as exc:
            unread.append(f"{g} (could not be read: {type(exc).__name__})")
            _dropped(trace, named_by, g, UNREADABLE, "could not be read")
            _log.warning("%s names %r, which could not be read (%s) — the agent runs WITHOUT "
                         "that guideline; make it readable by the worker.", named_by, g, exc)
            continue
        if read is None:
            unread.append(f"{g} (could not be read: not UTF-8)")
            continue
        guidelines.append(_kept(trace, named_by, g, read))

    indexed = index_path or repo_path
    index_lines = [
        f"{p.relative_to(indexed)} — {_doc_summary(p)}"
        for p in _md_files(indexed, manifest.docs.architecture)
    ]
    if manifest.docs.architecture and not index_lines:
        _log.warning(
            "docs.architecture %r matched no .md files — the agent gets no architecture "
            "index; check the path/glob.", manifest.docs.architecture
        )
        _dropped(trace, "docs.architecture", manifest.docs.architecture, MISSING)
    # The operator's `reference/` documents feed the SAME index, on the same terms (#318): a long
    # central standard is INDEXED (title + summary) and read on demand, never inlined on every job.
    #
    # AND THE PATH IS THE ONE THE AGENT CAN OPEN, which is the box's answer and not ours (review
    # of #328). These entries used to be labelled relative to the operator directory, like
    # `docs.architecture`'s repo-relative ones — and the agent works from the checkout: on a
    # container box the directory is not mounted at all, and on a worktree box `reference/big.md`
    # resolves INSIDE the repository, where it finds nothing or, worse, a different file with the
    # same name. `reference_root` is where this box can open them; without it they are not
    # indexed, because an entry the agent cannot open costs a tool call and reads as a document
    # somebody deleted.
    if operator.dir is not None and operator.reference_docs:
        if reference_root:
            index_lines += [
                f"{reference_root.rstrip('/')}/"
                f"{operator_guidelines.reference_label(operator.dir, p)} — {_doc_summary(p)}"
                for p in operator.reference_docs
            ]
        else:
            _log.warning(
                "%s holds %d reference document(s) and this box cannot reach %s, so they are NOT "
                "indexed — the agent is told about no document it cannot open. A container box "
                "needs that directory mounted; see `guidelines` in the box knobs.",
                operator_guidelines.ENV_VAR, len(operator.reference_docs), operator.dir)
            _dropped(trace, OPERATOR, f"{operator_guidelines.REFERENCE_SUBDIR}/", UNREACHABLE,
                     str(len(operator.reference_docs)))

    # Knowledge Layer, Phase 1 (opt-in via manifest.knowledge_map). Fail-safe: a missing,
    # stale, or orphaned bundle yields "" and the agent just searches the code as before —
    # we never inject knowingly-stale knowledge (§12). Freshness is checksum-based here
    # (git-free, deterministic), so this stays cheap and side-effect-free per job.
    #
    # WHICH TREE we judge matters. The bundle must be read from the JOB'S OWN CHECKOUT
    # (`knowledge_path` — the sandbox workspace), not from `repo_path`: repo_path is the shared,
    # long-lived base-branch clone, whose tree can differ from the commit this job actually runs
    # on (and, locally, can be dirty for reasons that have nothing to do with this ticket). The
    # map an agent is told to verify against must describe the code the agent is looking at.
    # None → fall back to repo_path (callers with no workspace, e.g. the sizer).
    #
    # And WHEN we judge it matters: only the CLEAN checkout is a valid verdict. A caller passes
    # `knowledge_map` to REUSE the value decided at the initial (pre-edit) pass — otherwise a
    # repair/recovery context, built after the agent already edited the workspace, would compare
    # the bundle against the agent's OWN uncommitted changes and spuriously flag it stale (a
    # false positive). None → compute now (the clean initial pass); a passed value (incl. "")
    # → reuse verbatim.
    if knowledge_map is None:
        knowledge_map = load_agent_knowledge(
            knowledge_path or repo_path, enabled=manifest.knowledge_map,
            bundle_dir=knowledge_bundle_dir,
        )

    # THE PROJECT'S SIZE RULE (#1146) is binding on whoever sizes or plans. One that cannot be read
    # is said, and the pass runs without it: a rule nobody can read must not stop a card.
    read = read_size_rule(manifest, repo_path)
    if read.problem:
        _log.warning("%s — the agent runs WITHOUT the project's size rule.", read.problem)
        _dropped(trace, SIZE_RULE_LAYER, manifest.docs.size_rule or "", MISSING)
    elif read.rule is not None:
        # Traced as KEPT with no text: the rule is not one of the cascade's documents (it is its
        # own field of the context), so `explain` must not count it among the inlined ones.
        _dropped(trace, SIZE_RULE_LAYER, manifest.docs.size_rule or "", KEPT,
                 str(read.rule.max_lines or ""))

    return with_the_requirement_that_fits(AgentContext(
        ticket=ticket,
        size_rule=rule_block(read.rule) if read.rule else "",
        documents=constraints + guidelines,
        guidelines_unread=unread,
        prompt_budget=budget,
        doc_index="\n".join(index_lines),
        knowledge_map=knowledge_map,
        allowed_tools=_DEFAULT_TOOLS,
        product=product,
        document=document_in_the_repository(
            _with_moved_records_followed(ticket, records), docs_folders(manifest)),
        records_index=records_index(records),
        delivery=delivery,
        how_to_test=how_to_test(manifest),
    ))


def _inlined_bytes(texts: list[str]) -> int:
    """How many BYTES these already-truncated documents cost in the prompt.

    BYTES, NOT CHARACTERS, and the two differ on this repository's own prose: `_MAX_DOC_CHARS`
    truncates to 8,000 CHARACTERS, and an ADR that spends any of them on `→`, `—` or an accented
    name runs longer once encoded (its README ADRs measure 8,066 bytes for 8,000 characters). The
    argv ceiling the total has to clear is a byte limit (`MAX_ARG_STRLEN`), so the count reported
    is the byte count the box will actually carry."""
    return sum(len(t.encode("utf-8")) for t in texts)


def inlined_document_bytes(manifest: Manifest, repo_path: Path, *,
                           profile: ResolvedProfile | None = None,
                           records=None) -> dict[str, int]:
    """The BYTES each declared document role would inline into every agent pass, AFTER the same
    `_MAX_DOC_CHARS` truncation `build_context` applies — because that is what actually reaches the
    prompt (#7). One entry per role, always present (0 when the role names nothing), so a per-role
    line can point at the setting that changes it and the split cannot collapse into one number —
    and one more per component that names guidelines (`components.<name>.guidelines`, #417),
    because that is a setting of its own.

    WHAT IS DECLARED, BEFORE THE BUDGET. The prompt budget (ADR-0056) decides which of these a
    pass inlines, and `blank_card_fit` says what it decided; this is the corpus it decides over,
    per role, so an operator can see which setting is large. The reads mirror `build_context`
    exactly, role by role, so the number is the one a pass with no budget would pay.

    THAT CLAIM IS CONDITIONAL ON `profile`, AND THE CALLER OWES IT (review of #370). A profile
    waives, replaces or extends the framework baseline and the operator tier (`_org_defaults`,
    `_resolve_tier`), so sizing a profiled project with `profile=None` measures a corpus no pass
    will ever inline. It fails in both directions: a profile that waives a baseline doc makes this
    OVER-report — the false-alarm direction `inlined_document_overflow`'s exemption exists to
    prevent — and one that adds guidelines makes it UNDER-report, staying silent on a real
    overflow. Resolve it as the executor does (`resolve_profile(manifest.profile,
    project_dir=root)`, `machine.py:906`) and hand it here.

    `records` is the product's design records where they live (`product_material.records_at_rest`):
    a record of the code repository whose name is one of them moved, and no pass inlines it from
    here (`_constraint_documents`)."""
    repo = Path(repo_path)
    moved = records.names if records is not None else set()
    constraints: list[str] = []
    for p in _md_files(repo, manifest.docs.constraints):
        if p.name in moved:
            continue
        doc = _inside(repo, p.relative_to(repo).as_posix(), named_by="docs.constraints")
        try:
            if doc is None or not doc.is_file():
                continue
            constraints.append(doc.read_text(encoding="utf-8-sig")[:_MAX_DOC_CHARS])
        except (OSError, UnicodeDecodeError):
            continue
    operator = operator_guidelines.gather()
    framework = [d.text for d in
                 _org_defaults(profile, repo, {p.name for p in operator.guideline_docs})]
    operator_tier = [d.text for d in _resolve_tier(operator.guideline_docs, profile, repo,
                                                   source="operator's own")]
    # EACH GUIDELINE UNDER THE KEY THAT NAMES IT (#417). A component's own `guidelines` were
    # counted under `docs.guidelines`: the total was right and the split sent an operator whose
    # large file was `components.api.guidelines` to shrink the project-wide list instead. The key
    # is the one `declared_guidelines` already carries, and `build_context` reads the same list,
    # so the total does not move. `docs.guidelines` is always a line, like the four roles; a
    # component is a line when it names a guideline (0 when the file is missing — what it
    # declared, measured), never when it names none, which would be a 0 for a setting not there.
    by_source: dict[str, list[str]] = {"docs.guidelines": []}
    for named_by, g in declared_guidelines(manifest):
        texts = by_source.setdefault(named_by, [])
        doc = _inside(repo, g, named_by=named_by)
        if doc is not None:
            try:
                if not doc.is_file():
                    continue
                texts.append(doc.read_text(encoding="utf-8-sig")[:_MAX_DOC_CHARS])
            except (OSError, UnicodeDecodeError):
                continue
    return {
        "docs.constraints": _inlined_bytes(constraints),
        "framework baseline": _inlined_bytes(framework),
        "operator guidelines": _inlined_bytes(operator_tier),
        **{source: _inlined_bytes(texts) for source, texts in by_source.items()},
    }


def inlined_document_summary(per_role: dict[str, int], fit: DocumentFit | None = None) -> str:
    """The one line both `doctor` and `box prove` print — the total, then the per-role split, then
    what the prompt budget makes of them on a blank card (#364) — so the two surfaces say the same
    sentence and neither can drift from the other. `fit` None says nothing about the budget: it
    could not be measured from here."""
    total = sum(per_role.values())
    parts = "; ".join(f"{role}: {n:,} B" for role, n in per_role.items())
    line = (f"{total:,} bytes of declared documents, after {_MAX_DOC_CHARS:,}-char truncation "
            f"({parts})")
    if fit is None:
        return line
    documents = len(fit.kept) + len(fit.left_out)
    cut = len(fit.truncated)
    if fit.budget is None:
        return (f"{line}; no prompt budget (`{ENV_VAR_PROMPT_BUDGET}={PROMPT_BUDGET_OFF}`): a "
                f"blank card's brief inlines all {documents} documents and names the {cut} it "
                f"truncates")
    over = (" — the card's fixed parts and the documents no path in the box reaches pass it "
            "alone" if fit.used > fit.budget else "")
    return (f"{line}; the budget is {fit.budget:,} bytes (`{ENV_VAR_PROMPT_BUDGET}`): a blank "
            f"card's brief inlines {len(fit.kept)} of {documents} documents, truncates {cut} and "
            f"names the other {len(fit.left_out)} by path{over}")


#: The passes EVERY ticket runs with the documents inlined, each behind its own role prompt: the
#: planner, the first one a pickup starts, and the executor, which every repair reuses and which
#: carries the plan on top. Every harness builds both as `f"{role}\n\n{ticket_brief(context)}"`
#: (`claude_code.py`, `codex.py`, `kimi.py`, `opencode.py`); the sizer and the recovery pass carry
#: the same brief behind shorter instructions, so the larger of these two bounds them as well.
_PASSES_THAT_INLINE_THE_DOCUMENTS = ("planner", "executor")

#: A card with nothing written on it. The brief's own text around it is real and the card's words
#: are zero, so every prompt a pass will ever carry for this project is at least this long —
#: and nothing is invented to stand in for a ticket that does not exist yet (#418).
_BLANK_CARD = Ticket(id="", title="", objective="", repo="")


def blank_card_fit(manifest: Manifest, repo_path: Path, *,
                   profile: ResolvedProfile | None = None,
                   operator_root: str | None = None, records=None) -> DocumentFit:
    """What the prompt budget makes of this project's documents on a BLANK card (#364): the fit
    the brief of every ticket starts from, by the brief's own `fit_documents`. A card's words, its
    plan and a knowledge map only take room from it. Raises `PromptBudgetError` as `build_context`
    does; the profile, the operator root and the product's design records are owed by the caller
    as `inlined_document_bytes` owes the profile."""
    from beeverforge.adapters.agent.base import fit_documents

    return fit_documents(build_context(manifest, Path(repo_path), _BLANK_CARD, knowledge_map="",
                                       profile=profile, operator_root=operator_root,
                                       records=records))


def prompt_floor_bytes(manifest: Manifest, repo_path: Path, *,
                       profile: ResolvedProfile | None = None, records=None) -> int:
    """The BYTES, quoted the way the shell will carry them, of the prompt a pass hands its CLI for
    this project and a BLANK card — the floor every ticket's prompt stands on (#418).

    THE NOTE USED TO MEASURE THE DOCUMENTS ALONE, against the raw `MAX_ARG_STRLEN`, while the pass
    refuses on its WHOLE prompt, quoted, against that limit less the command's margin
    (`ARGV_PROMPT_CEILING`). Measured on this tree, no operator tier, ADRs of 8,000 characters: the
    planner's instructions and the brief around the documents add 7,704 bytes once quoted, and the
    margin 4,096 more — so a corpus from 119,209 to 131,072 bytes, an 11,864-byte window, read as
    fitting and was refused at pickup with any card at all.

    BUILT BY THE JOB'S OWN CODE, so it is that prompt and not a second estimate of it:
    `build_context` reads the documents and the architecture index under `profile`, `ticket_brief`
    renders them behind each pass's role prompt — under the deployment's prompt budget, as a pass
    does (ADR-0056) — and `_argv_bytes` measures what `stage_prompt` measures. What it leaves out
    is what no diagnostic can read before a ticket exists — the card's words, its plan and the
    knowledge map (`knowledge_map=""` loads none). The note says how much room those have left
    instead of inventing a ticket to fill it. The profile and the
    product's design records are owed by the caller exactly as `inlined_document_bytes` owes
    them."""
    from beeverforge.adapters.agent.base import _argv_bytes, ticket_brief
    from beeverforge.adapters.agent.roles import role_prompt

    context = build_context(manifest, Path(repo_path), _BLANK_CARD, knowledge_map="",
                            profile=profile, records=records)
    brief = ticket_brief(context)
    return max(_argv_bytes(f"{role_prompt(role)}\n\n{brief}")
               for role in _PASSES_THAT_INLINE_THE_DOCUMENTS)


def inlined_document_overflow(total: int, *, prompt_bytes: int, stages_input: bool,
                              harness: str) -> str:
    """The note for a deployment whose prompt travels ON THE COMMAND LINE — a box with no staging
    channel, or a harness that cannot read a staged prompt. `""` for every other deployment: a
    staging box with a stdin-capable harness is unaffected and must not be told it has a problem
    (#7).

    `total` is the documents' own bytes, the report's sum; `prompt_bytes` is `prompt_floor_bytes`,
    the documents behind the role's instructions and the brief, quoted, for a blank card. The line
    is `ARGV_PROMPT_CEILING`, the one `stage_prompt` refuses at — not the raw limit the documents
    alone were measured against, under which a project read as fitting and was refused at pickup
    (#418). Past it, EVERY pass would refuse the prompt whatever the card says. Within it, the
    note says how close the floor comes, as a percentage, and how many bytes the card, its plan
    and the knowledge map have left between them: those are unknown before a ticket exists, so
    the operator is given the number to judge them by rather than a guess at them.

    A NOTE, NEVER A REFUSAL. #360 already refuses an undeliverable prompt BY NAME at the moment a
    pass would start; this only makes the size knowable BEFORE then, from the manifest and the
    checkout alone. The prompt budget (ADR-0056) is a different line: it bounds what a pass costs,
    and `prompt_bytes` is already measured under it.
    """
    from beeverforge.adapters.agent.base import (
        ARGV_PROMPT_CEILING,
        HARNESSES_WITHOUT_STAGED_PROMPT,
        MAX_ARG_STRLEN,
    )

    reads_staged = harness not in HARNESSES_WITHOUT_STAGED_PROMPT
    if stages_input and reads_staged:
        return ""
    cannot = ", ".join(f"`{h}`" for h in sorted(HARNESSES_WITHOUT_STAGED_PROMPT))
    why = ("this box offers no staging channel" if not stages_input
           else f"the {harness!r} harness cannot read a staged prompt")
    measured = (f"the declared documents inline {total:,} bytes, and behind the role's "
                f"instructions and the brief a pass's prompt is {prompt_bytes:,} bytes once quoted "
                f"before a card is written")
    limit = (f"the {ARGV_PROMPT_CEILING:,} bytes one argument can carry here (Linux's "
             f"{MAX_ARG_STRLEN:,}-byte per-argument limit, `MAX_ARG_STRLEN`, less the rest of the "
             f"command)")
    unaffected = (f"A box that stages input off argv (the worktree and container boxes do) with a "
                  f"harness whose CLI can read it there is unaffected; {cannot}-based harnesses "
                  f"cannot read a staged prompt. This is the size before a ticket spends "
                  f"anything, under the prompt budget the line above names.")
    if prompt_bytes > ARGV_PROMPT_CEILING:
        return (f"{measured} — past {limit}, and {why}, so EVERY pass would refuse the prompt BY "
                f"NAME, whatever the card says. {unaffected}")
    left = ARGV_PROMPT_CEILING - prompt_bytes
    return (f"{why}, so every prompt rides the command line: {measured} — "
            f"{prompt_bytes * 100 // ARGV_PROMPT_CEILING}% of {limit}. The card, its plan and the "
            f"knowledge map share the {left:,} bytes left; a pass whose prompt goes past them "
            f"refuses it BY NAME. {unaffected}")
