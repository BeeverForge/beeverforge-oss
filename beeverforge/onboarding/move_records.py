"""Move a project's design records from its code repository to its product's context repository
(T7, MOVE): `beeverforge records move <project>`.

DECIDED BY THE PRODUCT'S ARCHITECT AND THE OPERATOR: design records are product documents, and
they live in the product's context repository with everything else about the product. A project
that kept them under its code repository's docs has them moved by ONE operator command:

    DRY RUN BY DEFAULT. Every record, where it goes and what cites it — in the code repository and
    in the context repository — the card that will be filed, and every file of the code repository
    that cites them and stays, grouped, THE TESTS THAT OPEN A MOVED FILE NAMED AS FAILING UNTIL
    ADAPTED. Nothing is written anywhere. Run it on a real project only once its operator has read
    that.
    `--apply` MOVES THEM, in two halves, the context first:
      1. the context repository: one commit by the factory, the records in the folder its
         `product.yaml` declares (`records_dir`, `design-records/` by default), ids and file names
         kept, each saying where it came from (`moved_from:` in its front matter);
      2. the code repository: ONE CARD of the project, filed through the card's door into its
         backlog (`onboarding/records_card.py`) — the records removed, one pointer file left in
         their folder, the manifest's declared documents following them (`docs.records: context`)
         and every citing file adapted, built by the builder under the project's gates and review.
    IDEMPOTENT. A record already in the context repository as it is moves nothing; a card filed
    already is named, never a second; once the card is delivered there is nothing to move.

WHY A CARD AND NOT A PULL REQUEST (2026-12-12). A real project's dry run found its 44 records cited
by 191 files of its code repository, 18 of them tests, several opening the record files and
asserting on their text. The command used to open a pull request that deleted the records and left
a pointer: its own tests would have failed and every reference dangled. Taking records out of a
code repository is a change to that code, and the factory changes code one way. That path is gone;
the command pushes nothing to the code repository.

UNTIL THE CARD IS DELIVERED the project is in a known state — its records in both places, said by
the dry run as HALF DONE with the card that finishes it. Every pass reads a record once, from the
context repository (`orchestrator/context.py`, a code record of a name the lent folder holds is
`REPLACED`), and so does Documents (`product/documents_view.py`).

ONLY RECORDS MOVE: a numbered prose file of the declared folder. Its index (`README.md`), a template
or an unnumbered note is LEFT WHERE IT IS, said with why — moved as a record, the index wrote over
the context repository's own (which the records' listing skips, so nothing compared them), and a
re-run never saw the move as half done. A record that is a SYMBOLIC LINK is never followed (read,
it would copy a file of the host into the context repository): it is a conflict, named; a records
folder of the context repository that is a link refuses the move.

NOTHING IS OVERWRITTEN. A record whose id or file name the context repository already holds with
other words is a conflict: the dry run names it, and `--apply` refuses to write anything until a
person reconciles it — and THE WRITE ASKS AGAIN, of the clone it writes into: one pushed there after
the plan is the same conflict, and nothing is committed or filed. A manifest this command cannot
edit by itself is said, and the card carries the one edit to make. A project whose forge is this
machine is refused, as `migrate` refuses it: its repository is somebody's checkout. A tracker that
cannot be reached, or a board that would start the card by itself, refuses the move before anything
is written: the code half is the card, and a move that cannot file it must not leave the project
holding its records twice.

ORDER: the platform files new records into the context repository before this runs (WRITE before
MOVE, `product/delivery.py`) — a project that moved its records and whose next record card still
wrote into the code repository would split them again.
"""

from __future__ import annotations

import logging
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from beeverforge import namespace

log = logging.getLogger("beeverforge.onboarding.move_records")

#: The one file the code repository keeps in the records' folder, pointing at where they are.
POINTER = "README.md"
#: The front-matter key a moved record carries: where it came from.
MOVED_FROM = "moved_from"
#: What the citing scan reads: at most this many files of each repository, each up to this size.
SCAN_FILES_MAX = 5_000
SCAN_FILE_MAX_BYTES = 512_000
#: How many citing files a record's line names; the rest are counted.
CITED_BY_NAMED = 10

#: A move's state: the record goes to the context repository; it is there already, as it is;
#: the context repository holds its id or its name with other words.
MOVE, THERE, CONFLICT = "move", "there", "conflict"


@dataclass
class Move:
    """One record: where it is in the code repository, where it goes in the context repository,
    what cites it (`<repository>: <path>`, the first `CITED_BY_NAMED`, and how many in all), and
    what becomes of it (`MOVE`, `THERE`, `CONFLICT` with why)."""

    source: str
    dest: str
    number: int | None
    title: str
    state: str = MOVE
    why: str = ""
    cited_by: list[str] = field(default_factory=list)
    cited_count: int = 0


@dataclass
class Citing:
    """What in the code repository cites the moved records AND STAYS — what the card adapts,
    grouped. `opens` is the tests whose code opens a moved file (`(path, [what it opens])` — a
    moved path, or the records' folder), which fail until adapted; `tests` those that only mention
    one, which do not; the moved records themselves leave, and are in no group."""

    opens: list[tuple[str, list[str]]] = field(default_factory=list)
    tests: list[str] = field(default_factory=list)
    source: list[str] = field(default_factory=list)
    documents: list[str] = field(default_factory=list)
    configuration: list[str] = field(default_factory=list)

    @property
    def total(self) -> int:
        return (len(self.opens) + len(self.tests) + len(self.source) + len(self.documents)
                + len(self.configuration))


