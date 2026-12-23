"""`beeverforge records move <project>` moves a project's design records from its code repository
to its product's context repository (T7, MOVE) — the code repository's half as a CARD of that
project.

Decided by the product's architect and the operator: design records are product documents and
live in the product's context repository. SEEN ON A REAL PROJECT'S DRY RUN (2026-12-12): 44 records
cited by 191 files of the code repository — source comments, other documents, the pipeline file,
and 18 test files, several of which OPEN the record files and assert on their text. A raw pull
request that deleted them would have failed its own tests and left the references dangling.
Taking records out of a code repository is a change to that code, so the factory does it as it does
any change: a card, built by the builder, under the project's gates and review.

Driven through the command line against real repositories from the git bed standing for the
forge's remotes, the project's real local tracker and board (`board.db`), and a forge double that
would record any pull request it were asked to open. What is held:

- A DRY RUN BY DEFAULT: every record, where it goes and what cites it — in both repositories — the
  card that will be filed, and the tests that open a moved file, named as failing until adapted;
  nothing written anywhere;
- `--apply`: ONE commit in the context repository, the records in its records folder with their ids
  and file names, each saying where it came from; then ONE CARD in the project, filed through its
  door into the backlog, the Tech Lead's, with the deliverable, every citing file grouped, and
  criteria the gates prove, each with its proof (`proves_with`). The code repository is untouched:
  no branch, no pull request;
- AGAIN: nothing written twice, the card named; until it is delivered the project has its records
  twice, and says which card finishes it;
- A CONFLICT — an id or a name the context repository holds with other words — writes nothing;
- A PROJECT WITH NO CONTEXT REPOSITORY, or whose forge is this machine, is refused;
- WHILE IT IS HALF DONE, a record is read once: Documents and the role's links read the context
  repository's copy, never both.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from tests import the_git_bed
from tests.a_pull_request_awaiting_review_on_each_row import MAINS_SIX
from tests.the_git_bed import a_served_tree

git_bed = the_git_bed.git_bed

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "design_records" / "code"
CONTEXT = {
    ".beeverforge/product.yaml": "product: acme-api\nsources:\n  - acme/api\n",
    "requirements/0003-cancel-an-order.md": "# REQ-0003: Cancel an order\n\nAs ADR-0002 says, "
                                            "an order is cancelled, never deleted.\n",
}
FIRST = "docs/adr/0001-use-a-relational-store.md"
SECOND = "docs/adr/0002-orders-are-never-deleted.md"
TITLE = "Take out the design records that moved to the product's context repository"

#: The live shape: a folder glob, tests that OPEN the records, and citing files of every kind.
LIVE_MANIFEST = ("version: 1\nbase_branch: main\n\n# the design records of this repository\n"
                 "docs:\n  constraints: docs/adr/**\n  guidelines:\n    - CONTRIBUTING.md\n\n"
                 "validate:\n  test: \"true\"\n")
OPENS_ONE = "tests/test_adr_0002_orders.py"
OPENS_FOLDER = "tests/test_every_record_has_a_title.py"
CITES_ONLY = "tests/test_orders.py"
CITING = {
    ".beeverforge/project.yaml": LIVE_MANIFEST,
    OPENS_ONE: ("from pathlib import Path\n\n"
                "RECORD = Path(__file__).parents[1] / \"docs/adr/0002-orders-are-never-deleted.md\""
                "\n\n\ndef test_the_record_says_never():\n"
                "    assert \"never deleted\" in RECORD.read_text()\n"),
    OPENS_FOLDER: ("from pathlib import Path\n\nADR = Path(__file__).parents[1] / \"docs\" / \"adr\""
                   "\n\n\ndef test_every_record_has_a_title():\n"
                   "    assert all(p.read_text().startswith(\"#\") for p in ADR.glob(\"0*.md\"))\n"),
    # A COMMENT NAMING THE PATH CITES IT; only code that holds it in a string opens it
    CITES_ONLY: ("# docs/adr/0001-use-a-relational-store.md: orders keep a relational store\n\n\n"
                 "def test_x():\n    assert 1\n"),
    ".github/workflows/ci.yml": "# the records: docs/adr/0001-use-a-relational-store.md\n"
                                "on: push\n",
    "docs/guide.md": "Read docs/adr/0002-orders-are-never-deleted.md first.\n",
}


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                          text=True).stdout


def _served_files(bed, root: Path, slug: str, files: dict[str, str], *,
                  bare: bool = False) -> Path:
    """A repository holding `files` on `main`, from the git bed — what the forge serves for
    `slug`: the code repository a served tree, the context repository a bare one (the factory
    commits to its `main`)."""
    name = slug.replace("/", "--")
    src = root / f"{name}-src"
    for rel, text in files.items():
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        (src / rel).write_text(text, encoding="utf-8")
    if bare:
        return the_git_bed.a_bare_origin(bed, src, root / f"{name}.git")
    return a_served_tree(bed, src, root / f"{name}.git")


class _Forge:
    """The forge port, recording any pull request it is asked to open — none, now."""

    def __init__(self, remotes: dict[str, Path]):
        self.remotes = remotes
        self.opened: list[dict] = []

    def pr_for_head(self, head, *, repo=""):
        return ""

    def open_pr(self, *, head, base, title, body, repo=""):
        self.opened.append({"head": head, "title": title, "repo": repo})
        return f"https://forge.example/{repo}/pull/{len(self.opened)}"


class _Product:
    """What the fixture built: the forge's remotes, the forge double, and the project's tracker
    and board — the real local rows, one `board.db`."""

    def __init__(self, forge: _Forge, db: Path):
        self.forge, self.remotes, self.db = forge, forge.remotes, db

    def tracker(self):
        from beeverforge.adapters.tracker.local import LocalTracker

        return LocalTracker("acme-api", db_path=self.db)

    def cards(self) -> list:
        from beeverforge.adapters.board_db import connect

        with connect(self.db) as conn:
            return [dict(r) for r in conn.execute(
                "SELECT ref, title FROM cards WHERE project = 'acme-api' ORDER BY ref")]

    def card(self):
        cards = self.cards()
        assert len(cards) == 1, cards
        return self.tracker().get_ticket(f"#{cards[0]['ref']}")


def _cli():
    from beeverforge.cli import app

    return app


@pytest.fixture
def product(tmp_path, monkeypatch, git_bed):
    """`acme-api`, registered by URL, its code repository holding two design records under
    `docs/adr/`, and its context repository; the forge and the clone URLs are doubled, the
    tracker and the board are the real local rows."""
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("BEEVERFORGE_PANEL_URL", "https://factory.example")
    # THE CARD'S RECORD IS KEPT (ADR-0055), and the project's board has the platform's columns
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    from beeverforge.adapters import board as boards
    from beeverforge.adapters.board.local import LocalBoard
    from beeverforge.adapters.board_db import connect
    from beeverforge.adapters.forge import registry as forge_registry
    from beeverforge.adapters.tracker import registry as tracker_registry

    code_files = {p.relative_to(FIXTURE).as_posix(): p.read_text()
                  for p in FIXTURE.rglob("*") if p.is_file()}

    def _make(*, context: dict[str, str] | None = None, docs: str = "acme/docs",
              code: dict[str, str] | None = None) -> _Product:
        remotes = {"acme/api": _served_files(git_bed, tmp_path / "forge", "acme/api",
                                             {**code_files, **(code or {})}),
                   "acme/docs": _served_files(git_bed, tmp_path / "forge", "acme/docs",
                                              CONTEXT if context is None else context,
                                              bare=True)}
        forge = _Forge(remotes)
        built = _Product(forge, tmp_path / "board.db")
        with connect(built.db, write=True) as conn:
            for position, (key, column) in enumerate(MAINS_SIX):
                conn.execute("INSERT INTO columns(project, key, name, position) VALUES (?,?,?,?)",
                             ("acme-api", key, column, position))
        monkeypatch.setattr(forge_registry, "build_forge", lambda *a, **kw: forge)
        monkeypatch.setattr(
            forge_registry, "clone_url_for",
            lambda project, repo="", **kw: str(remotes.get(repo, tmp_path / "nowhere.git")))
        # the source manifest is read through `resolve_repo_path`, which asks `_authenticated`;
        # the requirements publication reads it after a card action, so point it at the fake
        # remotes instead of the real forge URL.
        from beeverforge import factory as factory_module

        monkeypatch.setattr(
            factory_module, "_authenticated",
            lambda project, url, token="":
            str(remotes["acme/api"]) if url.endswith("/acme/api.git") else url)
        monkeypatch.setattr(tracker_registry, "build_tracker",
                            lambda project, **kw: built.tracker())
        monkeypatch.setattr(boards, "build_board",
                            lambda project, **kw: LocalBoard(built.tracker()))
        out = CliRunner().invoke(_cli(), ["project", "add", "acme-api",
                                          "https://github.com/acme/api.git"])
        assert out.exit_code == 0, out.output
        if docs:
            from beeverforge.registry import ProjectRegistry

            ProjectRegistry().set_docs_repo("acme-api", docs)
        return built

    return _make


def _move(*args: str):
    return CliRunner().invoke(_cli(), ["records", "move", "acme-api", *args])


def _head(remote: Path, ref: str = "main") -> str:
    return _git(remote, "rev-parse", ref).strip()


def _branches(remote: Path) -> list[str]:
    return _git(remote, "branch", "--list", "--format=%(refname:short)").split()


# ── 1. the dry run ─────────────────────────────────────────────────────────────────────────────

def test_the_dry_run_names_every_record_where_it_goes_and_what_cites_it_and_writes_nothing(
        product):
    built = product()
    code, docs = built.remotes["acme/api"], built.remotes["acme/docs"]
    before = (_head(code), _head(docs))

    out = _move()

    assert out.exit_code == 0, out.output
    said = out.output
    assert f"{FIRST} → design-records/0001-use-a-relational-store.md" in said
    assert f"{SECOND} → design-records/0002-orders-are-never-deleted.md" in said
    # WHAT CITES EACH, in both repositories
    assert "acme/api: src/orders.py" in said and "acme/api: README.md" in said
    assert f"acme/api: {SECOND}" in said, "a record citing another one is not named"
    assert "acme/docs: requirements/0003-cancel-an-order.md" in said
    assert "docs/adr/README.md" in said and "docs.records: context" in said
    # THE CARD THAT WILL TAKE THEM OUT OF THE CODE REPOSITORY, said before anything is written
    assert f"`--apply` files ONE card in acme-api for the builder: \"{TITLE}\"" in said
    assert "Dry run: nothing was written" in said
    assert (_head(code), _head(docs)) == before, "a dry run wrote"
    assert built.forge.opened == [] and built.cards() == [], "a dry run filed"


def test_the_dry_run_names_the_tests_that_open_a_moved_file_as_failing_until_adapted(product):
    built = product(code=CITING)

    out = _move()

    assert out.exit_code == 0, out.output
    said = out.output
    assert "! tests that open a moved file — these will fail until adapted (2):" in said, said
    assert f"      {OPENS_ONE} — opens {SECOND}" in said, said
    assert f"      {OPENS_FOLDER} — opens docs/adr/" in said, said
    assert f"  tests that only mention one (1): {CITES_ONLY}" in said, said
    assert "  source files (1): src/orders.py" in said, said
    assert "  documents (2): README.md, docs/guide.md" in said, said
    assert "  configuration (1): .github/workflows/ci.yml" in said, said
    # THE RECORDS THEMSELVES LEAVE: a record citing another one is not a file to adapt
    assert "documents (3)" not in said and built.cards() == []


# ── 2. apply: the context, then ONE card ───────────────────────────────────────────────────────

def test_apply_files_the_records_and_one_card_with_criteria_the_gates_prove(product):
    from beeverforge.adapters.board.local import LocalBoard
    from beeverforge.contracts import Manifest
    from beeverforge.product import readiness
    from beeverforge.util import yaml_io

    built = product(code=CITING)
    code, docs = built.remotes["acme/api"], built.remotes["acme/docs"]
    code_main, docs_main = _head(code), _head(docs)

    out = _move("--apply")

    assert out.exit_code == 0, out.output
    # THE CONTEXT: one commit, by the factory, the records there with where they came from
    assert _git(docs, "rev-list", "--count", f"{docs_main}..main").strip() == "1"
    for path in (FIRST, SECOND):
        moved = _git(docs, "show", f"main:design-records/{Path(path).name}")
        assert moved.startswith(f'---\nmoved_from: "acme/api:{path}@{code_main[:12]}"\n---\n\n')
        assert moved.endswith((FIXTURE / path).read_text()), "the record's words changed"
    # THE CODE REPOSITORY IS NOT TOUCHED BY THE COMMAND: no push, no branch, no pull request
    assert _head(code) == code_main and _branches(code) == ["main"]
    assert built.forge.opened == []
    # ONE CARD, the Tech Lead's, filed through its door into the backlog
    card = built.card()
    assert card.title == TITLE
    assert f"✓ filed in acme-api: card {card.id}" in out.output, out.output
    assert (LocalBoard(built.tracker()).columns() or {}).get(card.id.lstrip("#")) == "Backlog"
    # …AND THE DOOR SAYS SO: its record holds the filing, by the Tech Lead, into the backlog (a
    # local card is born in the backlog, so the column alone cannot tell the door was gone through)
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.lifecycle import record

    filed = [r for r in record.read(record.keyed_sink(), "acme-api", canonical_ref(card.id)).rows
             if r.event == "filed"]
    assert [(r.by, r.facts.get("column")) for r in filed] == [("tech-lead", "backlog")], filed
    assert card.delivers == "code" and card.deliverable == "code"
    assert card.waits_decided is not None and card.waits_decided.by == "tech-lead"
    assert card.depends_on == []
    # THE DELIVERABLE: remove the records, leave the pointer, make the manifest follow
    assert "acme/docs" in card.objective and "docs.records: context" in card.objective
    assert "**The pointer file**, `docs/adr/README.md`, with these words:" in card.context
    body = card.raw
    for path in (FIRST, SECOND):
        assert f"\n{path}\n" in body, "a file to remove is not named"
    assert "replace `constraints: docs/adr/**` with `records: context`" in body
    assert "`acme/docs`: `design-records/0002-orders-are-never-deleted.md`" in body, "no pointer"
    # EVERY CITING FILE, GROUPED, each test that opens a moved file named with what it opens
    assert f"`{OPENS_ONE}` — opens `{SECOND}`" in body
    assert f"`{OPENS_FOLDER}` — opens `docs/adr/`" in body
    for path in (CITES_ONLY, "src/orders.py", "README.md", "docs/guide.md",
                 ".github/workflows/ci.yml"):
        assert f"`{path}`" in body, path
    # CRITERIA THE GATES PROVE, each with its proof
    assert [c.verified_by for c in card.acceptance_criteria] == [
        "gate:test", "a new test", "a new test"]
    assert "test suite passes" in card.acceptance_criteria[0].text
    assert "refers to a moved path" in card.acceptance_criteria[1].text
    assert "pointer" in card.acceptance_criteria[2].text
    # …SO NOTHING STOPS IT FROM STARTING: the start check reads it as a code card it can prove
    manifest = Manifest.model_validate(yaml_io.load(LIVE_MANIFEST))
    stops = [p.kind for p in readiness.readiness(card, gates=readiness.gates_of(manifest))
             if p.kind in readiness.START_BLOCKS]
    assert stops == [], stops
    assert not readiness.is_a_document_card(card, readiness.docs_folders(manifest))


def test_the_card_is_written_in_the_projects_language_and_reads_back_the_same(product):
    from beeverforge.adapters.tracker.parse import parse_ticket_body
    from beeverforge.onboarding import move_records, records_card

    built = product(code=CITING)
    found = _planned(built)

    body = records_card.body(found, context_commit="a" * 40, language="pt-BR")
    card = parse_ticket_body(id="#1", title=records_card.title("pt-BR"), body=body,
                             repo="acme/api")

    assert "## Objetivo" in body and "## Critérios de aceitação" in body
    assert "repositório de contexto" in card.objective
    assert [c.verified_by for c in card.acceptance_criteria] == [
        "gate:test", "a new test", "a new test"]
    assert card.delivers == "code" and len(records_card.title("pt-BR")) <= 80
    assert records_card.title("en") == TITLE and len(TITLE) <= 80
    assert isinstance(found, move_records.Plan)


def _planned(built: _Product):
    """The plan, read from fresh clones of both remotes — what the command reads."""
    import tempfile

    from beeverforge.onboarding import move_records
    from beeverforge.registry import ProjectRegistry

    where = Path(tempfile.mkdtemp(prefix="plan-", dir=built.db.parent))
    code, context = where / "code", where / "context"
    _git(where, "clone", "-q", str(built.remotes["acme/api"]), str(code))
    _git(where, "clone", "-q", str(built.remotes["acme/docs"]), str(context))
    return move_records.plan(ProjectRegistry().get("acme-api"), code=code, context=context,
                             code_repo="acme/api", context_repo="acme/docs")


# ── 3. again, and until the card is delivered ──────────────────────────────────────────────────

def test_again_files_nothing_twice_and_names_the_card(product):
    built = product()
    docs = built.remotes["acme/docs"]
    assert _move("--apply").exit_code == 0
    docs_after = _head(docs)
    card = built.card()

    again = _move("--apply")

    assert again.exit_code == 0, again.output
    assert _head(docs) == docs_after, "the records were committed twice"
    assert len(built.cards()) == 1, "a second card was filed"
    assert "(already there, as it is)" in again.output
    assert f"· the card that takes them out of acme/api is filed already: {card.id}" in \
        again.output, again.output

    # THE DRY RUN SAYS THE HALF-DONE STATE, AND NAMES THE CARD THAT FINISHES IT
    dry = _move()
    assert "! HALF DONE: every record below is in acme/docs already" in dry.output
    assert "the project has them twice" in dry.output
    assert f"Not done: card {card.id} takes them out of acme/api" in dry.output, dry.output


def test_once_the_card_is_delivered_there_is_nothing_to_move(product):
    built = product()
    code, docs = built.remotes["acme/api"], built.remotes["acme/docs"]
    assert _move("--apply").exit_code == 0
    docs_after = _head(docs)
    # WHAT THE CARD DELIVERS, merged by its pull request: the records gone, the manifest following
    _git(code, "rm", "-q", FIRST, SECOND)
    manifest = code / ".beeverforge" / "project.yaml"
    manifest.write_text(manifest.read_text().replace("  constraints: docs/adr/*.md\n",
                                                     "  records: context\n"))
    _git(code, "add", "-A")
    _git(code, "-c", "user.email=b@b", "-c", "user.name=b", "commit", "-q", "-m", "delivered")

    after = _move()
    assert after.exit_code == 0 and "no design record" in after.output, after.output
    assert _move("--apply").exit_code == 0 and _head(docs) == docs_after
    assert len(built.cards()) == 1


# ── 4. a move whose card could not be filed ────────────────────────────────────────────────────

def test_a_move_whose_card_was_not_filed_says_it_holds_them_twice_and_a_rerun_ends_it(
        product, monkeypatch):
    from beeverforge.adapters.tracker.local import LocalTracker

    built = product()
    docs = built.remotes["acme/docs"]
    before = _head(docs)
    real = LocalTracker.create_ticket

    def refused(self, **kw):
        raise RuntimeError("the tracker refused the card")

    monkeypatch.setattr(LocalTracker, "create_ticket", refused)

    out = _move("--apply")

    # THE END SAYS WHAT WAS WRITTEN WHERE, AND WHAT IS NOT DONE
    assert out.exit_code == 1, out.output
    assert f"✓ written: 2 record(s) into acme/docs, `design-records/`, at {_head(docs)[:12]}" \
        in out.output
    assert "✗ not done: the card could not be filed" in out.output, out.output
    assert "the tracker refused the card" in out.output
    assert "acme/api still holds the 2 record(s), so the project has them twice" in out.output
    assert "records move acme-api --apply` again to finish" in out.output
    assert _git(docs, "rev-list", "--count", f"{before}..main").strip() == "1"

    # THE DRY RUN SAYS THE HALF-DONE STATE AS SUCH, never as a fresh move
    dry = _move()
    assert dry.exit_code == 0
    assert "! HALF DONE: every record below is in acme/docs already" in dry.output
    assert "Not done: no card takes them out of acme/api — `--apply` files it" in dry.output

    # A RE-RUN FINISHES IT: nothing written twice, the card filed once
    monkeypatch.setattr(LocalTracker, "create_ticket", real)
    done = _move("--apply")
    assert done.exit_code == 0, done.output
    assert _git(docs, "rev-list", "--count", f"{before}..main").strip() == "1", "written twice"
    assert "· acme/docs holds the 2 record(s) already" in done.output
    assert f"✓ filed in acme-api: card {built.card().id}" in done.output


def test_a_board_that_would_start_the_card_by_itself_holds_it_before_anything_is_written(
        product, monkeypatch):
    """ASKED BEFORE THE CONTEXT IS WRITTEN: a card born in the pickup column would be built with
    nobody queueing it (ADR-0019 §5), and a move that cannot file its card must not leave the
    project holding its records twice."""
    from beeverforge.adapters.board import base

    built = product()
    code, docs = built.remotes["acme/api"], built.remotes["acme/docs"]
    before = (_head(code), _head(docs))
    monkeypatch.setattr(base, "intake_held", lambda tracker, board: base.Intake(
        column="To Do", queue="To Do", queued=True))

    out = _move("--apply")

    assert out.exit_code == 1, out.output
    assert "✗ nothing was moved: the card could not be filed" in out.output, out.output
    assert "born in 'To Do', the column the factory picks work up from" in out.output, out.output
    assert (_head(code), _head(docs)) == before and built.cards() == []


def test_a_tracker_that_cannot_be_built_moves_nothing(product, monkeypatch):
    from beeverforge.adapters.tracker import registry as tracker_registry

    built = product()
    code, docs = built.remotes["acme/api"], built.remotes["acme/docs"]
    before = (_head(code), _head(docs))

    def unknown(project, **kw):
        raise ValueError("unknown tracker 'nowhere'")

    monkeypatch.setattr(tracker_registry, "build_tracker", unknown)

    out = _move("--apply")

    assert out.exit_code == 1, out.output
    assert "✗ nothing was moved: the project's tracker could not be reached (unknown tracker " \
           "'nowhere'), and the card that takes the records out of acme/api is filed there" \
        in out.output, out.output
    assert (_head(code), _head(docs)) == before and built.cards() == []


# ── 5. a conflict, and the projects that are refused ──────────────────────────────────────────

@pytest.mark.parametrize("held,said", [
    ("design-records/0001-another-decision.md", "its id is taken"),
    ("design-records/0001-use-a-relational-store.md", "with other words"),
])
def test_a_record_the_context_holds_with_other_words_stops_everything(product, held, said):
    built = product(context={**CONTEXT, held: "# ADR-0001: Other\n"})
    docs, code = built.remotes["acme/docs"], built.remotes["acme/api"]
    before = (_head(code), _head(docs))

    dry = _move()
    assert "CONFLICT: " in dry.output and said in dry.output and held in dry.output

    out = _move("--apply")
    assert out.exit_code == 1 and "nothing was moved" in out.output
    assert (_head(code), _head(docs)) == before and built.cards() == []


def test_a_project_with_no_context_repository_is_refused_in_one_sentence(product):
    built = product(docs="")
    out = _move("--apply")
    assert out.exit_code == 1 and "names no context repository" in out.output
    assert built.cards() == [] and built.forge.opened == []


@pytest.mark.parametrize("text,why", [
    ("version: 1\ndocs: {constraints: docs/adr/*.md}\nvalidate:\n  test: 'true'\n", "no `docs:`"),
    ("version: 1\nvalidate:\n  test: 'true'\n", "no `docs:`"),
])
def test_a_manifest_the_command_cannot_edit_is_said(text, why):
    from beeverforge.onboarding.move_records import manifest_after

    edited, said = manifest_after(text)
    assert edited == "" and said


def test_the_manifest_edit_changes_only_where_the_records_are():
    from beeverforge.onboarding.move_records import manifest_after

    text = ("version: 1\n# keep me\ndocs:\n  constraints: docs/adr/*.md   # the ADRs\n"
            "  guidelines:\n    - CONTRIBUTING.md\nvalidate:\n  test: 'true'\n")
    edited, said = manifest_after(text)
    assert said == "" and edited == text.replace("  constraints: docs/adr/*.md   # the ADRs\n",
                                                 "  records: context\n")


def test_each_moved_record_is_recorded_as_moved_and_from_where(product, tmp_path):
    built = product()
    assert _move("--apply").exit_code == 0
    from beeverforge.product.documents import provenance
    from beeverforge.product.key import product_key
    from beeverforge.registry import ProjectRegistry

    lines = provenance.read(product_key(ProjectRegistry().get("acme-api")))
    line = lines["design-records/0002-orders-are-never-deleted.md"]
    assert line["source"] == "moved" and line["moved_from"] == f"acme/api:{SECOND}"
    del built, tmp_path


def test_a_project_whose_forge_is_this_machine_is_refused_and_its_checkout_untouched(
        tmp_path, monkeypatch, git_bed):
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    code_files = {p.relative_to(FIXTURE).as_posix(): p.read_text()
                  for p in FIXTURE.rglob("*") if p.is_file()}
    checkout = _served_files(git_bed, tmp_path, "someone/app", code_files)
    before = _git(checkout, "for-each-ref")
    assert CliRunner().invoke(_cli(), ["project", "add", "acme-api", str(checkout)]).exit_code == 0

    out = _move("--apply")

    assert out.exit_code == 2 and "checkout on this machine" in out.output
    assert _git(checkout, "for-each-ref") == before and (checkout / FIRST).is_file()


# ── 6. a file it cannot read ───────────────────────────────────────────────────────────────────

ALIASED = "version: 1\nanchor: &a [1]\nagain: *a\ndocs:\n  constraints: docs/adr/*.md\n"


def test_a_manifest_it_cannot_read_refuses_the_move_by_name_and_writes_nothing(product):
    built = product(code={".beeverforge/project.yaml": ALIASED})
    code, docs = built.remotes["acme/api"], built.remotes["acme/docs"]
    before = (_head(code), _head(docs))

    for args in ((), ("--apply",)):
        out = _move(*args)
        assert out.exit_code == 1, out.output
        assert "`.beeverforge/project.yaml` of acme/api could not be read" in out.output
        assert "an anchor (`&a`, line 2)" in out.output and "nothing to plan from" in out.output
    assert (_head(code), _head(docs)) == before and built.cards() == []


def test_a_product_file_it_cannot_read_refuses_the_move_by_name_and_writes_nothing(product):
    built = product(context={**CONTEXT, ".beeverforge/product.yaml": "product: &p acme-api\n"
                                                                    "again: *p\n"})
    code, docs = built.remotes["acme/api"], built.remotes["acme/docs"]
    before = (_head(code), _head(docs))

    out = _move("--apply")

    assert out.exit_code == 1, out.output
    assert "acme/docs's `.beeverforge/product.yaml` could not be read" in out.output
    assert "an anchor (`&p`, line 1)" in out.output
    assert (_head(code), _head(docs)) == before and built.cards() == []


def test_the_manifest_edit_refuses_a_manifest_it_cannot_read_by_saying_so():
    from beeverforge.onboarding.move_records import manifest_after

    edited, said = manifest_after(ALIASED)
    assert edited == "" and said.startswith("it cannot be read:") and "`&a`" in said


# ── 7. while it is half done, a record is read once ───────────────────────────────────────────

def test_a_record_in_both_places_is_listed_once_in_documents_and_linked_to_the_context(
        tmp_path, monkeypatch):
    """Until the card is delivered the code repository still declares and holds the records, and
    the context repository's records folder holds them too. The builder reads a record once, from
    the context (`orchestrator/context.py`, REPLACED); Documents and the role's links do the same."""
    from types import SimpleNamespace

    from beeverforge.product import design_records, documents_view, links
    from beeverforge.product.documents import provenance
    from beeverforge.product.documents.store import Store

    monkeypatch.setattr(provenance, "_where", lambda key: tmp_path / "provenance.json")
    monkeypatch.setattr("beeverforge.adapters.tracker.local.panel_url",
                        lambda: "https://factory.example")
    store = Store("repo:acme/docs", root=tmp_path / "documents")
    moved = "design-records/0002-orders-are-never-deleted.md"
    store.update_index({moved: {"size": 10, "type": "markdown", "readable": True,
                                "audience": "internal", "title": "Orders are never deleted"},
                        "notes/runbook.md": {"size": 5, "type": "markdown", "readable": True,
                                             "audience": "internal", "title": "Runbook"}},
                       checked_at="2026-12-12T09:00:00+00:00")
    code = tmp_path / "code"
    for rel in (FIRST, SECOND):
        (code / rel).parent.mkdir(parents=True, exist_ok=True)
        (code / rel).write_text((FIXTURE / rel).read_text())
    listed = design_records.listed(SimpleNamespace(name="acme"),
                                   source=design_records.Source(code, "docs/adr/**"))
    assert {r["path"] for r in listed[0]} == {FIRST, SECOND}

    found = documents_view.product_documents(
        SimpleNamespace(name="acme"), store=store, uses=documents_view.Uses(), provenance={},
        records=listed, records_dir="design-records")

    numbers = [d["number"] for d in found["documents"] if d["kind"] == "design_record"]
    assert sorted(numbers) == ["ADR-0001", "ADR-0002"], found["documents"]
    second = next(d for d in found["documents"] if d["number"] == "ADR-0002")
    assert second["path"] == moved and second["read_only"] is False, second
    asked = documents_view.product_documents(
        SimpleNamespace(name="acme"), store=store, uses=documents_view.Uses(), provenance={},
        q="ADR-0002", records=listed, records_dir="design-records")
    assert [d["path"] for d in asked["documents"]] == [moved], asked["documents"]

    monkeypatch.setattr(documents_view, "_store", lambda p: store)
    monkeypatch.setattr(documents_view, "_records_dir", lambda p: "design-records")
    monkeypatch.setattr(design_records, "listed", lambda p, **_k: listed)
    held = links.records_of(SimpleNamespace(name="acme"))
    assert held[2] == documents_view.doc_id(moved) and held[1].startswith("rec-"), held


