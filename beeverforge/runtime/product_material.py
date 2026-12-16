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

WHAT IS HERE: the card's Source section read back as data (`card_source`), the requirement read
from a tree (`_read_requirement`), and the shape of what one run is lent (`ProductMaterial`).
Nothing lends yet. THE RULE the lending will keep, for a project that names a context repository
(`product.docs_repo`):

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
  * READ ONLY: files 0o440 and directories 0o550, and a container box mounts it `:ro`
    (`ContainerSandbox.lend_read_only`). On the worktree box the bits bound the accident, not the
    adversary — the box is the host and the owner may chmod — exactly as the toolbox's `:ro` does.
  * UNDER THE WORK DIRECTORY (`BEEVERFORGE_WORK_DIR`) when the deployment names one, for the reason
    the container box makes its clone there: a path the worker creates must mean the same thing to
    the daemon that mounts it.

A context repository that cannot be read will be said in the run's log and in the brief, never
silently.

"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger("beeverforge.product_material")
#: The most of the requirement's text the brief carries inline, in characters. Past it the brief
#: names the file instead: a requirement is a page or two, and one longer than this is one the
#: builder reads where it is rather than one the prompt budget pays for on every turn.
REQUIREMENT_INLINE_MAX = 12_000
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
    #: whether `commit` is the one the card pins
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


def _inside(root: Path, name: str) -> Path | None:
    """`root / name` when it stays inside `root`, else None — an archive's names are data."""
    target = (root / name).resolve()
    try:
        target.relative_to(root.resolve())
    except ValueError:
        return None
    return target


def _read_requirement(material: ProductMaterial, root: Path, number: int | None) -> None:
    """The requirement the card executes, read from what was lent: the path the card names, else
    the one file numbered as it is (`NNNN-*.md`), as the corpus names its files."""
    rel = material.requirement_path
    target = _inside(root, rel) if rel else None
    if (target is None or not target.is_file()) and number is not None:
        # THE SAME GUARD AS THE NAMED PATH: a file the tree links to outside itself is not read
        numbered = sorted(p for p in root.rglob(f"{number:04d}-*.md")
                          if p.is_file() and _inside(root, p.relative_to(root).as_posix()))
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