@dataclass
class Plan:
    """What `records move` would do — the dry run — or why it cannot (`refused`, one sentence)."""

    project: str
    code_repo: str
    context_repo: str
    folder_from: str = ""
    folder_to: str = ""
    manifest_path: str = ""
    #: the manifest's `docs.constraints`, as written
    glob: str = ""
    moves: list[Move] = field(default_factory=list)
    #: what the glob names that is not a record, `(path, why)` — left where it is
    left: list[tuple[str, str]] = field(default_factory=list)
    #: the manifest as the card leaves it, "" when there is nothing to change
    manifest_after: str = ""
    #: why the manifest cannot be edited by this command — the card says the edit to make
    manifest_unedited: str = ""
    refused: str = ""
    #: the commit of the code repository the records were read at
    code_commit: str = ""
    #: what the search for citations did not read, in words; "" when it read everything
    unsearched: str = ""
    #: what in the code repository cites the records and stays — for the card to adapt
    citing: Citing = field(default_factory=Citing)
    #: the project's blocking gates, `name: command` — the card's first criterion is proven by one
    gates: list[str] = field(default_factory=list)
    #: the language the card is written in — the project's
    language: str | None = None
    #: THE CARD THAT TAKES THE RECORDS OUT OF THE CODE REPOSITORY, filed and open: its ref, `""`
    #: when none is, None when the tracker could not be asked — what tells a half-done move apart
    card: str | None = ""
    card_url: str = ""
    #: why the project's tracker cannot be reached — `--apply` then moves nothing
    no_tracker: str = ""
    #: THE OPEN CARDS THAT CITE THE RECORDS by the path they leave (`records_cited.CitingCard`),
    #: and why they are not known when the board could not be read
    cards: list = field(default_factory=list)
    cards_unread: str = ""

    @property
    def former_paths(self) -> dict[str, str]:
        """`{where each record was: where it is}`, for the ones that moved or are there already."""
        return {m.source: m.dest for m in self.moves if m.state != CONFLICT}

    @property
    def half_done(self) -> bool:
        """THE CONTEXT HALF IS DONE AND THE CODE HALF IS NOT: every record is in the context
        repository already, as it is, and the code repository still holds them — the project has
        them twice until the card that takes them out of it is delivered."""
        return bool(self.moves) and all(m.state == THERE for m in self.moves)

    @property
    def conflicts(self) -> list[Move]:
        return [m for m in self.moves if m.state == CONFLICT]

    @property
    def to_move(self) -> list[Move]:
        return [m for m in self.moves if m.state == MOVE]

    @property
    def pointer(self) -> str:
        return f"{self.folder_from}/{POINTER}" if self.folder_from else POINTER

    @property
    def card_title(self) -> str:
        from beeverforge.onboarding.records_card import title

        return title(self.language)

    def lines(self) -> list[str]:
        """The dry run, as an operator reads it."""
        if self.refused:
            return [f"✗ {self.refused}"]
        if not self.moves:
            return [f"· {self.code_repo} has no design record under `{self.folder_from or '?'}` "
                    f"to move — nothing to do."]
        out = []
        if self.half_done:
            out.append(f"! HALF DONE: every record below is in {self.context_repo} already, and "
                       f"{self.code_repo} still holds them — the project has them twice.")
            if self.card:
                out.append(f"  Not done: card {self.card} takes them out of {self.code_repo}"
                           + (f" ({self.card_url})" if self.card_url else "")
                           + " — the move is finished when it is delivered.")
            elif self.card is None:
                out.append(f"  The tracker could not say whether the card that takes them out of "
                           f"{self.code_repo} is filed; `--apply` asks again and files it once.")
            else:
                out.append(f"  Not done: no card takes them out of {self.code_repo} — `--apply` "
                           f"files it, writing nothing twice.")
        out.append(f"{len(self.moves)} design record(s) of {self.code_repo} → {self.context_repo}, "
                   f"folder `{self.folder_to}/` (ids and file names kept):")
        for m in self.moves:
            mark = {MOVE: "→", THERE: "=", CONFLICT: "✗"}[m.state]
            out.append(f"  {mark} {m.source} → {m.dest}"
                       + (" (already there, as it is)" if m.state == THERE else "")
                       + (f" — CONFLICT: {m.why}" if m.state == CONFLICT else ""))
            if m.cited_by:
                more = (f" and {m.cited_count - len(m.cited_by)} more"
                        if m.cited_count > len(m.cited_by) else "")
                out.append(f"      cited by: {', '.join(m.cited_by)}{more}")
            else:
                out.append("      cited by: nothing found")
        out += [f"  · left where it is: {path} — {why}" for path, why in self.left]
        out += self._the_card()
        out += self._the_cards_that_cite_them()
        if self.conflicts:
            out.append(f"✗ {len(self.conflicts)} conflict(s): nothing will be moved until a person "
                       f"reconciles them in {self.context_repo}.")
        return out

    def _the_cards_that_cite_them(self) -> list[str]:
        from beeverforge.onboarding import records_cited

        if self.cards_unread:
            return [f"! which open cards cite the records is not known ({self.cards_unread}) — "
                    f"`beeverforge records cards {self.project}` lists them once the board can be "
                    f"read."]
        return records_cited.lines(self.cards, applied=False)

    def _the_card(self) -> list[str]:
        """What the card that takes them out of the code repository will do, and what it adapts —
        THE TESTS THAT OPEN A MOVED FILE FIRST, as failing until adapted."""
        out = [f"The code repository keeps `{self.pointer}`, pointing at "
               f"{self.context_repo}: `{self.folder_to}/`."]
        if self.manifest_after:
            out.append(f"`{self.manifest_path}`: `docs.constraints` gives way to "
                       f"`docs.records: context`.")
        elif self.manifest_unedited:
            out.append(f"! `{self.manifest_path}` cannot be edited by this command "
                       f"({self.manifest_unedited}) — the card says the edit to make: replace "
                       f"`constraints:` under `docs:` with `records: context`.")
        if self.card:
            out.append(f"The card that takes them out of {self.code_repo} is filed: {self.card}"
                       + (f" — {self.card_url}" if self.card_url else "") + ".")
        else:
            out.append(f"`--apply` files ONE card in {self.project} for the builder: "
                       f"\"{self.card_title}\" — it removes the records from {self.code_repo}, "
                       f"leaves `{self.pointer}` and makes the manifest follow, under the "
                       f"project's gates and review. Nothing is pushed to {self.code_repo} by this "
                       f"command.")
        if self.no_tracker:
            out.append(f"! the project's tracker could not be reached ({self.no_tracker}) — "
                       f"`--apply` moves nothing until it can be.")
        if self.unsearched:
            out.append(f"! {self.unsearched}: a citation there is not found.")
        citing = self.citing
        if not citing.total:
            out.append(f"Nothing in {self.code_repo} cites them outside the records themselves.")
            return out
        out.append(f"What cites them in {self.code_repo} and stays — the card adapts it "
                   f"({citing.total} file(s)):")
        if citing.opens:
            out.append(f"  ! tests that open a moved file — these will fail until adapted "
                       f"({len(citing.opens)}):")
            out += [f"      {path} — opens {', '.join(opened)}" for path, opened in citing.opens]
        for label, items in (("tests that only mention one", citing.tests),
                             ("source files", citing.source),
                             ("documents", citing.documents),
                             ("configuration", citing.configuration)):
            if items:
                out.append(f"  {label} ({len(items)}): {', '.join(items)}")
        return out