# ── 8. only records move; what can be written over is asked again at the write ────────────────

def _commit(repo: Path, message: str) -> None:
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.email=b@b", "-c", "user.name=b", "-c", "commit.gpgsign=false",
         "commit", "-q", "-m", message)


def _push_to_the_context(built: _Product, files: dict[str, str], *,
                         links: dict[str, str] | None = None) -> str:
    """A change somebody else pushes to the context repository: a clone, the files, a push."""
    import tempfile

    where = Path(tempfile.mkdtemp(prefix="someone-", dir=built.db.parent)) / "docs"
    _git(built.db.parent, "clone", "-q", str(built.remotes["acme/docs"]), str(where))
    for rel, text in files.items():
        (where / rel).parent.mkdir(parents=True, exist_ok=True)
        (where / rel).write_text(text)
    for rel, target in (links or {}).items():
        (where / rel).parent.mkdir(parents=True, exist_ok=True)
        (where / rel).symlink_to(target)
    _commit(where, "somebody else's change")
    _git(where, "push", "-q", "origin", "HEAD:main")
    return _head(built.remotes["acme/docs"])


def test_only_numbered_records_move_and_the_folders_own_files_are_left_where_they_are(product):
    """THE FOLDER'S INDEX IS NO RECORD. Moved as one, it wrote over the context repository's own
    index (which the listing of records skips, so nothing compared them), and a re-run never saw
    the move as half done."""
    built = product(code={**CITING,
                          "docs/adr/README.md": f"# Decisions\n\n- {FIRST}\n- {SECOND}\n",
                          "docs/adr/template.md": "# ADR-NNNN: Title\n",
                          "docs/adr/how-we-decide.md": "# How we decide\n"},
                    context={**CONTEXT, "design-records/README.md": "# Our index\n"})
    docs = built.remotes["acme/docs"]

    dry = _move()

    assert "docs/adr/README.md → " not in dry.output, dry.output
    assert "left where it is: docs/adr/README.md — the folder's own index, not a numbered " \
           "record; the pointer file takes its place" in dry.output, dry.output
    assert "left where it is: docs/adr/how-we-decide.md — not a numbered record" in dry.output
    assert "left where it is: docs/adr/template.md — the folder's own" in dry.output
    assert "2 design record(s) of acme/api" in dry.output

    out = _move("--apply")

    assert out.exit_code == 0, out.output
    assert _git(docs, "show", "main:design-records/README.md") == "# Our index\n", \
        "the context repository's own index was written over"
    body = built.card().raw
    assert "\ndocs/adr/README.md\n" not in body and "\ndocs/adr/how-we-decide.md\n" not in body
    assert "`docs/adr/how-we-decide.md`" in body, "the card does not say what is left"
    assert "! HALF DONE" in _move().output, "a re-run does not see the move as half done"


