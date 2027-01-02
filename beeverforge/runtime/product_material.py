"""The product's material in the builder's reach, read only, beside the code.

(#1019 as amended)

WHAT HAPPENED (several cards of one product, over three days). Cards whose work is a design
document, an analysis or a mapping ended "the agent finished its pass and changed nothing", again
and again. Every card the product owner writes says where it comes from — `Executes **REQ-0011** in
<context repository> — requirements/0011-….md @ <commit>` — and the material it relies on (the
requirement, the rule definitions, the questionnaire, earlier decisions) lives in the product's
context repository. The builder's workspace held only the code repository: the context repository
was fetched for the knowledge gate (`JobRunner._okf_home`) and never given to the builder. So a
card that depended on its requirement's detail could not be done, and nothing said why.

THE RULE. When a project names a context repository (`product.docs_repo`), every builder run gets
it beside the code:

  * THE HEAD of the branch the registry names, as the run starts: a document filed after the card
    was written is there. THE REQUIREMENT the card executes is read at the commit its Source section
    pins (`card_source`), the authority for the card. A pin the repository does not hold is said,
    and the requirement read at the head.
  * THROUGH THE REPOSITORY CACHE, under the key the product module reads it with
    (`product.loader.DOCS_CACHE_SUFFIX`), with the runtime credential `clone_url_for` settles — the
    same resolution `_okf_home` makes. The cache's own bounds and logs apply to the checkout.
  * EXPORTED, NOT CHECKED OUT: `git archive` of that commit into a directory of its own, so it
    carries no `.git` (no credential, no history, nothing a `git add` could take) and lies OUTSIDE
    the code repository's tree: nothing of it is committed or pushed.
  * BOUNDED: a file past `FILE_MAX_BYTES`, the files past `FILES_MAX` and whatever would pass
    `TOTAL_MAX_BYTES` are left out, counted and named, never silently.
  * READ ONLY: files 0o440 and directories 0o550, and a box that opens it opens it read only
    (a container mounts it `:ro`). On the worktree box the bits bound the accident, not the
    adversary — the box is the host and the owner may chmod — exactly as the toolbox's `:ro` does.
  * UNDER THE WORK DIRECTORY (`BEEVERFORGE_WORK_DIR`) when the deployment names one, for the reason
    the container box makes its clone there: a path the worker creates must mean the same thing to
    the daemon that mounts it.

ONLY THE KNOWLEDGE OF THE CODE THAT MATCHES IT (#1460). The context repository holds a machine's
descriptions of every source's code (`.okf/`), and a description that no longer matches the code
is worse than none: the builder opens it and believes it. So before the folder is sealed, the
card's own source's descriptions are checked against the code this run works on and what no longer
matches is removed from the lent copy, and every other source's descriptions, whose code this run
does not have, are left out (`knowledge/reader_view.py`, the function every reader uses). The
brief says it, one line per source, never cut (`ProductMaterial.knowledge`). A rehearsal, which is
lent no code, is lent none of them.

A context repository that cannot be read is said in the run's log (`BEEVERFORGE_PRODUCT_MATERIAL_
UNREAD`) and in the brief ("the product's documents could not be read this run"), never silently.

READINESS ASKS THE SAME TREE THE RUN IS LENT (`reach_for`): material a card cites that lives in
the context repository AT THE COMMIT ITS RUN WOULD BE LENT (`lent_commit`: the head as the run
starts — the pin fixes the requirement, not the library, K5) is within the builder's reach, so the
start check no longer refuses it, a document filed after the card was written included.
`requirement_digest` is the requirement's text as that run would be handed it, as a short hash:
what a start door compares to tell a card whose requirement was revised from one that would be
started again unchanged (`runtime/endings.py`).
"""

from __future__ import annotations

import hashlib
import logging
import os
import posixpath
import re
import shutil
import stat
import subprocess
import tarfile
import tempfile
import unicodedata
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from beeverforge import gitpin
from beeverforge.observability import limits
from beeverforge.util.bounded import BoundedDict

log = logging.getLogger("beeverforge.product_material")

#: The most of the requirement's text the brief carries inline WHERE NO BUDGET BOUNDS THE PASS, in
#: characters (`BEEVERFORGE_PROMPT_BUDGET=off`, or one that could not be read), and the length
#: up to which it is carried whatever the rest of the brief weighs. Past it, a requirement is
#: quoted whole while the brief stays within the prompt's one budget (`requirement_long`,
#: `adapters/agent/base.py::with_the_requirement_that_fits`); above the budget the brief names
#: the file instead.
REQUIREMENT_INLINE_MAX = 12_000
#: The bounds of what is lent. A context repository is documents — requirements, decisions, a
#: spreadsheet or a PDF a person gave — and a file past this is a recording or an archive nobody
#: wrote for the builder.
FILE_MAX_BYTES = 16 * 1024 * 1024
TOTAL_MAX_BYTES = 256 * 1024 * 1024
FILES_MAX = 20_000
#: WHAT IS NEVER LENT: what people SAID. A context repository keeps, beside the product's documents,
#: the conversations people had with the product owner role — each person's own and the room's —
#: and their distillations. Those are held in confidence (the role knows them and never quotes
#: them): a builder that could open them could put one person's private words in a pull request.
#: The top folders of that partition, by the names the product's store writes them under.
NOT_LENT = ("conversations", ".distilled")


def lendable(path: str) -> bool:
    """Whether `path` (repository-relative) is the product's material and not people's words —
    asked of the path as it RESOLVES: `requirements/../conversations/x.md` is a conversation's."""
    clean = posixpath.normpath(str(path or "").replace("\\", "/").strip() or ".").lstrip("/")
    return clean.split("/")[0].casefold() not in NOT_LENT


def _readable(path: str) -> str:
    """`path` as the repository spells it, or `""` for one nothing here reads: empty, outside the
    tree, or what people said (`lendable`)."""
    clean = posixpath.normpath(str(path or "").replace("\\", "/").strip() or ".").lstrip("/")
    return "" if clean in ("", ".") or clean.split("/")[0] == ".." or not lendable(clean) else clean


#: How many of the files left out are named (the rest are counted).
LEFT_OUT_NAMED = 5
#: The bound of each git call this makes.
_GIT_TIMEOUT = 300
#: Every directory this lends starts with this — the claim `give_back` checks before it deletes.
PREFIX = "beeverforge-product-"
#: The modes of what is lent: readable by its owner and group (a daemon of another uid that shares
#: the work directory reads it through the group, as the container box's clone is shared), never
#: writable, never "other".
_FILE_MODE = 0o440
_DIR_MODE = 0o550


# ── the card's Source section ──────────────────────────────────────────────────────────────────

#: `authoring.issue_body`'s Source line, read back: `Executes **REQ-0011** in [repo](url) —
#: `requirements/0011-x.md` @ `abc123def456`.` (or `in `repo``, and with no pin).
_SOURCE = re.compile(
    r"Executes \*\*(?:REQ-0*(?P<n>\d+)|a requirement)\*\* in "
    r"(?:\[(?P<linked>[^\]\n]+)\]\([^\s)]*\)|`(?P<plain>[^`\n]+)`) — "
    r"`(?P<path>[^`\n]+)`(?: @ `(?P<commit>[0-9a-fA-F]{4,64})`)?")


@dataclass(frozen=True)
class CardSource:
    """Where a card says it comes from: the requirement it executes, the context repository, the
    requirement's path there and the commit it was read at ("" when the card pins none)."""

    requirement: int | None
    docs_repo: str
    path: str
    commit: str = ""


def card_source(raw: str) -> CardSource | None:
    """The Source section of a card's body (`authoring.issue_body` writes it), or None for a card
    that cites no requirement — a card written by hand, or a person's own request."""
    # THE LAST ONE: the Source section closes the card, and a line quoted from another card above it
    # is that card's source, not this one's
    found = next(reversed(list(_SOURCE.finditer(raw or ""))), None)
    if found is None:
        return None
    number = found.group("n")
    return CardSource(requirement=int(number) if number else None,
                      docs_repo=(found.group("linked") or found.group("plain") or "").strip(),
                      path=found.group("path").strip().lstrip("/"),
                      commit=(found.group("commit") or "").lower())


# ── what is lent ───────────────────────────────────────────────────────────────────────────────