@dataclass
class Moved:
    """What `--apply` came to: `ok`, the context repository's commit, the card that takes the
    records out of the code repository, whether both were there already, and one sentence."""

    ok: bool
    context_commit: str = ""
    card: str = ""
    card_url: str = ""
    #: whether the card was filed by an earlier run
    card_existed: bool = False
    existed: bool = False
    detail: str = ""
    #: whether the context half was written by this run (False: there already, or not reached)
    wrote_the_context: bool = False
    #: the open cards that cited the records by their former path, each with what came of it
    cards: list = field(default_factory=list)

    def lines(self, found: Plan) -> list[str]:
        """WHAT WAS WRITTEN WHERE, AND WHAT IS NOT DONE — the command's last word. A move whose
        context half is written and whose card is not filed says it holds the records twice, and
        what finishes it."""
        rerun = f"`beeverforge records move {found.project} --apply`"
        if not self.context_commit:
            return [f"· {self.detail}" if self.ok else f"✗ nothing was moved: {self.detail}"]
        n = len(found.moves)
        from beeverforge.onboarding import records_cited

        cited = ([f"! which open cards cite the records is not known ({found.cards_unread}) — run "
                  f"`beeverforge records cards {found.project} --apply` once the board can be "
                  f"read."] if found.cards_unread else
                 records_cited.lines(self.cards, applied=True) if self.cards else [])
        out = [(f"✓ written: {n} record(s) into {found.context_repo}, `{found.folder_to}/`, at "
                f"{self.context_commit[:12]}" if self.wrote_the_context else
                f"· {found.context_repo} holds the {n} record(s) already, at "
                f"{self.context_commit[:12]}")]
        if self.ok and self.card:
            where = f" — {self.card_url}" if self.card_url else ""
            if self.card_existed:
                out.append(f"· the card that takes them out of {found.code_repo} is filed "
                           f"already: {self.card}{where}")
            else:
                out.append(f"✓ filed in {found.project}: card {self.card}{where} — it takes them "
                           f"out of {found.code_repo}, leaves `{found.pointer}` and makes the "
                           f"manifest follow, built by the builder under the project's gates and "
                           f"review. It waits in the backlog until a person queues it.")
            if self.detail:
                out.append(f"  ! {self.detail}")
            out.append(f"  Until it is delivered {found.code_repo} holds them too; every pass "
                       f"reads them once, from {found.context_repo}.")
            return out + cited
        out.append(f"✗ not done: {self.detail}")
        out.append(f"  {found.code_repo} still holds the {n} record(s), so the project has them "
                   f"twice. Run {rerun} again to finish: nothing is written twice, and the card "
                   f"is filed once.")
        return out + cited


# ── the plan, read from two checkouts ──────────────────────────────────────────────────────────

def _not_a_record(name: str, number: int | None) -> str:
    """Why a file the glob names is NOT moved — `""` for a record: a numbered prose file that is
    not the folder's own index or template."""
    from beeverforge.product import records as rec

    low = name.lower()
    if low in rec.NOT_A_RECORD:
        what = "template" if "template" in low else "index"
        tail = "; the pointer file takes its place" if low == POINTER.lower() else ""
        return f"the folder's own {what}, not a numbered record{tail}"
    if number is None:
        return ("not a numbered record — once the manifest says `docs.records: context`, no pass "
                "reads it as one")
    return ""


@dataclass
class _Held:
    """What the context repository's records folder holds, as one rule reads it — at the plan and
    again AT THE WRITE: by file name (the same words, or a conflict) and by id."""

    folder: str
    repo: str
    by_name: dict
    by_number: dict

    @classmethod
    def of(cls, root: Path, folder: str, repo: str) -> _Held:
        from beeverforge.product import records as rec

        there, _skipped = rec.listing(Path(root), folder)
        return cls(folder=folder, repo=repo, by_name={r.name: r for r in there},
                   by_number={r.number: r.name for r in there if r.number is not None})

    def state_of(self, name: str, number: int | None, written: str) -> tuple[str, str]:
        """`(MOVE | THERE | CONFLICT, why)` for a record of this name, number and words."""
        held = self.by_name.get(name)
        if held is not None:
            same = _without_moved_from(held.text) == (written if written.endswith("\n")
                                                      else written + "\n")
            return ((THERE, "") if same else
                    (CONFLICT, f"{self.repo} holds `{held.path}` with other words"))
        if number is not None and number in self.by_number:
            return CONFLICT, (f"its id is taken: {self.repo} holds "
                              f"`{self.folder}/{self.by_number[number]}`")
        return MOVE, ""


def _git(checkout: Path, *args: str) -> tuple[int, str]:
    from beeverforge.onboarding.propose_manifest import _git as git

    return git(list(args), cwd=checkout)


def _top_folder(glob: str) -> str:
    from beeverforge.product.readiness import _top_folder

    return _top_folder(glob)


def _with_moved_from(text: str, origin: str) -> str:
    """`text` saying where it came from: `moved_from:` in its front matter, added to the one it
    has or as one of its own. A record that says it already keeps what it says."""
    body = text if text.endswith("\n") else text + "\n"
    if body.startswith("---\n"):
        head, sep, rest = body[4:].partition("\n---")
        if sep:
            if re.search(rf"^{MOVED_FROM}:", head, re.MULTILINE):
                return body
            return f"---\n{head.rstrip()}\n{MOVED_FROM}: \"{origin}\"\n---{rest}"
    return f"---\n{MOVED_FROM}: \"{origin}\"\n---\n\n{body}"


