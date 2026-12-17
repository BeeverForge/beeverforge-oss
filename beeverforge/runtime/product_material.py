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

THE RULE `lend` keeps, for a project that names a context repository (`product.docs_repo`):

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

A context repository that cannot be read will be said in the run's log and in the brief, never
silently.

"""

from __future__ import annotations

import logging
import os
import posixpath
import re
import shutil
import stat
import subprocess
import tarfile
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from beeverforge import gitpin

log = logging.getLogger("beeverforge.product_material")

#: The most of the requirement's text the brief carries inline, in characters. Past it the brief
#: names the file instead: a requirement is a page or two, and one longer than this is one the
#: builder reads where it is rather than one the prompt budget pays for on every turn.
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
            requirement_chars=self.requirement_chars, left_out=list(self.left_out),
            left_out_count=self.left_out_count, requirement_pinned=self.pinned,
            requirement_moved=self.requirement_moved,
            requirement_at_the_pin=self.requirement_at_the_pin)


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


def _requirement_commit(served: Path, pinned: str) -> tuple[str, bool]:
    """`(commit, at the pin)` — the commit the card's REQUIREMENT is read at: the one the card pins
    when the repository holds it, else its head. `("", False)` when the checkout has no commit at
    all. What the requirement the run is handed is read at: the authority for the card.

    THE PIN FIXES THE REQUIREMENT, NOT THE LIBRARY: the tree a run
    is lent is the head (`_tree_to_lend`) — a document filed after the card was written is there."""
    commit = _commit_of(served, pinned) if pinned else ""
    if commit:
        return commit, True
    return _commit_of(served, "HEAD"), False


def _tree_to_lend(served: Path) -> str:
    """The commit whose tree a run is lent: the head, as the run starts. `""` for a checkout with
    no commit. THE ONE RESOLUTION of the tree `lend` exports."""
    return _commit_of(served, "HEAD")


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
    material.requirement_text = text if len(text) <= REQUIREMENT_INLINE_MAX else ""


def lend(project, ticket, *, cache=None, for_a_run: bool = True) -> ProductMaterial | None:
    """The product's context repository, lent READ ONLY for `ticket`'s run — or None when the
    project names no context repository (nothing to lend, no I/O). A repository that cannot be read
    is a `ProductMaterial` whose `unread` says why, logged as `BEEVERFORGE_PRODUCT_MATERIAL_UNREAD`.

    `for_a_run=False`: lent to a REHEARSAL — the door before the lane, or a replay — which reads
    exactly what a run would and is no run: what it is lent is not kept as what the card's run was
    lent (`record_lent`). A card the door refused had no run, and its record must not say one read
    the documents at that moment.

    The caller owns the directory and gives it back (`give_back`) when the run ends."""
    docs = docs_repo_of(project)
    if not docs:
        return None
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
        return _unread(material, name, card, why)
    commit, dest = "", None
    try:
        commit = _tree_to_lend(served)
        at_the_pin, material.at_the_pin = _requirement_commit(served, material.pinned)
        if material.pinned and not material.at_the_pin:
            material.note = (f"the card pins `{material.pinned}`, which the context repository "
                             f"does not hold, so its requirement was read at the head instead")
            log.warning("BEEVERFORGE_PRODUCT_MATERIAL_UNPINNED project=%s card=%s — %s", name, card,
                        material.note)
        if not commit:
            return _unread(material, name, card,
                           f"the checkout of `{docs}` has no commit to lend")
        material.commit = commit
        dest = Path(tempfile.mkdtemp(prefix=PREFIX, dir=_lending_root()))
        material.left_out, material.left_out_count = _export(served, commit, dest)
        material.records_dir = records_dir_in(dest, project=name)
        _read_requirement(material, dest, source.requirement if source else None)
        if material.at_the_pin and at_the_pin != commit:
            _the_requirement_at_the_pin(material, served, at_the_pin, dest, source.path)
        _seal(dest)
    except Exception as exc:  # noqa: BLE001 — whatever it was, the run is told, and nothing is left
        if dest is not None:
            _remove(dest)
        return _unread(material, name, card, f"`{docs}` could not be exported at "
                                             f"{commit[:12] or 'its head'} ({str(exc)[:160]})")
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
    material.requirement_text = text if len(text) <= REQUIREMENT_INLINE_MAX else ""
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


# ── what each run was lent, and when ──────────────────────────────────────────────────────
#: How many cards' last lending one product keeps: the newest, a bound so the file never grows.
LENT_KEPT = 500
def _lent_file(project) -> Path:
    from beeverforge.paths import product_state_dir
    from beeverforge.product.key import product_key

    return product_state_dir(product_key(project)) / "lent.json"


def record_lent(project, card: str, *, commit: str, pinned: str, requirement: str) -> bool:
    """Keep what `card`'s run was lent — the commit of the product's documents and when — where
    a later view of the card can read it. False, and said in the log, when it could not be
    kept: the run goes on all the same."""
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


def _size_at(served: Path, commit: str, path: str) -> int | None:
    """The size in bytes of the file `path` in `commit`'s tree, or None when it holds no such file
    or it is one that is never lent (`_readable`)."""
    clean = _readable(path)
    if not clean:
        return None
    rc, out = _git(served, "cat-file", "-s", f"{commit}:{clean}")
    first = out.strip().splitlines()[0] if rc == 0 and out.strip() else ""
    return int(first) if first.isdigit() else None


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