@dataclass
class ProductMaterial:
    """What one run was lent of the product's context repository — or why nothing was."""

    docs_repo: str
    #: the read-only export on the host; None when the repository could not be read
    host_dir: Path | None = None
    #: the commit lent
    commit: str = ""
    #: the commit the card pins, as it pins it ("" for none)
    pinned: str = ""
    #: whether the requirement was read at the commit the card pins (the tree lent is the head)
    at_the_pin: bool = False
    #: one sentence about what was lent instead of what the card asked for ("" when nothing)
    note: str = ""
    #: why nothing was lent ("" when it was)
    unread: str = ""
    #: WHY THE CONTEXT REPOSITORY ITSELF COULD NOT BE READ — `""` when it was. Apart from `unread`,
    #: which a box that cannot open what was read sets too: with the repository unread, where the
    #: product keeps its design records is UNKNOWN, and `records_dir` "" does not mean "none"
    repository_unread: str = ""
    #: whether that is the BOX's — it has no way to open a directory read only beside the code —
    #: and not the repository's: a capability this deployment lacks, not something broken today
    cannot_lend: bool = False
    #: the requirement the card executes (`REQ-0011`), its path in the repository, whether that
    #: file is there, its text when it fits `REQUIREMENT_INLINE_MAX`, and its whole length
    requirement: str = ""
    requirement_path: str = ""
    requirement_found: bool = False
    requirement_text: str = ""
    requirement_chars: int = 0
    #: a requirement longer than `REQUIREMENT_INLINE_MAX` that the prompt's budget could hold: the
    #: brief quotes it whole when the rest of the brief leaves room, and names the file when not
    requirement_long: str = ""
    #: the files the bounds left out: the first `LEFT_OUT_NAMED`, and how many in all
    left_out: list[str] = field(default_factory=list)
    left_out_count: int = 0
    #: where the box opens it, set by the runner once the box answered ("" until then)
    in_box: str = ""
    #: THE PIN FIXES THE REQUIREMENT, NOT THE LIBRARY: whether the requirement's file in the
    #: lent tree (the head) differs from the requirement at the card's pin — the authority — and,
    #: when its text is too long to inline, where the pinned copy is lent beside the tree
    requirement_moved: bool = False
    requirement_at_the_pin: str = ""
    #: WHERE THE PRODUCT KEEPS ITS DESIGN RECORDS in what was lent: the folder its
    #: `product.yaml` declares, when it is in the tree; `""` when the product keeps none there
    records_dir: str = ""
    #: WHAT WAS LEFT OUT OF ITS KNOWLEDGE OF THE CODE, one line per source, said whole (#1460)
    knowledge: list[str] = field(default_factory=list)
    #: the product's review rubric as the commit lent holds it (ADR-0071), None when it has none;
    #: `rubric_problem` says why the one it has cannot be used; `rubric_unread` why nobody could
    #: tell whether it has one
    rubric_text: str | None = None
    rubric_problem: str = ""
    rubric_unread: str = ""
    #: what a search of the product matched with the card among these files
    #: (`product_found.found_for`, set by the runner), or None
    found: object | None = None

    def for_the_brief(self):
        """What the brief is handed (`AgentContext.product`): the box's path, never the host's."""
        from beeverforge.adapters.agent.base import ProductInReach

        readable = bool(self.in_box) and self.host_dir is not None and not self.unread
        return ProductInReach(
            repo=self.docs_repo, root=self.in_box if readable else "", commit=self.commit,
            at_the_pin=self.at_the_pin, note=self.note,
            unread=("" if readable else self.unread or "this job's box could not open them"),
            requirement=self.requirement, requirement_path=self.requirement_path,
            requirement_found=self.requirement_found, requirement_text=self.requirement_text,
            requirement_long=self.requirement_long, requirement_chars=self.requirement_chars,
            left_out=list(self.left_out),
            left_out_count=self.left_out_count, requirement_pinned=self.pinned,
            requirement_moved=self.requirement_moved,
            requirement_at_the_pin=self.requirement_at_the_pin, knowledge=list(self.knowledge),
            found=(self.found.model_copy(update={"root": self.in_box})
                   if readable and self.found is not None else None))


def a_file_of(material: ProductMaterial | None) -> str:
    """ONE FILE OF WHAT WAS LENT, relative to its root — the requirement the card executes when it
    is there, else the first in name order — for whoever must find out whether a box can OPEN
    what it was lent (`JobRunner._the_box_opens_the_product`). `""` when nothing was exported."""
    if material is None or material.host_dir is None:
        return ""
    if material.requirement_found and material.requirement_path:
        return material.requirement_path
    top = Path(material.host_dir)
    for folder, dirs, files in os.walk(top):
        dirs.sort()
        for name in sorted(files):
            return (Path(folder) / name).relative_to(top).as_posix()
    return ""


def docs_repo_of(project) -> str:
    """The project's context repository, or `""` when it names none (or switched the product
    module off, its incident switch: an operator who turned it off asked for no I/O on it)."""
    cfg = getattr(project, "product", None)
    if cfg is None or not getattr(cfg, "enabled", True):
        return ""
    return str(getattr(cfg, "docs_repo", "") or "").strip()


def _same_repository(a: str, b: str) -> bool:
    def key(name: str) -> str:
        text = re.sub(r"^[a-z][a-z0-9+.-]*://[^/]+/", "", (name or "").strip().lower())
        return text.removesuffix(".git").strip("/")
    return bool(key(a)) and key(a) == key(b)


def _served(project, cache=None) -> tuple[Path | None, str]:
    """The worker's served checkout of the context repository, or `(None, why)`."""
    from beeverforge.adapters.forge.registry import clone_url_for
    from beeverforge.credentials import deployment_forge_token, forge_token_for
    from beeverforge.product.loader import DOCS_CACHE_SUFFIX
    from beeverforge.runtime.repo_cache import RepoCache

    docs = docs_repo_of(project)
    cfg = project.product
    try:
        token = forge_token_for(project) or deployment_forge_token(project) or ""
        path = (cache or RepoCache()).sync(f"{project.name}{DOCS_CACHE_SUFFIX}",
                                           clone_url_for(project, docs, token=token),
                                           cfg.declared_docs_branch)
    except Exception as exc:  # noqa: BLE001 — said by the caller, in the log and in the brief
        return None, f"the context repository `{docs}` could not be checked out ({str(exc)[:160]})"
    if path is None:
        return None, (f"the context repository `{docs}` could not be checked out (the worker's "
                      f"log says why, under BEEVERFORGE_CACHE)")
    return Path(path), ""