def _without_moved_from(text: str) -> str:
    """`text` as it was before `_with_moved_from`, for comparing a record with its copy."""
    body = text if text.endswith("\n") else text + "\n"
    only = re.match(rf"^---\n{MOVED_FROM}: [^\n]*\n---\n\n", body)
    if only:
        return body[only.end():]
    return re.sub(rf"(?m)^{MOVED_FROM}: [^\n]*\n", "", body, count=1)


def manifest_after(text: str) -> tuple[str, str]:
    """`(the manifest with docs.constraints replaced by docs.records: context, "")` — or
    `("", why not)`. A line edit, so every comment and key of the file stays as it was, CHECKED by
    loading both: the edited file must load, say `records: context` and no `constraints`, and differ
    from the original in nothing else."""
    from beeverforge.contracts.manifest import Manifest
    from beeverforge.util import yaml_io

    lines = text.splitlines(keepends=True)
    start = next((i for i, line in enumerate(lines) if re.match(r"^docs:\s*(#.*)?$", line)), None)
    if start is None:
        return "", "it has no `docs:` block of its own"
    found = None
    for i in range(start + 1, len(lines)):
        line = lines[i]
        if line.strip() and not line.startswith((" ", "\t")) and not line.lstrip().startswith("#"):
            break
        if re.match(r"^(\s+)constraints:\s*\S", line):
            found = i
            break
    if found is None:
        return "", "its `docs:` block names no `constraints:` on one line"
    indent = re.match(r"^(\s+)", lines[found]).group(1)
    edited = "".join([*lines[:found], f"{indent}records: context\n", *lines[found + 1:]])
    try:
        # THE MANIFEST AS IT IS, FIRST: one the door cannot read is said as that
        before = Manifest.model_validate(yaml_io.load(text) or {})
    except Exception as exc:  # noqa: BLE001 — the sentence is the finding
        return "", f"it cannot be read: {_first_line(exc)}"
    try:
        after = Manifest.model_validate(yaml_io.load(edited) or {})
    except Exception as exc:  # noqa: BLE001 — the sentence is the finding
        return "", f"it does not load as a manifest once edited ({_first_line(exc)})"
    same = (after.docs.records == "context" and after.docs.constraints is None
            and after.model_dump(exclude={"docs"}) == before.model_dump(exclude={"docs"})
            and after.docs.model_dump(exclude={"constraints", "records"})
            == before.docs.model_dump(exclude={"constraints", "records"}))
    if not same:
        return "", "the edit would change more than the records' place"
    return edited, ""


def _first_line(exc: BaseException) -> str:
    """An exception's first line, bounded — the door's own sentence for a YAML it refuses."""
    return (str(exc).splitlines() or [""])[0][:400]


def _text_files(checkout: Path) -> list[str]:
    rc, out = _git(checkout, "ls-files", "-z")
    if rc != 0:
        log.warning("BEEVERFORGE_RECORDS_MOVE_UNLISTED checkout=%s (%s) — what cites the records "
                    "there is not read", checkout, out.strip()[:160])
        return []
    return [p for p in out.split("\0") if p]


def _texts(checkout: Path, skip: set[str], cut: list[str]):
    """`(path, text)` for every text file of `checkout` but `skip`, each read once, bounded; what
    a bound left unread is appended to `cut`, in words."""
    every = _text_files(checkout)
    if len(every) > SCAN_FILES_MAX:
        cut.append(f"{len(every) - SCAN_FILES_MAX} of {len(every)} files of {checkout.name} were "
                   f"not searched (SCAN_FILES_MAX {SCAN_FILES_MAX})")
    large: list[str] = []
    for rel in every[:SCAN_FILES_MAX]:
        if rel in skip or (checkout / rel).is_symlink():
            continue    # a link is never followed into the host
        try:
            raw = (checkout / rel).read_bytes()
        except OSError:
            continue    # not-a-failure: a file listed and gone since is not one that cites
        if b"\0" in raw[:4096]:
            continue
        if len(raw) > SCAN_FILE_MAX_BYTES:
            large.append(rel)
            raw = raw[:SCAN_FILE_MAX_BYTES]
        yield rel, raw.decode("utf-8", errors="replace")
    if large:
        more = f" and {len(large) - 5} more" if len(large) > 5 else ""
        cut.append(f"{', '.join(large[:5])}{more} searched in the first {SCAN_FILE_MAX_BYTES} "
                   f"bytes only (SCAN_FILE_MAX_BYTES)")


# ── what kind of file cites them ───────────────────────────────────────────────────────────────

#: Folders whose files are tests, in the ecosystems a code repository is written in.
_TEST_FOLDERS = frozenset({"tests", "test", "__tests__", "spec", "specs", "testing"})
#: Folders of documentation, where a `spec/` holds a specification.
_DOC_FOLDERS = frozenset({"docs", "doc", "documentation"})
#: A test file by its name: `test_x.py`, `x_test.go`, `x.test.ts`, `x.spec.js`, `x_spec.rb`,
#: `XTest.java`, `XTests.cs`, and the suite's own support (`conftest.py`).
_TEST_NAME = re.compile(r"^test_|_test\.\w+$|\.(?:test|spec)\.\w+$|_spec\.rb$"
                        r"|[a-z0-9]Tests?\.(?:java|kt|cs|scala|swift|php)$|^conftest\.py$")
#: Prose — a document a person reads.
_PROSE = frozenset({".md", ".markdown", ".rst", ".txt", ".adoc"})
#: Configuration: what a tool reads, the pipeline included.
_CONFIG_SUFFIXES = frozenset({".yml", ".yaml", ".toml", ".json", ".ini", ".cfg", ".conf", ".xml",
                              ".properties", ".env"})
_CONFIG_NAMES = frozenset({"dockerfile", "makefile", "jenkinsfile", "codeowners", ".editorconfig",
                           ".gitignore", ".gitattributes", "procfile"})
_CONFIG_FOLDERS = frozenset({".github", ".gitlab", ".azuredevops", ".circleci", ".beeverforge",
                             ".devcontainer", ".vscode"})