def test_a_record_that_appeared_in_the_context_after_the_plan_is_never_written_over(product):
    """THE WRITE ASKS AGAIN. The plan compared the records with what the context repository held
    when it was read; one pushed there before the write is a conflict at the write, and nothing is
    committed or filed."""
    from beeverforge.adapters.board.local import LocalBoard
    from beeverforge.onboarding import move_records
    from beeverforge.registry import ProjectRegistry

    built = product()
    found = _planned(built)
    assert not found.conflicts and len(found.to_move) == 2
    theirs = _push_to_the_context(
        built, {"design-records/0002-orders-are-never-deleted.md": "# Theirs\n"})
    code = next(Path(p) for p in built.db.parent.glob("plan-*/code"))

    moved = move_records.apply(ProjectRegistry().get("acme-api"), found, code=code,
                               context_url=str(built.remotes["acme/docs"]), context_base="main",
                               tracker=built.tracker(), board=LocalBoard(built.tracker()))

    assert not moved.ok and not moved.context_commit, moved
    assert "design-records/0002-orders-are-never-deleted.md" in moved.detail
    assert "with other words" in moved.detail, moved.detail
    assert _head(built.remotes["acme/docs"]) == theirs, "the record was written over"
    assert built.cards() == []


def test_a_record_that_is_a_link_stops_the_move_and_is_named(product, tmp_path):
    """A RECORD THAT IS A SYMBOLIC LINK IS NEVER FOLLOWED: read as a record it would copy a file of
    the host into the context repository."""
    secret = tmp_path / "host-secret.txt"
    secret.write_text("NOT A RECORD OF THIS PRODUCT, though it names ADR-0001\n")
    built = product()
    code = built.remotes["acme/api"]
    (code / "docs" / "adr" / "0003-a-link.md").symlink_to(secret)
    _commit(code, "a record that is a link")
    before = _head(built.remotes["acme/docs"])

    dry = _move()
    out = _move("--apply")

    said = "docs/adr/0003-a-link.md → design-records/0003-a-link.md — CONFLICT: it is a " \
           "symbolic link"
    assert said in dry.output, dry.output
    assert "acme/api: docs/adr/0003-a-link.md" not in dry.output, "a link was read for citations"
    assert out.exit_code == 1 and "nothing was moved" in out.output, out.output
    assert _head(built.remotes["acme/docs"]) == before and built.cards() == []