def _git(served: Path, *args: str) -> tuple[int, str]:
    done = subprocess.run(["git", *gitpin.HOOKLESS, "-C", str(served), *args],
                          capture_output=True, text=True, timeout=_GIT_TIMEOUT, check=False,
                          env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    return done.returncode, (done.stdout or "") + (done.stderr or "")


def _commit_of(served: Path, rev: str) -> str:
    """The full commit `rev` names in `served`, or `""` when it names none there."""
    rc, out = _git(served, "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}")
    found = out.strip().splitlines()[0] if rc == 0 and out.strip() else ""
    return found if re.fullmatch(r"[0-9a-f]{40,64}", found) else ""


def _pinned_here(source: CardSource | None, docs: str) -> str:
    """The commit `source` pins IN THIS PROJECT'S context repository, `""` when it pins none or
    cites another repository."""
    if source is None or not source.commit or not _same_repository(source.docs_repo, docs):
        return ""
    return source.commit


def _requirement_commit(served: Path, pinned: str) -> tuple[str, bool]:
    """`(commit, at the pin)` — the commit the card's REQUIREMENT is read at: the one the card pins
    when the repository holds it, else its head. `("", False)` when the checkout has no commit at
    all. What `requirement_digest` reads and what the brief carries as the authority.

    THE PIN FIXES THE REQUIREMENT, NOT THE LIBRARY: the tree a run
    is lent is the head (`_tree_to_lend`) — a document filed after the card was written is there."""
    commit = _commit_of(served, pinned) if pinned else ""
    if commit:
        return commit, True
    return _commit_of(served, "HEAD"), False


def _tree_to_lend(served: Path) -> str:
    """The commit whose tree a run is lent: the head, as the run starts. `""` for a checkout with
    no commit. THE ONE RESOLUTION of the tree: what `lend` exports and what `reach_for` lists."""
    return _commit_of(served, "HEAD")


def lent_commit(project, ticket, *, cache=None) -> str:
    """The commit of the context repository a run of `ticket` would be lent — the head — or `""`
    when the project names no context repository or it cannot be read (said in the log)."""
    docs = docs_repo_of(project)
    if not docs:
        return ""
    served, why = _served(project, cache)
    if served is None:
        log.warning("BEEVERFORGE_PRODUCT_MATERIAL_UNREAD project=%s card=%s — %s",
                    getattr(project, "name", "?"), getattr(ticket, "id", "?"), why)
        return ""
    return _tree_to_lend(served)


def _lending_root() -> Path | None:
    """Where a lent directory is made: the work directory a box can mount from, else the system's
    temporary directory. Read at call time, like the container box reads it."""
    work = (os.environ.get("BEEVERFORGE_WORK_DIR") or "").strip()
    if not work:
        return None
    Path(work).mkdir(parents=True, exist_ok=True)
    return Path(work)


def _inside(root: Path, name: str) -> Path | None:
    """`root / name` when it stays inside `root`, else None — an archive's names are data."""
    target = (root / name).resolve()
    try:
        target.relative_to(root.resolve())
    except ValueError:
        return None
    return target


def _export(served: Path, commit: str, dest: Path) -> tuple[list[str], int]:
    """`commit`'s tree written under `dest` — regular files and folders only — within the bounds.
    Returns the first `LEFT_OUT_NAMED` paths left out and how many were. Raises on a git that
    could not archive."""
    left: list[str] = []
    count = total = kept = 0
    with tempfile.TemporaryFile() as said:
        proc = subprocess.Popen(["git", *gitpin.HOOKLESS, "-C", str(served), "archive",
                                 "--format=tar", commit], stdout=subprocess.PIPE, stderr=said,
                                env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
        try:
            with tarfile.open(fileobj=proc.stdout, mode="r|") as tar:
                for member in tar:
                    target = _inside(dest, member.name)
                    if target is None or not lendable(member.name):
                        continue
                    if member.isdir():
                        target.mkdir(parents=True, exist_ok=True)
                        continue
                    if (not member.isfile() or member.size > FILE_MAX_BYTES or kept >= FILES_MAX
                            or total + member.size > TOTAL_MAX_BYTES):
                        count += 1
                        if len(left) < LEFT_OUT_NAMED:
                            left.append(member.name)
                        continue
                    source = tar.extractfile(member)
                    if source is None:
                        continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with open(target, "wb") as out:
                        shutil.copyfileobj(source, out)
                    kept += 1
                    total += member.size
        finally:
            if proc.stdout is not None:
                proc.stdout.close()
            rc = proc.wait(timeout=_GIT_TIMEOUT)
        if rc != 0:
            said.seek(0)
            raise RuntimeError(f"git archive exited {rc}: "
                               f"{said.read().decode('utf-8', 'replace').strip()[:200]}")
    return left, count


def _seal(root: Path) -> None:
    """Every file under `root` readable and not writable, every folder enterable and not writable
    — `root` included, so nothing can be added beside what was lent."""
    for top, dirs, files in os.walk(root, topdown=False):
        for name in files:
            os.chmod(Path(top) / name, _FILE_MODE)
        for name in dirs:
            os.chmod(Path(top) / name, _DIR_MODE)
    os.chmod(root, _DIR_MODE)


def _unseal(root: Path) -> None:
    os.chmod(root, stat.S_IRWXU)
    for top, dirs, files in os.walk(root):
        for name, mode in (*((n, stat.S_IRWXU) for n in dirs),
                           *((n, stat.S_IRUSR | stat.S_IWUSR) for n in files)):
            # A LINK IS LEFT AS IT IS: a chmod follows it, to a file this module never lent
            if not os.path.islink(Path(top) / name):
                os.chmod(Path(top) / name, mode)


def _requirement_folders(root: Path, path: str) -> tuple[str, ...]:
    """The folders of the repository at `root` a requirement is looked for in by its number: the one
    its `product.yaml` declares, and the one the card's own path names. NEVER THE WHOLE TREE: design
    records and decisions are numbered the same way, and one must not be read as a requirement."""
    from beeverforge.contracts.product import ProductDocs
    from beeverforge.product.loader import _read_docs_manifest

    docs, _unread = _read_docs_manifest(Path(root))
    declared = docs.requirements_dir if docs is not None else (
        ProductDocs.model_fields["requirements_dir"].default)
    named = posixpath.dirname(_readable(path))
    return tuple(f for f in dict.fromkeys((_readable(declared), named)) if f)


def _read_requirement(material: ProductMaterial, root: Path, number: int | None) -> None:
    """The requirement the card executes, read from what was lent: the path the card names, else
    the one file numbered as it is (`NNNN-*.md`) where requirements live
    (`_requirement_folders`)."""
    rel = material.requirement_path
    target = _inside(root, rel) if rel else None
    if (target is None or not target.is_file()) and number is not None:
        # THE SAME GUARD AS THE NAMED PATH: a file the tree links to outside itself is not read
        numbered = sorted({p for folder in _requirement_folders(root, rel)
                           for p in (root / folder).rglob(f"{number:04d}-*.md")
                           if p.is_file() and _inside(root, p.relative_to(root).as_posix())})
        if numbered:
            target = numbered[0]
            rel = target.relative_to(root).as_posix()
    if target is None or not target.is_file():
        return
    text = target.read_text(encoding="utf-8", errors="replace")
    material.requirement_path = rel
    material.requirement_found = True
    material.requirement_chars = len(text)
    material.requirement_text, material.requirement_long = _inline_or_long(text)


def _inline_or_long(text: str) -> tuple[str, str]:
    """`(inline, long)`: the text up to `REQUIREMENT_INLINE_MAX` is carried inline; a longer one is
    kept as `long` when the prompt's budget could hold it at all (it is still the brief's to
    decide, with the rest of the prompt counted), and is named by its path when not. A budget that
    is off or could not be read bounds nothing, and the old ceiling stands."""
    if len(text) <= REQUIREMENT_INLINE_MAX:
        return text, ""
    try:
        from beeverforge.orchestrator.context import prompt_budget

        budget = prompt_budget()
    except Exception as exc:  # noqa: BLE001 — the ceiling of before stands, and the log says why
        log.warning("BEEVERFORGE_ROOM_UNREAD — the prompt budget could not be read for the "
                    "requirement (%s); its ceiling of before stands", str(exc)[:200])
        return "", ""
    if budget is not None and len(text.encode("utf-8")) <= budget:
        return "", text
    return "", ""


def lend(project, ticket, *, cache=None, for_a_run: bool = True, at: str = "",
         code: Path | None = None, source: str = "") -> ProductMaterial | None:
    """The product's context repository, lent READ ONLY for `ticket`'s run — or None when the
    project names no context repository (nothing to lend, no I/O). A repository that cannot be read
    is a `ProductMaterial` whose `unread` says why, logged as `BEEVERFORGE_PRODUCT_MATERIAL_UNREAD`.

    `for_a_run=False`: lent to a REHEARSAL — the door before the lane, or a replay — which reads
    exactly what a run would and is no run: what it is lent is not kept as what the card's run was
    lent (`record_lent`). A card the door refused had no run, and its record must not say one read
    the documents at that moment. A REVIEW READ AGAIN IS NO RUN EITHER.

    `at`: the commit to lend instead of the head — the one the run that built a change was lent
    (`last_lent`), for a pass that reads that change again (2026-12-13): a document changed since
    would have a true record read as a false one. One the repository no longer holds is said
    (`BEEVERFORGE_PRODUCT_MATERIAL_NOT_THE_RUNS`), and the head lent.

    `code` is the tree the run works on and `source` the repository it is (#1460): that source's
    descriptions are lent as far as they match it (`_only_what_matches`); with no `code`, none is.

    The caller owns the directory and gives it back (`give_back`) when the run ends."""
    docs = docs_repo_of(project)
    if not docs:
        return None
    run_source = source
    card = str(getattr(ticket, "id", "") or "")
    name = str(getattr(project, "name", "") or "?")
    material = ProductMaterial(docs_repo=docs)
    source = card_source(getattr(ticket, "raw", "") or "")
    if source is not None:
        material.requirement = (f"REQ-{source.requirement:04d}" if source.requirement is not None
                                else "")
        material.requirement_path = source.path
        if source.commit and _same_repository(source.docs_repo, docs):
            material.pinned = source.commit
        elif source.commit:
            material.note = (f"the card cites `{source.docs_repo}`, not this project's context "
                             f"repository, so the commit it pins is not the one lent")
    served, why = _served(project, cache)
    if served is None:
        material.rubric_unread = why
        return _unread(material, name, card, why)
    commit, dest, rubric_asked = "", None, False
    try:
        commit = _tree_to_lend(served)
        if at and (the_runs := _commit_of(served, at)):
            commit = the_runs
        elif at:
            material.note = (f"the run that built this change was lent `{at[:12]}`, which the "
                             f"context repository does not hold any more, so its head is lent "
                             f"instead")
            log.warning("BEEVERFORGE_PRODUCT_MATERIAL_NOT_THE_RUNS project=%s card=%s — %s", name,
                        card, material.note)
        at_the_pin, material.at_the_pin = _requirement_commit(served, material.pinned)
        if material.pinned and not material.at_the_pin:
            material.note = (f"the card pins `{material.pinned}`, which the context repository "
                             f"does not hold, so its requirement was read at the head instead")
            log.warning("BEEVERFORGE_PRODUCT_MATERIAL_UNPINNED project=%s card=%s — %s", name, card,
                        material.note)
        if not commit:
            material.rubric_unread = f"the checkout of `{docs}` has no commit to lend"
            return _unread(material, name, card, material.rubric_unread)
        material.commit = commit
        (material.rubric_text, material.rubric_problem,
         material.rubric_unread) = _rubric_at(served, commit)
        rubric_asked = True
        dest = Path(tempfile.mkdtemp(prefix=PREFIX, dir=_lending_root()))
        material.left_out, material.left_out_count = _export(served, commit, dest)
        material.records_dir = records_dir_in(dest, project=name)
        _read_requirement(material, dest, source.requirement if source else None)
        if material.at_the_pin and at_the_pin != commit:
            _the_requirement_at_the_pin(material, served, at_the_pin, dest, source.path)
        material.knowledge = _only_what_matches(dest, code=code, source=run_source)
        _seal(dest)
    except Exception as exc:  # noqa: BLE001 — whatever it was, the run is told, and nothing is left
        if dest is not None:
            _remove(dest)
        why = (f"`{docs}` could not be exported at {commit[:12] or 'its head'} "
               f"({str(exc)[:160]})")
        if not rubric_asked:    # "it has none" is an answer nobody gave
            material.rubric_unread = why
        return _unread(material, name, card, why)
    material.host_dir = dest
    if material.left_out_count:
        log.warning("BEEVERFORGE_PRODUCT_MATERIAL_BOUNDED project=%s card=%s — %d file(s) of %s "
                    "were left out by the bounds (%s)", name, card, material.left_out_count,
                    docs, ", ".join(material.left_out))
    log.info("BEEVERFORGE_PRODUCT_MATERIAL_LENT project=%s card=%s repo=%s commit=%s pinned=%s "
             "requirement=%s moved=%s at %s", name, card, docs, commit[:12], material.at_the_pin,
             material.requirement_path or "-", material.requirement_moved, dest)
    # WHAT THIS RUN WAS LENT, AND WHEN, kept where the role's view of the card reads it —
    # a run's lending only: a rehearsal is lent the same and is no run
    if for_a_run:
        record_lent(project, card, commit=commit, pinned=material.pinned,
                    requirement=material.requirement)
    return material


def _only_what_matches(root: Path, *, code: Path | None, source: str) -> list[str]:
    """Leave in the lent tree at `root` only the descriptions of the code a builder may read: the
    run's own source's, checked against `code`, as far as they match it; the flows across
    services, checked part by part against it; no other source's, whose code this run does not
    have. One line per source for what was left out."""
    from beeverforge.knowledge.check import check_across, check_concepts
    from beeverforge.knowledge.flows import FLOWS_DIRNAME
    from beeverforge.knowledge.pipeline import OKF_DIRNAME, OKF_REPOS_DIRNAME
    from beeverforge.knowledge.reader_view import reader_view
    from beeverforge.product.sources import bundle_home

    okf = root / OKF_DIRNAME
    repos = okf / OKF_REPOS_DIRNAME
    own = bundle_home(root, source) if source and code is not None else None
    lines: list[str] = []
    for bundle in sorted(p for p in repos.iterdir() if p.is_dir()) if repos.is_dir() else []:
        checked = own is not None and bundle == own and code is not None
        report = check_concepts(bundle, Path(code)) if checked else None
        name = source if checked else bundle.name.replace("--", "/")
        lines.append(reader_view(bundle, report, source=name).line())
    flows = okf / FLOWS_DIRNAME
    if flows.is_dir():
        mounted = {source: Path(code)} if source and code is not None else {}
        lines.append(reader_view(flows, check_across(flows, mounted),
                                 source="the flows across services").line())
    return [line for line in lines if line]


#: Where a requirement too long to inline is lent AT THE PIN, beside the tree, when the tree's file
#: has moved on from it — a folder no context repository uses.
AT_THE_PIN = ".beeverforge-at-the-pin"


def _the_requirement_at_the_pin(material: ProductMaterial, served: Path, pinned: str,
                                dest: Path, named: str) -> None:
    """THE REQUIREMENT AS THE CARD PINS IT, the authority: its text replaces the tree's in
    what the brief carries; `requirement_moved` says the tree's file is no longer it; and a text
    too long to inline is written beside the tree (`AT_THE_PIN`) for the builder to open. READ AT
    THE PATH THE CARD NAMES (`named`): a file renamed since is still there at the pin, while the
    tree's file of the same number is at another path. When it is not read at the pin the
    requirement is the tree's (`at_the_pin` false), and the note says which of three it was: a
    path that is never the product's material (`lendable`), a file past the bound of one lent
    file, or a pin that does not hold it."""
    if not _readable(named):
        material.at_the_pin = False
        material.note = (f"the card names `{named}`, which is not the product's material (what "
                         f"people said to the product owner role is never lent), so nothing was "
                         f"read at the commit it pins")
        log.warning("BEEVERFORGE_PRODUCT_MATERIAL_REFUSED repo=%s — %s", material.docs_repo,
                    material.note)
        return
    size = _size_at(served, pinned, named)
    if size is not None and size > FILE_MAX_BYTES:
        material.at_the_pin = False
        material.note = (f"`{named}` at the commit the card pins is {size:,} bytes, past the bound "
                         f"of one lent file, so it was not read there; the requirement is the "
                         f"tree's")
        log.warning("BEEVERFORGE_PRODUCT_MATERIAL_BOUNDED repo=%s — %s", material.docs_repo,
                    material.note)
        return
    text = _text_at(served, pinned, named)
    if text is None:
        material.at_the_pin = False
        material.note = (f"the commit the card pins does not hold `{named}`, so its requirement "
                         f"was read at the head instead")
        log.warning("BEEVERFORGE_PRODUCT_MATERIAL_UNPINNED repo=%s — %s", material.docs_repo,
                    material.note)
        return
    here = _inside(dest, material.requirement_path)
    now = here.read_text(encoding="utf-8", errors="replace") if (
        here is not None and here.is_file()) else ""
    material.requirement_found = True
    material.requirement_chars = len(text)
    material.requirement_text, material.requirement_long = _inline_or_long(text)
    material.requirement_moved = " ".join(text.split()) != " ".join(now.split())
    if material.requirement_moved and not material.requirement_text:
        copy = dest / AT_THE_PIN / _readable(named)
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_text(text, encoding="utf-8")
        material.requirement_at_the_pin = copy.relative_to(dest).as_posix()


# ── the product's design records ──────────────────────────────────────────────────────────

def records_dir_in(root: Path, *, project: str = "?") -> str:
    """The folder of the context repository at `root` its design records live in — the one its
    `product.yaml` declares (`records_folder`), when it is there — or `""` when the product keeps
    none there. A declaration that cannot be used is said in the log, and reads as none."""
    from beeverforge.contracts.product import records_folder
    from beeverforge.product.loader import _read_docs_manifest

    docs, _unread = _read_docs_manifest(Path(root))
    folder, unusable = records_folder(docs)
    if unusable:
        log.warning("BEEVERFORGE_PRODUCT_RECORDS_UNDECLARED project=%s — %s; its design records "
                    "are read where its manifest declares them", project, unusable)
        return ""
    return folder if (Path(root) / folder).is_dir() else ""


def records_dir_of(project, *, cache=None) -> str:
    """`records_dir_in` of `project`'s context repository as a run would be lent it now (its head):
    `""` when the project names no context repository, keeps no records there, or the repository
    cannot be read (said in the log)."""
    docs = docs_repo_of(project)
    if not docs:
        return ""
    served, why = _served(project, cache)
    if served is None:
        log.warning("BEEVERFORGE_PRODUCT_MATERIAL_UNREAD project=%s — %s; what its cards deliver "
                    "is decided without its design records", getattr(project, "name", "?"), why)
        return ""
    return records_dir_in(served, project=getattr(project, "name", "?"))


def lent_records(material: ProductMaterial | None, ticket):
    """THE PRODUCT'S DESIGN RECORDS AS ONE RUN IS LENT THEM (T7): the records the card, the
    requirement it executes or the documents it cites name, whole, and every other one named by
    title and path where the box opens it (`product/records.py`). None when nothing was lent, the
    box cannot open it, or the product keeps no records in its context repository."""
    from beeverforge.product import records

    if (material is None or material.host_dir is None or not material.in_box
            or material.unread or not material.records_dir):
        return None
    root = Path(material.host_dir)
    found, not_read = records.listing(root, material.records_dir)
    texts = records.card_texts(ticket)
    texts.append(material.requirement_text or (records.read_lent(root, material.requirement_path)
                                               if material.requirement_path else ""))
    texts += [records.read_lent(root, rel) for rel in getattr(ticket, "relevant_docs", None) or ()]
    cited, others = records.split(found, texts)
    moved = records.cited_by_former_path(records.card_texts(ticket), [r.path for r in found],
                                         material.records_dir)
    if not_read:
        log.warning("BEEVERFORGE_PRODUCT_RECORDS_BOUNDED card=%s — %d record(s) of %s past the "
                    "first %d were not read", getattr(ticket, "id", "?"), not_read,
                    material.records_dir, records.RECORDS_MAX)
    return records.LentRecords(folder=material.records_dir, open_root=material.in_box,
                               cited=cited, others=others, not_read=not_read, moved=moved)


def records_at_rest(project, *, opened_at: str = "", cache=None):
    """THE PRODUCT'S DESIGN RECORDS FOR A READER THAT RUNS NO CARD — `beeverforge explain`, the
    doctor and the box proof, which build the context of a blank one: every record named where a
    box would open it (`opened_at`, else the repository's name), none cited, so a brief is
    explained and measured with what a run is handed. None when the project names no context
    repository (no I/O), keeps no records there, or it cannot be read (said in the log)."""
    from beeverforge.product import records

    docs = docs_repo_of(project)
    if not docs:
        return None
    name = getattr(project, "name", "?")
    served, why = _served(project, cache)
    if served is None:
        log.warning("BEEVERFORGE_PRODUCT_MATERIAL_UNREAD project=%s — %s; its design records are "
                    "not read here", name, why)
        return None
    folder = records_dir_in(served, project=name)
    if not folder:
        return None
    found, not_read = records.listing(served, folder)
    return records.LentRecords(folder=folder, open_root=opened_at or docs, others=found,
                               not_read=not_read)


def opened_in(material: ProductMaterial | None, run) -> str:
    """Why a box could not OPEN what it was lent — `""` when it could, or nothing was lent. `run`
    runs one command in the box: `(exit code, output)`. ONE FILE IS READ FROM INSIDE, as the agent
    would read it: a box answers a path, and a daemon that does not share this filesystem mounts an
    empty folder there."""
    import shlex

    probe = a_file_of(material)
    if material is None or not material.in_box or not probe:
        return ""
    target = f"{material.in_box.rstrip('/')}/{probe}"
    try:
        rc, out = run(f"head -c 1 {shlex.quote(target)} >/dev/null")
    except Exception as exc:  # noqa: BLE001 — a box that cannot be asked did not open it
        rc, out = 1, str(exc)
    if rc == 0:
        return ""
    return (f"the box could not open what it was lent at `{material.in_box}` (reading `{probe}` "
            f"there: exit {rc}, {' '.join(str(out or '').split())[:160] or 'no output'})")


# ── the documents a review is handed (2026-12-13) ─────────────────────────────────────────────

#: The most characters of one document, and of all of them together, a review's prompt carries.
#: DOCUMENTS THAT FIT TOGETHER ARE SHOWN WHOLE, however long one of them is. Only when they do not,
#: the longest are cut until they do, never under the first bound, and say by how much; past the
#: second bound one is said as not shown. No criterion that needs either is passed
#: (`review/documents.py`).
#: Both are read when a review is handed its documents, from `BEEVERFORGE_REVIEW_DOCUMENT_MAX` (set,
#: it cuts every document there) and `BEEVERFORGE_REVIEW_DOCUMENTS_MAX`; a value that is not a
#: positive whole number is the default.
#: The defaults are what a card that delivers design records needs: a record is often 20,000
#: characters, a card cites five or six, and a bound under their sum left a criterion that needs
#: the last one `unknown` on every attempt.
REVIEW_DOCUMENT_MAX = 40_000
REVIEW_DOCUMENTS_MAX = 240_000


_review_bound = limits.setting


def _each_shown(lengths: list[int], room: int) -> int:
    """How much of each document a review is shown: the most that lets documents of these `lengths`
    share `room`, and never less than `REVIEW_DOCUMENT_MAX` — or what the operator set."""
    declared = _review_bound("BEEVERFORGE_REVIEW_DOCUMENT_MAX", 0)
    if declared:
        return declared
    for at, length in enumerate(waiting := sorted(lengths)):
        share = room // (len(waiting) - at)
        if length > share:
            return max(REVIEW_DOCUMENT_MAX, share)
        room -= length
    return max([REVIEW_DOCUMENT_MAX, *lengths])


def cited_documents(project, ticket, material: ProductMaterial | None, *,
                    code_root: Path | None = None) -> list:
    """THE PRODUCT DOCUMENTS A CARD CITES, WITH THEIR TEXT, for whoever reviews what was built from
    them (`ProductDocument`, in order): the requirement it executes, as the card pins it, the
    documents it lists (`relevant_docs`), the ones its criteria say they need, and then THE ONES ITS
    OWN WORDS NAME (`_named_in_words`) — a card is a person's text, and one opened from a
    conversation named its source in its objective and its criterion and declared nothing: the start
    check and the builder found it, and the review was handed none (2026-12-14). `[]` when the
    project has no context repository or the card cites none.

    A DESIGN RECORD CITED BY THE PATH IT HAD BEFORE IT MOVED IS THE RECORD WHERE IT IS NOW
    (`records.moved_to`), whatever word it was cited with: read as a file that is in no repository,
    the criterion that needs it was never passed.

    READ BY THE PLATFORM FROM WHAT WAS LENT, never by the reviewer from a path: a review that was
    told where a document is and did not open it answers as if it had. One that could not be read —
    nothing was lent, it is not there, no reader here opens its format, the bound was reached — is
    there with why. A path that is a file of the code repository (`code_root`) is no product
    document: the reviewer stands in that checkout."""
    from beeverforge.adapters.reviewer.base import ProductDocument
    from beeverforge.product.contract import read_reference
    from beeverforge.product.records import moved_to

    if material is None:
        return []
    folder = material.records_dir if material.host_dir is not None else ""
    held = {f"{folder}/{p.relative_to(Path(material.host_dir) / folder).as_posix()}"
            for p in (Path(material.host_dir) / folder).rglob("*") if p.is_file()
            } if folder else set()
    cited: list[str] = [material.requirement_path] if material.requirement_path else []
    cited += [str(d) for d in getattr(ticket, "relevant_docs", None) or ()]
    for criterion in getattr(ticket, "acceptance_criteria", None) or ():
        for written in getattr(criterion, "needs", None) or ():
            found = read_reference(written)
            if found.scheme == "context" or (found.scheme in ("code", "path")
                                             and moved_to(found.target, held, folder)):
                cited.append(found.target)
    cited = [moved_to(p, held, folder) or p for p in cited if p]
    out: list = []
    read: list[tuple[str, str, str]] = []      # (path, text, why it could not be read)
    left = _review_bound("BEEVERFORGE_REVIEW_DOCUMENTS_MAX", REVIEW_DOCUMENTS_MAX)
    declared = dict.fromkeys(p.strip().lstrip("/") for p in cited if p and p.strip())
    for path in dict.fromkeys([*declared, *_named_in_words(ticket, material, code_root)]):
        root = material.host_dir
        here = _inside(Path(root), path) if root is not None else None
        there = here is not None and here.is_file()
        if not there and code_root is not None and (
                (mine := _inside(Path(code_root), path)) is not None and mine.is_file()):
            continue
        if root is None:
            text, why = "", material.unread or "nothing was lent"
        elif path == material.requirement_path and material.requirement_found:
            text, why = _requirement_lent(material), ""
        elif not there or not lendable(path):
            text, why = "", _why_it_is_not_there(material, path)
        else:
            text, why = _text_of_a_document(project, here, path)
        read.append((path, text, why))
    each = _each_shown([len(text) for _path, text, why in read if not why], left)
    name = str(getattr(project, "name", "") or "")
    for path, text, why in read:
        if not why and min(len(text), each) > left:
            why = "it is past what one review is shown of the documents a card cites"
            limits.reached("review.documents", name, shown=0, of=len(text))
        if why:
            out.append(ProductDocument(path=path, unread=why, left_out=len(text),
                                       declared=path in declared))
            continue
        shown = text[:each]
        left -= len(shown)
        if len(shown) < len(text):
            limits.reached("review.document", name, shown=len(shown), of=len(text))
        out.append(ProductDocument(path=path, text=shown, left_out=len(text) - len(shown),
                                   declared=path in declared))
    return out


def _why_it_is_not_there(material: ProductMaterial, path: str) -> str:
    """Why a cited document is not among what was lent: one past what a run is lent is there, and
    read as one nobody wrote."""
    lent = (f"a run is lent files of at most {FILE_MAX_BYTES // (1024 * 1024)} MB, "
            f"{TOTAL_MAX_BYTES // (1024 * 1024)} MB of them in all")
    if path in material.left_out:
        return f"it was not lent: {lent}"
    missing = f"it is not in the product's documents at {material.commit[:12]}"
    if material.left_out_count > len(material.left_out):
        return (f"{missing}, or it is one of the {material.left_out_count} files that were not "
                f"lent: {lent}")
    return missing


def _named_in_words(ticket, material: ProductMaterial, code_root: Path | None) -> list[str]:
    """The product's documents `ticket`'s own words name — its criteria first, then the rest of its
    text, in the order they are written: by the path, or by the file's name when one document alone
    carries it. ASKED OF THE FILES THERE ARE, never read out of the prose by a pattern of a path: a
    file the card asks for, a version number or a route is in no tree. A path that is a file of the
    code repository is that repository's.

    ONE THAT IS NOT THERE is recognised only in the folder the platform itself files what a person
    gave (`authoring.FILED_FOLDER`): nothing else tells a document that is gone, or that nothing
    was lent to look for, from one the card wants written."""
    from beeverforge.product.authoring import FILED_FOLDER

    words = [*(c.text for c in getattr(ticket, "acceptance_criteria", None) or ()),
             *(str(getattr(ticket, at, "") or "") for at in ("title", "objective", "context")),
             *(getattr(ticket, "in_scope", None) or ()), str(getattr(ticket, "raw", "") or "")]
    text = "\n".join(words)
    files = _listing(material.host_dir) if material.host_dir is not None else []
    names = Counter(posixpath.basename(f).casefold() for f in files)
    repo = material.docs_repo.rpartition("/")[2].casefold()
    found: dict[str, int] = {}
    for path in files:
        name = posixpath.basename(path)
        for written in (path, name if "." in name and names[name.casefold()] == 1 else ""):
            at = _written_at(written, text.casefold(), repo) if written else -1
            if at >= 0 and not (code_root is not None and any(
                    (mine := _inside(Path(code_root), p)) is not None and mine.is_file()
                    for p in (path, written))):
                found[path] = at
                break
    for gone in re.finditer(rf"(?<![\w.\-]){re.escape(FILED_FOLDER)}/[\w.\-]*\w", text):
        if not any(f == gone.group() or f.endswith("/" + gone.group()) for f in files):
            found.setdefault(gone.group(), gone.start())
    return sorted(found, key=lambda path: found[path])


def _written_at(name: str, text: str, repo: str) -> int:
    """Where `text` (folded) writes `name` whole, or -1: not as part of a longer word or file name,
    nor as the end of a longer path — unless what is before it is the root (`/x`), or the context
    repository's own name (`repo`)."""
    name, at = name.casefold(), -1
    while (at := text.find(name, at + 1)) >= 0:
        before, after = text[:at], text[at + len(name):]
        if re.match(r"[\w\-]|\.\w", after) or re.search(r"[\w.\-]$", before):
            continue
        if not re.search(r"[\w.\-]/$", before) or (repo and before.endswith(repo + "/")):
            return at
    return -1


def _requirement_lent(material: ProductMaterial) -> str:
    """The requirement's text as this run was handed it: at the card's pin, the authority (K5)."""
    if material.requirement_text or material.host_dir is None:
        return material.requirement_text
    target = _inside(Path(material.host_dir),
                     material.requirement_at_the_pin or material.requirement_path)
    return (target.read_text(encoding="utf-8", errors="replace")
            if target is not None and target.is_file() else "")


def _text_of_a_document(project, target: Path, path: str) -> tuple[str, str]:
    """`(text, "")` of one lent document, by the same rows the product's documents are read with
    (a PDF, a spreadsheet, a Word file) — or `("", why)`. NEVER RAISES."""
    from beeverforge.product.attachments import Attachment, read

    suffix = target.suffix.lower().lstrip(".")
    try:
        data = target.read_bytes()
        if suffix in ("md", "markdown", "txt", "rst", "adoc", "csv", "json", "yaml", "yml"):
            return data.decode("utf-8", errors="replace"), ""
        found = read(project, Attachment(id=hashlib.sha256(data).hexdigest()[:32], name=target.name,
                                         type=suffix or "file", size=len(data)), data)
        if getattr(found, "readable", False) and str(found.text or "").strip():
            return str(found.text), ""
        return "", str(getattr(found, "reason", "") or f"no reader here opens `{target.name}`")
    except Exception as exc:  # noqa: BLE001 — said: the criterion that needs it is not passed
        log.warning("BEEVERFORGE_PRODUCT_DOCUMENT_UNREAD path=%s — it could not be read for the "
                    "review (%s)", path, str(exc)[:160])
        return "", f"it could not be read ({str(exc)[:120]})"


# ── what each run was lent, and when ──────────────────────────────────────────────────────

#: How many cards' last lending one product keeps: the newest, a bound so the file never grows.
LENT_KEPT = 500


def _lent_file(project) -> Path:
    from beeverforge.paths import product_state_dir
    from beeverforge.product.key import product_key

    return product_state_dir(product_key(project)) / "lent.json"


def record_lent(project, card: str, *, commit: str, pinned: str, requirement: str) -> bool:
    """Keep what `card`'s run was lent — the commit of the product's documents and when — where
    the role's view of the card reads it (`last_lent`). False, and said in the log, when it could
    not be kept: the run goes on all the same."""
    import json
    from datetime import UTC, datetime

    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.util.filelock import lock_beside, replace_atomically

    try:
        where = _lent_file(project)
        where.parent.mkdir(parents=True, exist_ok=True)
        with lock_beside(where).held(timeout=10.0):
            try:
                kept = json.loads(where.read_text(encoding="utf-8")) if where.is_file() else {}
            except (OSError, ValueError):
                kept = {}
            cards = kept.get("cards") if isinstance(kept, dict) else None
            cards = dict(cards) if isinstance(cards, dict) else {}
            # BY PROJECT AND CARD: projects that share a product share this file, and each has a #21
            ref = f"{getattr(project, 'name', '') or '?'}/{canonical_ref(card)}"
            cards.pop(ref, None)
            cards[ref] = {"commit": str(commit), "pinned": str(pinned or ""),
                          "requirement": str(requirement or ""),
                          "at": datetime.now(UTC).isoformat(timespec="seconds")}
            for old in list(cards)[:-LENT_KEPT]:
                cards.pop(old)
            replace_atomically(where, json.dumps({"cards": cards}, sort_keys=False))
        return True
    except Exception as exc:  # noqa: BLE001 — the run goes on; what it was lent is not kept
        log.warning("BEEVERFORGE_PRODUCT_MATERIAL_LENT_UNRECORDED project=%s card=%s (%s)",
                    getattr(project, "name", "?"), card, str(exc)[:160])
        return False


def last_lent(project, card: str) -> dict | None:
    """What `card`'s last run was lent — `{commit, pinned, requirement, at}` — or None when none was
    kept (or it cannot be read, said in the log)."""
    import json

    from beeverforge.contracts.refs import canonical_ref

    try:
        where = _lent_file(project)
        if not where.is_file():
            return None
        kept = json.loads(where.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 — not known, said
        log.warning("BEEVERFORGE_PRODUCT_MATERIAL_LENT_UNREAD project=%s (%s)",
                    getattr(project, "name", "?"), str(exc)[:160])
        return None
    ref = f"{getattr(project, 'name', '') or '?'}/{canonical_ref(card)}"
    found = (kept.get("cards") or {}).get(ref) if isinstance(kept, dict) else None
    return dict(found) if isinstance(found, dict) else None


def _unread(material: ProductMaterial, name: str, card: str, why: str) -> ProductMaterial:
    material.unread = why
    # THE REPOSITORY ITSELF WAS NOT READ: where it keeps its records is unknown — never "none"
    material.repository_unread = why
    log.warning("BEEVERFORGE_PRODUCT_MATERIAL_UNREAD project=%s card=%s — %s; the builder runs "
                "without the product's documents, and its brief says so", name, card, why)
    return material


def _remove(path: Path) -> bool:
    """Delete a lent directory — only one named as this module names them. Said when it cannot."""
    if not Path(path).name.startswith(PREFIX):
        log.error("BEEVERFORGE_PRODUCT_MATERIAL_NOT_REMOVED %s — refusing to delete a directory "
                  "this module did not lend", path)
        return False
    try:
        _unseal(Path(path))
    except OSError as exc:
        log.warning("BEEVERFORGE_PRODUCT_MATERIAL_NOT_REMOVED %s could not be made writable to be "
                    "removed (%s)", path, exc)
    shutil.rmtree(path, ignore_errors=True)
    if Path(path).exists():
        log.warning("BEEVERFORGE_PRODUCT_MATERIAL_NOT_REMOVED %s is still on disk — remove it by "
                    "hand", path)
        return False
    return True


def give_back(material: ProductMaterial | None) -> None:
    """Remove what `lend` exported. Idempotent; never raises — it runs in a run's `finally`."""
    if material is None or material.host_dir is None:
        return
    _remove(material.host_dir)
    material.host_dir = None


# ── readiness: what lives in the context repository is within reach ───────────────────────────

_STOPWORDS = frozenset("""
    the a an of in on at by to for and or from with this that these those its it as is are was
    were be been per see same following written described specified defined stated agreed
    documented attached file files document documents doc docs
    o os um uma uns umas de do da dos das no na nos nas em por para com e ou que conforme como
    esta este neste nesta esse essa anexo anexado anexada anexados arquivo arquivos documento
    documentos escrito escrita descrito descrita especificado especificada definido definida
""".split())


def _plain(text: str) -> str:
    folded = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in folded if not unicodedata.combining(c)).lower()


def _tokens(text: str) -> set[str]:
    words = re.split(r"[^0-9a-z]+", _plain(text))
    out = set()
    for word in words:
        if len(word) < 3 or word in _STOPWORDS:
            continue
        out.add(word[:-1] if len(word) > 4 and word.endswith("s") else word)
    return out


_PATHLIKE = re.compile(r"[\w./\-]+/[\w.\-]+|[\w\-]+\.[A-Za-z0-9]{1,5}")


def _listing(root: Path) -> list[str]:
    out: list[str] = []
    for top, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d != ".git"]
        for name in files:
            rel = (Path(top) / name).relative_to(root).as_posix()
            if not lendable(rel):
                continue
            out.append(rel)
            if len(out) >= FILES_MAX:
                return out
    return out


def reach_in(root: Path) -> Callable[[str], bool]:
    """Whether material a card names lives in the product's context repository at `root`: a path
    that is a file there, a requirement (`REQ-0011`) whose numbered file is there, or a named
    document ("the decision package", "the questionnaire") one of whose files carries its words.
    The listing is read once, bounded by `FILES_MAX`."""
    return _reach_over(_listing(Path(root)), records_dir_in(Path(root)))


def _listing_at(served: Path, commit: str) -> list[str] | None:
    """The files of `commit`'s tree in `served`, bounded by `FILES_MAX` — what an export of it
    would hold. None when git could not list it."""
    done = subprocess.run(["git", *gitpin.HOOKLESS, "-C", str(served), "ls-tree", "-r", "-z",
                           "--name-only", commit], capture_output=True, timeout=_GIT_TIMEOUT,
                          check=False, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    if done.returncode != 0:
        return None
    names = [n for n in done.stdout.decode("utf-8", "replace").split("\0") if n and lendable(n)]
    return names[:FILES_MAX]


def _reach_over(files: list[str], records_dir: str = "") -> Callable[[str], bool]:
    """Whether a name is one of `files`. A design record cited by the path it had before it moved
    into `records_dir` is (`records.moved_to`)."""
    from beeverforge.product.records import moved_to

    known = set(files)

    def reach(name: str) -> bool:
        text = " ".join(str(name or "").split()).strip("`'\"“”‘’ ")
        if not text:
            return False
        req = re.search(r"\bREQ-0*(\d+)\b", text, re.IGNORECASE)
        if req:
            prefix = f"{int(req.group(1)):04d}-"
            return any(Path(f).name.startswith(prefix) for f in files)
        if _PATHLIKE.fullmatch(text):
            clean = text.lstrip("./")
            return (clean in known or any(f.endswith("/" + clean) for f in files)
                    or bool(moved_to(clean, known, records_dir)))
        wanted = _tokens(text)
        if not wanted:
            return False
        for f in files:
            own = _tokens(Path(f).stem)
            if wanted <= _tokens(f) or (own and own <= wanted):
                return True
        return False

    return reach


#: The reach of one commit of one checkout, per process: `(checkout, commit)`. A commit's tree
#: never changes, so nothing is ever stale; a BoundedDict, so an evicted entry is listed once more.
#: Small: each entry holds one tree's file names (at most `FILES_MAX`).
_REACH: BoundedDict[tuple[str, str], Callable[[str], bool]] = BoundedDict(16)


def reach_for(project, ticket=None, *, cache=None) -> Callable[[str], bool] | None:
    """THE BUILDER'S REACH INTO THE PRODUCT'S DOCUMENTS, ASKABLE BEFORE ANY RUN: whether material a
    card names lives in `project`'s context repository AT THE COMMIT A RUN OF `ticket` WOULD BE
    LENT (`_tree_to_lend`: the head, whatever the card pins — K5). The same tree `lend` exports,
    so a start check never calls within reach a document the builder would not find, and never
    refuses one filed after the card was written.

    None when the project names no context repository. WHEN IT NAMES ONE AND IT COULD NOT BE READ
    (the forge answering 5xx, an expired token), the answer is "everything is within reach": a
    failure to ASK is not a verdict, so nothing is refused for material nobody could look up, it is
    said in the log, and the run itself says the documents could not be read. One card: `reaches`
    asks many on one checkout."""
    per_card = reaches(project, cache=cache)
    return per_card(ticket) if per_card is not None else None


def reaches(project, *, cache=None) -> Callable[[object], Callable[[str], bool]] | None:
    """`reach_for` for MANY cards on ONE read of the context repository: the repository is
    brought up once, and each card asked is answered from the tree of the commit its run would be
    lent. None as `reach_for` answers it."""
    docs = docs_repo_of(project)
    if not docs:
        return None
    served, why = _served(project, cache)
    if served is None:
        log.warning("BEEVERFORGE_PRODUCT_MATERIAL_UNREAD project=%s — %s; what a card cites of "
                    "the product's documents is not judged this time",
                    getattr(project, "name", "?"), why)
        return lambda _ticket: (lambda _ref: True)

    def of(ticket) -> Callable[[str], bool]:
        # THE TREE THE RUN IS LENT, the head (K5): one listing answers every card
        del ticket
        commit = _tree_to_lend(served)
        if not commit:
            return reach_in(served)
        key = (str(served), commit)
        if key not in _REACH:
            files = _listing_at(served, commit)
            if files is None:
                log.warning("BEEVERFORGE_PRODUCT_MATERIAL_UNREAD project=%s — the tree of %s "
                            "could not be listed; readiness judges what a card cites from the "
                            "checkout as it stands", getattr(project, "name", "?"), commit[:12])
                return reach_in(served)
            _REACH[key] = _reach_over(files, records_dir_in(
                served, project=getattr(project, "name", "?")))
        return _REACH[key]

    return of


def _size_at(served: Path, commit: str, path: str) -> int | None:
    """The size in bytes of the file `path` in `commit`'s tree, or None when it holds no such file
    or it is one that is never lent (`_readable`)."""
    clean = _readable(path)
    if not clean:
        return None
    rc, out = _git(served, "cat-file", "-s", f"{commit}:{clean}")
    first = out.strip().splitlines()[0] if rc == 0 and out.strip() else ""
    return int(first) if first.isdigit() else None


#: The files of one commit of one checkout, per process: `(checkout, commit)` — what `files_for`
#: answers. A commit's tree never changes, so nothing is ever stale; small, as `_REACH` is.
_FILES: BoundedDict[tuple[str, str], list[str]] = BoundedDict(16)


def files_for(project, ticket=None, *, cache=None) -> list[str] | None:
    """THE FILES OF THE PRODUCT'S DOCUMENTS A RUN OF `ticket` WOULD BE LENT, by path — the same
    tree `reach_for` asks (`_tree_to_lend`, the head), listed whole and bounded by `FILES_MAX`.
    What a card names WITHOUT A PATH is looked up here by its name (`contract.supplied`: "the
    supplied LG-07 CSV files"); a file attached to the requirement is filed in this tree.

    None when the project names no context repository, or it could not be read or listed (said
    in the log), or the listing was CUT at `FILES_MAX` (a listing that is not the whole tree cannot
    say a file is not there): a tree nobody could list whole is never "it is not there". One
    listing per commit."""
    docs = docs_repo_of(project)
    if not docs:
        return None
    served, why = _served(project, cache)
    if served is None:
        log.warning("BEEVERFORGE_PRODUCT_MATERIAL_UNREAD project=%s — %s; the material a card "
                    "names without a path is not looked for this time",
                    getattr(project, "name", "?"), why)
        return None
    commit = _tree_to_lend(served)
    if not commit:
        return _whole(_listing(served), project)
    key = (str(served), commit)
    if key not in _FILES:
        files = _listing_at(served, commit)
        if files is None:
            log.warning("BEEVERFORGE_PRODUCT_MATERIAL_UNREAD project=%s — the tree of %s could not "
                        "be listed; the material a card names without a path is not looked for",
                        getattr(project, "name", "?"), commit[:12])
            return None
        _FILES[key] = files
    return _whole(_FILES[key], project)


def _whole(files: list[str], project) -> list[str] | None:
    """`files`, or None when it is as long as the bound: a listing that stopped at `FILES_MAX` may
    not hold what a card names, and "not in the listing" must never mean "not there"."""
    if len(files) >= FILES_MAX:
        log.warning("BEEVERFORGE_PRODUCT_MATERIAL_UNREAD project=%s — the listing of the product's "
                    "documents reached %d files and is not the whole tree; the material a card "
                    "names without a path is not looked for", getattr(project, "name", "?"),
                    FILES_MAX)
        return None
    return files


def _text_at(served: Path, commit: str, path: str) -> str | None:
    """The text of `path` in `commit`'s tree, or None when it holds no such file — or when it is one
    that is never lent, whatever way it is spelled (`_readable`). EVERY READ OF THE REPOSITORY'S
    HISTORY PASSES HERE: a card's text is data, and one that names a conversation's file as its
    source must not put a person's private words in a builder's brief. A folder is no text."""
    clean = _readable(path)
    if not clean:
        return None
    size = _size_at(served, commit, clean)
    if size is None or size > FILE_MAX_BYTES:  # never a blob past the bound of one lent file
        return None
    done = subprocess.run(["git", *gitpin.HOOKLESS, "-C", str(served), "cat-file", "blob",
                           f"{commit}:{clean}"], capture_output=True, timeout=_GIT_TIMEOUT,
                          check=False, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    if done.returncode != 0:
        return None
    return done.stdout.decode("utf-8", "replace")


def _rubric_at(served: Path, commit: str) -> tuple[str | None, str, str]:
    """`(text, problem, unread)` of the product's review rubric at `commit` — all empty when it has
    none; `problem` when the one it has cannot be used; `unread` when git could not say."""
    from beeverforge.review.rubric import MAX_BYTES, OVERRIDE_PATH
    from beeverforge.util import utf8

    rc, out = _git(served, "ls-tree", commit, "--", OVERRIDE_PATH)
    if rc != 0:
        return None, "", f"the context repository could not be listed ({out.strip()[:160]})"
    if not out.strip():
        return None, "", ""
    if out.split()[0] not in ("100644", "100755"):
        return None, f"`{OVERRIDE_PATH}` is not a regular file", ""
    size = _size_at(served, commit, OVERRIDE_PATH)
    if size is None or size > MAX_BYTES:
        return None, f"`{OVERRIDE_PATH}` is over {MAX_BYTES} bytes or could not be read", ""
    done = subprocess.run(["git", *gitpin.HOOKLESS, "-C", str(served), "cat-file", "blob",
                           f"{commit}:{OVERRIDE_PATH}"], capture_output=True,
                          timeout=_GIT_TIMEOUT, check=False,
                          env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    if done.returncode != 0:
        return None, f"`{OVERRIDE_PATH}` could not be read", ""
    text, why = utf8.decode(done.stdout, OVERRIDE_PATH)
    return text, why, ""


def _requirement_at(served: Path, commit: str, source: CardSource) -> str | None:
    """The text of the requirement `source` names at `commit` — the file its Source section names,
    else the one numbered as the requirement is — or None when the tree holds neither."""
    text = _text_at(served, commit, source.path) if source.path else None
    if text is None and source.requirement is not None:
        prefix = f"{source.requirement:04d}-"
        numbered = sorted(f for f in _listing_at(served, commit) or []
                          if Path(f).name.startswith(prefix) and f.endswith(".md"))
        text = _text_at(served, commit, numbered[0]) if numbered else None
    return text


def requirement_text(project, ticket, *, cache=None) -> str | None:
    """THE REQUIREMENT `ticket` EXECUTES, AS ITS RUN WOULD BE HANDED IT — the text at the commit
    the card pins, else the head: the authority the brief carries (`_requirement_commit`),
    whatever tree the run is lent (ready-before-the-lane: what the contract's `requirement:`
    references resolve in). `""` when the card executes a requirement the repository does not
    hold there;
    None when there is nothing to read — the project names no context repository, the card cites
    no requirement, or the repository could not be read (said in the log)."""
    docs = docs_repo_of(project)
    source = card_source(getattr(ticket, "raw", "") or "")
    if not docs or source is None:
        return None
    served, why = _served(project, cache)
    if served is None:
        log.warning("BEEVERFORGE_PRODUCT_MATERIAL_UNREAD project=%s card=%s — %s",
                    getattr(project, "name", "?"), getattr(ticket, "id", "?"), why)
        return None
    commit, _at_the_pin = _requirement_commit(served, _pinned_here(source, docs))
    if not commit:
        return None
    text = _requirement_at(served, commit, source)
    return "" if text is None else text


def exists_at(project, *, cache=None) -> Callable[[str, str], bool] | None:
    """Whether a path is a file of the project's context repository AT A GIVEN COMMIT — for a card
    that cites a document `@<commit>` (`product/contract.py`). None when the project names no
    context repository or it could not be read (said in the log). A commit the repository does not
    hold holds nothing."""
    docs = docs_repo_of(project)
    if not docs:
        return None
    served, why = _served(project, cache)
    if served is None:
        log.warning("BEEVERFORGE_PRODUCT_MATERIAL_UNREAD project=%s — %s",
                    getattr(project, "name", "?"), why)
        return None

    def there(path: str, commit: str) -> bool:
        full = _commit_of(served, commit)
        if not full:
            return False
        rc, _out = _git(served, "cat-file", "-e", f"{full}:{str(path or '').lstrip('./')}")
        return rc == 0

    return there


def requirement_digest(project, ticket, *, cache=None) -> str:
    """THE REQUIREMENT `ticket` EXECUTES, AS ITS NEXT RUN WOULD BE HANDED IT, as a short hash: the
    text of the file its Source section names (else the one numbered as the requirement is, as
    `lend` finds it) at the commit the card pins, else the head — the requirement the brief
    carries as the authority (`_requirement_commit`), whatever tree the run is lent (K5).

    What a start door compares (`runtime/endings.py`): a card whose requirement was revised reads
    differently to its next run, and is not "unchanged". For a card that pins a commit the
    repository holds this never moves — the card's own Source line does, when the card is aligned
    to the revision — and for one that pins none it follows the head.

    `""` WHEN THERE IS NOTHING TO COMPARE: the project names no context repository, the card cites
    no requirement, the file is not there, or the repository could not be read (said in the log).
    A caller treats `""` as "not known", never as a change. Whitespace does not count."""
    docs = docs_repo_of(project)
    source = card_source(getattr(ticket, "raw", "") or "")
    if not docs or source is None:
        return ""
    name, card = getattr(project, "name", "?"), getattr(ticket, "id", "?")
    served, why = _served(project, cache)
    if served is None:
        log.info("BEEVERFORGE_PRODUCT_REQUIREMENT_UNREAD project=%s card=%s — could not be read "
                 "for its digest (%s)", name, card, why)
        return ""
    commit, _at_the_pin = _requirement_commit(served, _pinned_here(source, docs))
    if not commit:
        return ""
    text = _requirement_at(served, commit, source)
    if text is None:
        log.info("BEEVERFORGE_PRODUCT_REQUIREMENT_ABSENT project=%s card=%s — the requirement it "
                 "executes is not in the context repository at %s", name, card, commit[:12])
        return ""
    return hashlib.sha256(" ".join(text.split()).encode()).hexdigest()[:24]