#: The groups of `Citing`, in the order the card names them.
TESTS, SOURCE, DOCUMENTS, CONFIGURATION = "tests", "source", "documents", "configuration"


def kind_of_file(path: str) -> str:
    """What a file of the code repository is, for the card's groups: a test, a document, a
    configuration file, else source.

    PROSE IS A DOCUMENT IN ANY FOLDER, a suite's own included: `docs/spec/README.md` was listed
    among the tests. And a `spec/` inside the documentation is a specification, not a suite."""
    rel = PurePosixPath(path)
    folders = {p.lower() for p in rel.parts[:-1]}
    if rel.suffix.lower() in _PROSE:
        return DOCUMENTS
    if (folders & _TEST_FOLDERS and not folders & _DOC_FOLDERS) or _TEST_NAME.search(rel.name):
        return TESTS
    if (rel.suffix.lower() in _CONFIG_SUFFIXES or rel.name.lower() in _CONFIG_NAMES
            or folders & _CONFIG_FOLDERS):
        return CONFIGURATION
    return SOURCE


_QUOTE = r"[\"'`]"
#: Languages whose comment runs from `#` to the end of the line; every other is read with `//` and
#: `/* */`. Python is read by its own tokenizer, and by this one when it does not parse.
_HASH_COMMENTS = frozenset({".py", ".pyi", ".rb", ".sh", ".bash", ".zsh", ".pl", ".pm", ".t", ".ex",
                            ".exs", ".r", ".jl", ".ps1", ".nim", ".tcl", ".cr", ""})


def _blanked(text: str, spans: list[tuple[int, int]]) -> str:
    """`text` with every span turned to spaces, its lines kept."""
    out = list(text)
    for start, end in spans:
        for i in range(start, min(end, len(out))):
            if out[i] != "\n":
                out[i] = " "
    return "".join(out)


def _python_code(text: str) -> str | None:
    """Python `text` without its comments and its docstrings — a string that stands alone as a
    statement is prose, wherever it is — or None when the tokenizer refuses it (another Python's
    syntax, a file cut at the reading bound)."""
    import io
    import tokenize

    lines = [0]
    for line in text.splitlines(keepends=True):
        lines.append(lines[-1] + len(line))

    def at(where: tuple[int, int]) -> int:
        return lines[min(where[0] - 1, len(lines) - 1)] + where[1]

    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    except (tokenize.TokenError, SyntaxError, ValueError):
        return None
    quiet = {tokenize.NL, tokenize.COMMENT}
    spans = [(at(t.start), at(t.end)) for t in tokens if t.type == tokenize.COMMENT]
    opening, alone = True, []
    for token in tokens:
        if token.type in quiet:
            continue
        if token.type in (tokenize.INDENT, tokenize.DEDENT):
            continue
        if token.type in (tokenize.NEWLINE, tokenize.ENDMARKER):
            spans += alone if opening else []
            opening, alone = True, []
        elif token.type == tokenize.STRING:
            alone.append((at(token.start), at(token.end)))
        else:
            opening = False
    return _blanked(text, spans)


def _scanned_code(text: str, *, hashes: bool) -> str:
    """`text` without its comments, read character by character so a `//` inside a string is the
    string's and an apostrophe inside a comment opens nothing. A string of one quote ends at its
    line; a backquoted one may run over lines; a triple-quoted one is prose."""
    spans: list[tuple[int, int]] = []
    i, n = 0, len(text)
    while i < n:
        here = text[i]
        if text.startswith(('"""', "'''"), i) and hashes:
            end = text.find(text[i:i + 3], i + 3)
            end = n if end < 0 else end + 3
            spans.append((i, end))
            i = end
        elif here in "\"'`":
            j = i + 1
            while j < n and text[j] != here and (here == "`" or text[j] != "\n"):
                j += 2 if text[j] == "\\" else 1
            i = j + 1
        elif (hashes and here == "#") or (not hashes and text.startswith("//", i)):
            end = text.find("\n", i)
            end = n if end < 0 else end
            spans.append((i, end))
            i = end
        elif not hashes and text.startswith("/*", i):
            end = text.find("*/", i + 2)
            end = n if end < 0 else end + 2
            spans.append((i, end))
            i = end
        else:
            i += 1
    return _blanked(text, spans)


def _code_of(text: str, path: str) -> str:
    """What of a test is code: its text without comments and docstrings — `""` for a file that is
    no code (prose, configuration, data), which opens nothing."""
    suffix = PurePosixPath(path).suffix.lower()
    if suffix in _PROSE or suffix in _CONFIG_SUFFIXES:
        return ""
    if suffix in (".py", ".pyi"):
        read = _python_code(text)
        if read is not None:
            return read
    return _scanned_code(text, hashes=suffix in _HASH_COMMENTS)


def _a_path_in(code: str, needle: str) -> bool:
    """Whether a string of `code` is a path ending in `needle` — alone, or after folders or a
    formatted part. A string with a space is a sentence, and one with `://` a web address: both
    mention it, and open nothing."""
    if not needle:
        return False
    found = re.finditer(_QUOTE + r"([^\"'`\s]*)" + re.escape(needle) + _QUOTE, code)
    return any("://" not in m.group(1) and m.group(1)[-1:] in ("", "/", "}") for m in found)


def _folder_literal(folder: str) -> re.Pattern | None:
    """The records' folder as code that opens it writes it: `"docs/adr"`, `"docs", "adr"`,
    `"docs" / "adr"`, `Path("docs") / "adr"`, or a glob of it (`"docs/adr/*.md"`)."""
    parts = [p for p in str(folder or "").strip("/").split("/") if p]
    if not parts:
        return None
    joined = r"(?:/|" + _QUOTE + r"\s*\)?\s*[,/]\s*" + _QUOTE + r")"
    return re.compile(_QUOTE + joined.join(re.escape(p) for p in parts)
                      + r"(?:/[^\"'`\s]*[*?\[][^\"'`\s]*|/)?" + _QUOTE)