def test_a_records_folder_of_the_context_that_is_a_link_refuses_the_move(product, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    built = product(context={".beeverforge/product.yaml": CONTEXT[".beeverforge/product.yaml"]})
    _push_to_the_context(built, {}, links={"design-records": str(outside)})

    dry = _move()
    out = _move("--apply")

    assert dry.exit_code == 1 and "✗ `design-records/` of acme/docs is a symbolic link — " \
        "nothing is moved through a link; make it a folder of the repository first" in dry.output
    assert out.exit_code == 1, out.output
    assert "`design-records/` of acme/docs is a symbolic link" in out.output, out.output
    assert list(outside.iterdir()) == [] and built.cards() == []


def test_a_records_folder_that_became_a_link_after_the_plan_is_refused_at_the_write(
        product, tmp_path):
    from beeverforge.adapters.board.local import LocalBoard
    from beeverforge.onboarding import move_records
    from beeverforge.registry import ProjectRegistry

    outside = tmp_path / "outside"
    outside.mkdir()
    built = product()
    found = _planned(built)
    theirs = _push_to_the_context(built, {}, links={"design-records": str(outside)})
    code = next(Path(p) for p in built.db.parent.glob("plan-*/code"))

    moved = move_records.apply(ProjectRegistry().get("acme-api"), found, code=code,
                               context_url=str(built.remotes["acme/docs"]), context_base="main",
                               tracker=built.tracker(), board=LocalBoard(built.tracker()))

    assert not moved.ok and "`design-records/` of acme/docs is a symbolic link now" in \
        moved.detail, moved
    assert list(outside.iterdir()) == [] and _head(built.remotes["acme/docs"]) == theirs
    assert built.cards() == []


# ── 9. a card whose words were not written ─────────────────────────────────────────────────────

def test_a_card_filed_whose_words_were_not_written_is_written_whole_on_the_rerun(
        product, monkeypatch):
    """THE FILING SUCCEEDED AND THE CARD'S WRITE DID NOT: a tracker that created the card and then
    failed. The re-run finds that card by its title and writes its words through its door — one
    card, whole — never a second card, nor one left as it was."""
    from beeverforge.adapters.tracker.local import LocalTracker

    built = product(code=CITING)
    real = LocalTracker.create_ticket

    def half(self, *, title, body, **kw):
        real(self, title=title, body="", **kw)
        raise RuntimeError("the card's words could not be written")

    monkeypatch.setattr(LocalTracker, "create_ticket", half)
    first = _move("--apply")
    assert first.exit_code == 1 and "the card's words could not be written" in first.output
    assert len(built.cards()) == 1 and built.card().acceptance_criteria == []

    monkeypatch.setattr(LocalTracker, "create_ticket", real)
    again = _move("--apply")

    assert again.exit_code == 0, again.output
    card = built.card()
    assert [c.verified_by for c in card.acceptance_criteria] == [
        "gate:test", "a new test", "a new test"], card.raw
    assert card.delivers == "code" and f"`{OPENS_ONE}` — opens `{SECOND}`" in card.raw
    assert "its words were not the card's, and were written again" in again.output, again.output


def test_a_card_the_board_did_not_place_is_filed_and_says_so(product):
    from beeverforge.adapters.board_db import connect

    built = product()
    with connect(built.db, write=True) as conn:
        conn.execute("DELETE FROM columns WHERE project = 'acme-api'")

    out = _move("--apply")

    assert out.exit_code == 0, out.output
    assert f"✓ filed in acme-api: card {built.card().id}" in out.output
    assert "! it is filed and was not placed in" in out.output and "place it there" in out.output


def test_a_rerun_that_could_not_write_the_cards_words_says_it_is_not_done(product, monkeypatch):
    from beeverforge.adapters.tracker.local import LocalTracker

    built = product()
    real = LocalTracker.create_ticket

    def half(self, *, title, body, **kw):
        real(self, title=title, body="", **kw)
        raise RuntimeError("the card's words could not be written")

    monkeypatch.setattr(LocalTracker, "create_ticket", half)
    assert _move("--apply").exit_code == 1
    monkeypatch.setattr(LocalTracker, "create_ticket", real)

    def refused(self, ref, body):
        raise RuntimeError("the tracker refused the edit")

    monkeypatch.setattr(LocalTracker, "update_body", refused)
    again = _move("--apply")

    assert again.exit_code == 1, again.output
    assert "✗ not done: card #1 is filed and its words could not be written" in again.output
    assert len(built.cards()) == 1 and built.card().acceptance_criteria == []


def test_the_card_is_written_for_a_project_whose_language_is_european_portuguese():
    """`pick` was handed the whole table and raised: a project in pt-PT could not be moved at all."""
    from beeverforge.onboarding import records_card

    written = records_card.title("pt-PT")

    assert written and written in records_card.titles(), "a second run would file a second card"
    assert records_card.titles()[:2] == (records_card.title("en"), records_card.title("pt-BR"))