def opened_by(text: str, moves: list[Move], folder: str, *, path: str) -> list[str]:
    """What the test at `path` OPENS of the moved records: each moved path or file name its code
    holds in a string used as a path, or — when it names none — the records' folder (`docs/adr/`)
    when it holds that in one. `[]` for a test that only mentions them: in a comment, a docstring,
    a sentence, a web address, or by number. Read from its CODE (`_code_of`): a docstring's own
    quotes and an apostrophe beside them once read as a string that opened the record it cited."""
    code = _code_of(text, path)
    opened = [m.source for m in moves
              if _a_path_in(code, m.source) or _a_path_in(code, PurePosixPath(m.source).name)]
    if opened:
        return opened
    pattern = _folder_literal(folder)
    return [f"{folder.strip('/')}/"] if pattern is not None and pattern.search(code) else []


def _scan(found: Plan, records: list, *, code: Path, context: Path) -> None:
    """ONE READ OF EACH FILE of both repositories: who cites each record (`Move.cited_by`, in both
    repositories), and what of the code repository cites them and stays (`Plan.citing`, grouped)."""
    from beeverforge.product import records as rec

    moved = {m.source for m in found.moves}
    cited: dict[int, list[str]] = {i: [] for i in range(len(found.moves))}
    citing = found.citing
    cut: list[str] = []
    for rel, text in _texts(code, set(), cut):
        hits = [i for i, record in enumerate(records)
                if rel != found.moves[i].source and rec.cites(text, record)]
        for i in hits:
            cited[i].append(f"{found.code_repo}: {rel}")
        if rel in moved or rel == found.pointer:
            continue    # it leaves, or the card writes it whole
        kind = kind_of_file(rel)
        opened = (opened_by(text, found.moves, found.folder_from, path=rel)
                  if kind == TESTS else [])
        if opened:
            citing.opens.append((rel, opened))
        elif hits:
            getattr(citing, kind).append(rel)
    dests = {m.dest for m in found.moves}
    for rel, text in _texts(context, dests, cut):
        for i, record in enumerate(records):
            if rec.cites(text, record):
                cited[i].append(f"{found.context_repo}: {rel}")
    for i, move in enumerate(found.moves):
        move.cited_by, move.cited_count = cited[i][:CITED_BY_NAMED], len(cited[i])
    found.unsearched = "; ".join(cut)


def plan(project, *, code: Path, context: Path, code_repo: str, context_repo: str) -> Plan:
    """THE DRY RUN, read from a checkout of the code repository (`code`) and one of the context
    repository (`context`), writing nothing."""
    from beeverforge.contracts.manifest import Manifest
    from beeverforge.contracts.product import records_folder
    from beeverforge.orchestrator.context import _md_files
    from beeverforge.product import readiness
    from beeverforge.product import records as rec
    from beeverforge.product.loader import _read_docs_manifest
    from beeverforge.util import yaml_io

    name = getattr(project, "name", "?")
    found = Plan(project=name, code_repo=code_repo, context_repo=context_repo,
                 language=getattr(project, "language", None))
    manifest_file = namespace.resolve(code, getattr(project, "manifest_path", None)
                                      or f"{namespace.DIR}/project.yaml", project=name)
    found.manifest_path = Path(manifest_file).relative_to(code).as_posix()
    try:
        text = Path(manifest_file).read_text(encoding="utf-8")
        manifest = Manifest.model_validate(yaml_io.load(text) or {})
    except Exception as exc:  # noqa: BLE001 — the sentence is the finding
        found.refused = (f"`{found.manifest_path}` of {code_repo} could not be read "
                         f"({_first_line(exc)}) — nothing to plan from")
        return found
    docs, unread = _read_docs_manifest(context)
    if docs is None and unread and "is missing from the repository root" not in unread:
        # A `product.yaml` THE DOOR CANNOT READ IS NO DEFAULT: its folder is unknown
        found.refused = (f"{context_repo}'s `{namespace.DIR}/product.yaml` could not be read "
                         f"({unread[:400]}) — nothing to plan from")
        return found
    folder, unusable = records_folder(docs)
    if unusable:
        found.refused = (f"{context_repo} declares no usable records folder ({unusable}) — fix "
                         f"`records_dir` in its `.beeverforge/product.yaml` first")
        return found
    found.folder_to = folder
    if (Path(context) / folder).is_symlink():
        found.refused = (f"`{folder}/` of {context_repo} is a symbolic link — nothing is moved "
                         f"through a link; make it a folder of the repository first")
        return found
    glob = manifest.docs.constraints or ""
    found.glob = glob
    found.folder_from = _top_folder(glob) if glob else ""
    found.gates = readiness.gates_of(manifest)
    _rc, head = _git(code, "rev-parse", "HEAD")
    found.code_commit = head.strip()
    files = _md_files(code, glob) if glob else []
    if files and not found.folder_from:
        # A FOLDER NAMED BY THE GLOB ITSELF (`docs/adr`): the records' folder is where they are
        found.folder_from = PurePosixPath(files[0].relative_to(code).as_posix()).parent.as_posix()
    held = _Held.of(context, folder, context_repo)
    records = []
    for p in files:
        source = p.relative_to(code).as_posix()
        number = rec.number_of(p.name)
        not_moved = _not_a_record(p.name, number)
        if not_moved:
            found.left.append((source, not_moved))
            continue
        if p.is_symlink():
            # NEVER FOLLOWED: its text is not read, and the move stops on it, by name
            move = Move(source=source, dest=f"{folder}/{p.name}", number=number, title=p.stem,
                        state=CONFLICT, why="it is a symbolic link — nothing is moved through a "
                                            "link; make it a file of the repository, or remove it")
            records.append(rec.Record(path=source, number=number, title=p.stem, text=""))
            found.moves.append(move)
            continue
        written = p.read_text(encoding="utf-8", errors="replace")
        move = Move(source=source, dest=f"{folder}/{p.name}", number=number,
                    title=rec.title_of(written, p.stem))
        move.state, move.why = held.state_of(p.name, number, written)
        records.append(rec.Record(path=source, number=number, title=move.title, text=written))
        found.moves.append(move)
    _scan(found, records, code=code, context=context)
    if found.moves and not found.conflicts:
        found.manifest_after, found.manifest_unedited = manifest_after(text)
    return found


# ── applying it ─────────────────────────────────────────────────────────────────────────────────

def file_in_the_context(found: Plan, *, context_repo: str, clone_url: str, base: str,
                        code: Path):
    """THE FIRST HALF: every record of `found` to move, written into the context repository's
    records folder with where it came from, in ONE commit by the factory. Nothing to write — every
    record there already, as it is — commits nothing (`existed`). A `WriteResult`."""
    from beeverforge.product.authoring import (
        _ALREADY_FILED,
        WriteResult,
        _in_the_context_repository,
        _inside,
        _refused_staging,
    )

    def change(tmp: Path):
        if (tmp / found.folder_to).is_symlink():
            return "", WriteResult(ok=False, detail=(
                f"`{found.folder_to}/` of {context_repo} is a symbolic link now — nothing is "
                f"moved through a link"))
        # THE WRITE ASKS AGAIN, of the clone it writes into: a record pushed there after the plan
        # is the plan's conflict, found now — never written over
        now = _Held.of(tmp, found.folder_to, context_repo)
        for m in found.to_move:
            text = (code / m.source).read_text(encoding="utf-8", errors="replace")
            state, why = now.state_of(PurePosixPath(m.dest).name, m.number, text)
            if state == CONFLICT:
                log.warning("BEEVERFORGE_RECORDS_MOVE_CONFLICT_AT_THE_WRITE project=%s record=%s — "
                            "%s", found.project, m.source, why)
                return "", WriteResult(ok=False, detail=(
                    f"`{m.source}`: {why} — written there after the plan; nothing was written, "
                    f"reconcile it, then run again"))
            if state == THERE:
                continue
            target = _inside(tmp, m.dest)
            if target is None:
                return "", WriteResult(ok=False, detail=f"`{m.dest}` is a symbolic link or leaves "
                                                        f"{context_repo} — nothing was written")
            origin = f"{found.code_repo}:{m.source}@{found.code_commit[:12]}"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(_with_moved_from(text, origin), encoding="utf-8")
            _git(tmp, "add", "--", m.dest)
        rc, _ = _git(tmp, "diff", "--cached", "--quiet")
        if rc == 0:
            return "", _ALREADY_FILED
        return "", _refused_staging(tmp, [found.folder_to], docs_repo=context_repo,
                                    writer="records_move")

    message = "\n".join([
        f"design records moved from {found.code_repo}", "",
        f"{len(found.to_move)} record(s) moved by `beeverforge records move {found.project}`, "
        f"ids and file names kept; each says where it came from ({MOVED_FROM}).", "",
        *(f"- {m.source} -> {m.dest}" for m in found.to_move)])
    return _in_the_context_repository(docs_repo=context_repo, clone_url=clone_url, base=base,
                                      message=message, change=change, with_head=True)


def apply(project, found: Plan, *, code: Path, context_url: str, context_base: str, tracker,
          board) -> Moved:
    """`--apply`: the context repository's commit, then ONE card in the project for the code
    repository's half (`records_card.file`). A plan that was refused, or carries a conflict, writes
    nothing; so does one whose card could not be filed now — a tracker that cannot be reached, or a
    board on which the card would be born in the queue — asked BEFORE the context is written."""
    from beeverforge.onboarding import records_card
    from beeverforge.product import semaphore
    from beeverforge.product.documents import provenance
    from beeverforge.product.key import product_key

    if found.refused:
        return Moved(ok=False, detail=found.refused)
    if found.conflicts:
        return Moved(ok=False, detail=(
            f"{len(found.conflicts)} record(s) conflict with what {found.context_repo} holds "
            f"({'; '.join(f'{m.source}: {m.why}' for m in found.conflicts[:3])}) — nothing was "
            f"moved; reconcile them, then run again"))
    if not found.moves:
        return Moved(ok=True, existed=True, detail=f"{found.code_repo} has no design record to "
                                                   f"move")
    if tracker is None:
        return Moved(ok=False, detail=(
            f"the project's tracker could not be reached ({found.no_tracker or 'none is built'}), "
            f"and the card that takes the records out of {found.code_repo} is filed there"))
    # WHAT CAN REFUSE THE CARD IS ASKED BEFORE ANYTHING IS WRITTEN
    try:
        filed_already = records_card.existing(tracker)
    except Exception as exc:  # noqa: BLE001 — "could not look" is never "there is none"
        log.warning("BEEVERFORGE_RECORDS_CARD_UNREAD project=%s (%s) — nothing was moved",
                    found.project, str(exc)[:160])
        return Moved(ok=False, detail=f"the tracker could not say whether the card is filed "
                                      f"already ({str(exc)[:160]})")
    if not filed_already:
        why = records_card.held(tracker, board)
        if why:
            log.warning("BEEVERFORGE_RECORDS_CARD_HELD project=%s — %s", found.project, why)
            return Moved(ok=False, detail=f"the card could not be filed: {why}")
    with semaphore.held(project, timeout=semaphore.TIMEOUT_SECONDS):
        written = file_in_the_context(found, context_repo=found.context_repo,
                                      clone_url=context_url, base=context_base, code=code)
    if not written.ok:
        return Moved(ok=False, detail=f"the records could not be written into "
                                      f"{found.context_repo}: {written.detail} — no card was "
                                      f"filed in {found.project}")
    wrote = not written.existed
    if wrote:
        # A WRITE OF THE RUNNING TURN'S, when there is one (#1016): the records committed into
        # the context repository. A re-run that found them there wrote nothing
        from beeverforge.product import stop

        stop.wrote()
    key = product_key(project)
    for m in found.to_move:
        provenance.record(key, m.dest, by="the factory", source=provenance.MOVED, title=m.title,
                          moved_from=f"{found.code_repo}:{m.source}")
    # THE CARDS THAT CITE THEM FOLLOW, now that the records are where they say: before the card
    # that empties the old folder is filed, and whether or not it can be
    from beeverforge.onboarding import records_cited

    cards = records_cited.correct(project, found.cards, found.former_paths,
                                  repo=found.context_repo, records_dir=found.folder_to,
                                  tracker=tracker, board=board)
    filed = records_card.file(project, found, context_commit=written.ref, tracker=tracker,
                              board=board)
    return Moved(ok=filed.ok, context_commit=written.ref, card=filed.ref, card_url=filed.url,
                 card_existed=filed.existed, existed=bool(written.existed and filed.existed),
                 detail=filed.detail, wrote_the_context=wrote, cards=cards)


# ── the command's driver ────────────────────────────────────────────────────────────────────────

def _tracker_and_board(project) -> tuple[object | None, object | None, str]:
    """`(tracker, board, "")` — the project's, where its card is filed — or `(None, None, why)`.
    A board the project does not have is `None` and files on the tracker alone; one that cannot
    be built is a refusal, as an unreachable tracker is."""
    from beeverforge.adapters import board as boards
    from beeverforge.adapters.tracker import registry as trackers
    from beeverforge.credentials import deployment_tracker_token, tracker_token_for

    try:
        token = tracker_token_for(project) or deployment_tracker_token(project)
        tracker = trackers.build_tracker(project, token=token)
        board = boards.build_board(project, token=token)
    except Exception as exc:  # noqa: BLE001 — said, and `--apply` moves nothing
        why = " ".join(str(exc).split())[:200]
        log.warning("BEEVERFORGE_RECORDS_MOVE_NO_TRACKER project=%s (%s)",
                    getattr(project, "name", "?"), why)
        return None, None, why
    return tracker, board, ""


def move(project, *, apply_it: bool = False) -> tuple[Plan, Moved | None]:
    """`records move`: the plan, read from fresh clones of both repositories — and, with
    `apply_it`, what applying it came to. Every clone is removed before this returns."""
    from beeverforge.adapters.forge.registry import clone_url_for, repo_of
    from beeverforge.credentials import deployment_forge_token, forge_token_for
    from beeverforge.onboarding.propose_manifest import clone_for_proposal, default_branch, scrub
    from beeverforge.product.onboard import context_clone_url

    name = project.name
    docs = (getattr(getattr(project, "product", None), "docs_repo", "") or "").strip()
    code_repo = repo_of(project)
    if not docs:
        return Plan(project=name, code_repo=code_repo, context_repo="", refused=(
            f"{name} names no context repository (`product.docs_repo` in the registry), so its "
            f"design records stay where its manifest declares them — nothing to move")), None
    token = forge_token_for(project) or deployment_forge_token(project) or ""
    code_url = clone_url_for(project, code_repo, token=token)
    context_url = context_clone_url(project, docs)
    code, why = clone_for_proposal(clone_url=code_url)
    if code is None:
        return Plan(project=name, code_repo=code_repo, context_repo=docs, refused=(
            f"could not clone {code_repo} ({' '.join(scrub(why).split())[-200:]})")), None
    context, why = clone_for_proposal(clone_url=context_url,
                                      base=getattr(project.product, "declared_docs_branch", ""))
    try:
        if context is None:
            return Plan(project=name, code_repo=code_repo, context_repo=docs, refused=(
                f"could not clone {docs} ({' '.join(scrub(why).split())[-200:]})")), None
        found = plan(project, code=code, context=context, code_repo=code_repo, context_repo=docs)
        tracker, board, found.no_tracker = ((None, None, "") if found.refused or not found.moves
                                            else _tracker_and_board(project))
        if found.half_done:
            # WHICH HALF IS NOT DONE: the tracker is asked for the card that finishes it
            found.card, found.card_url = _the_card(tracker, found)
        _read_the_cards_that_cite(project, found)
        if not apply_it:
            return found, None
        moved = apply(project, found, code=code, context_url=context_url,
                      context_base=default_branch(context), tracker=tracker, board=board)
        log.info("BEEVERFORGE_RECORDS_MOVED project=%s ok=%s context_commit=%s card=%s — %s",
                 name, moved.ok, moved.context_commit[:12], moved.card or "-", moved.detail)
        return found, moved
    finally:
        shutil.rmtree(code, ignore_errors=True)
        if context is not None:
            shutil.rmtree(context, ignore_errors=True)


def _read_the_cards_that_cite(project, found: Plan) -> None:
    """The open cards that cite the records of `found`, on the plan — or why they are not known: a
    board that could not be read is never a board where no card cites them."""
    from beeverforge.onboarding import records_cited

    if found.refused or not found.former_paths:
        return
    try:
        found.cards = records_cited.open_cards(project, found.former_paths)
    except Exception as exc:  # noqa: BLE001 — said on the plan, and the records still move
        found.cards_unread = " ".join(str(exc).split())[:200] or type(exc).__name__
        log.warning("BEEVERFORGE_RECORDS_CITED_UNREAD project=%s (%s)", found.project,
                    found.cards_unread)


def the_card_that_finishes(project, found: Plan) -> Plan:
    """`found`, a move half done, with the card that takes the records out of the code repository
    — for a reader that has the plan and no tracker (`records where`). The project's tracker is
    built here, and one that cannot be reached leaves the card unknown, never "none"."""
    tracker, _board, found.no_tracker = _tracker_and_board(project)
    found.card, found.card_url = _the_card(tracker, found)
    return found


def _the_card(tracker, found: Plan) -> tuple[str | None, str]:
    """`(ref, url)` of the card filed already, `("", "")` when none is, `(None, "")` when the
    tracker could not be asked — said in the log, and in the dry run as "could not say"."""
    from beeverforge.onboarding import records_card

    if tracker is None:
        return None, ""
    try:
        ref = records_card.existing(tracker)
    except Exception as exc:  # noqa: BLE001 — "could not say" is never "there is none"
        log.warning("BEEVERFORGE_RECORDS_CARD_UNREAD project=%s (%s)", found.project,
                    str(exc)[:160])
        return None, ""
    return (ref, records_card.url_of(tracker, ref)) if ref else ("", "")


def is_this_machine(project) -> bool:
    """Whether `project`'s forge is this machine — its repository somebody's checkout."""
    from beeverforge.onboarding.migrate_folder import is_this_machine as here

    return here(project)


__all__ = ["CONFLICT", "MOVE", "POINTER", "THERE", "Citing", "Move", "Moved", "Plan", "apply",
           "kind_of_file", "manifest_after", "move", "opened_by", "plan", "the_card_that_finishes"]
