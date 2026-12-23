"""A project's requirements are published through the metrics/event sink (#1180).

A READER OF THE SINK COULD NOT FOLLOW A REQUIREMENT FROM ACCEPTED TO DELIVERED without asking
the deployment: the board, the work-item history and delivery were published, and the product's
requirements were not. The requirements read model now goes through the sink once, when it
changes, by the rules of `observability/publication.py`:

  · one row per requirement, keyed by its number, carrying its number, title, status, live flag,
    superseded_by and the cards filed for it (`ref`, `stage`, `closed`) plus `not_filed` — never
    its text, decisions, evidence, requester or the fronts left out;
  · only changed rows land; a round with no change publishes nothing;
  · an unreadable corpus publishes the `unreadable` marker, never no requirements; an unreadable
    board publishes each requirement with `filed.cards: null`;
  · a requirement that leaves the corpus is published once with `removed: true`;
  · a publication the sink did not take is offered again and the state is saved only once it
    landed; a round stopped halfway remembers nothing for the rows it did not reach; a held lock
    leaves the read to the holder;
  · a sink that does not take the model is given nothing and the corpus is not read for it.

WHAT IS REAL. A corpus written in a real git repository and read through the product's loader, a
real local board and local tracker with cards citing their requirements in `## Source`, the
scheduled activity and the after-action path. A fake clock and a fake sink (no test waits on real
time).
"""

from __future__ import annotations

import asyncio
import fcntl
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest

from beeverforge.observability import publication
from beeverforge.observability import requirements_publication as rp
from beeverforge.observability.publication import Publication
from beeverforge.product.authoring import render_requirement
from beeverforge.product.corpus import Requirement
from beeverforge.product.role import RequirementDraft
from tests import the_git_bed

git_bed = the_git_bed.git_bed

T0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
NAME = "acme"
DOCS = "acme/docs"


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now


class Sink:
    """A sink that takes `requirements` — and remembers every publication it was given."""

    def __init__(self, *, takes: bool = True, lands: bool = True) -> None:
        self.given: list[Publication] = []
        self._takes = takes
        self.lands = lands

    def takes(self, model: str) -> bool:
        return self._takes and model == rp.MODEL

    def publish(self, pub: Publication) -> bool:
        self.given.append(pub)
        return self.lands

    def rows(self) -> list:
        return [row for pub in self.given for row in pub.rows]


def _requirement(number: int, title: str, *, status: str = "accepted",
                 why: str = "the client asked") -> str:
    text = render_requirement(RequirementDraft(title=title, why=why, must_be_true=["it holds"]),
                              number=number)
    return text.replace("- **Status:** proposed", f"- **Status:** {status}")


def _file(number: int, title: str) -> str:
    slug = "".join(c.lower() if c.isalnum() else "-" for c in title).strip("-")
    return f"requirements/{number:04d}-{slug}.md"


def _git(*args: str, cwd: Path | None = None) -> str:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True,
                          check=True).stdout


@pytest.fixture(scope="module")
def context_source(tmp_path_factory) -> Path:
    """The corpus files the context repository serves, one source for the whole module."""
    seed = tmp_path_factory.mktemp("requirements-context")
    (seed / ".beeverforge").mkdir()
    (seed / ".beeverforge" / "product.yaml").write_text(
        f"product: {NAME}\nsources: [{NAME}]\n", encoding="utf-8")
    files = {
        _file(1, "Monthly close"): _requirement(1, "Monthly close", status="accepted"),
        _file(2, "Export to CSV"): _requirement(2, "Export to CSV", status="proposed"),
        _file(3, "Observed totals"): _requirement(3, "Observed totals", status="observed"),
        _file(4, "Old report"): _requirement(4, "Old report", status="superseded-by 0001"),
    }
    for rel, text in files.items():
        target = seed / "requirements" / Path(rel).name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    return seed


def _bare_context(git_bed, tmp_path: Path, source: Path) -> Path:
    return the_git_bed.a_bare_origin(git_bed, source, tmp_path / "context")


def _push(bare: Path, tmp_path: Path, edit) -> None:
    work = tmp_path / f"edit-{len(list(tmp_path.glob('edit-*')))}"
    _git("clone", "-q", "--no-local", str(bare), str(work))
    edit(work)
    _git("-c", "user.email=t@t", "-c", "user.name=t", "add", "-A", cwd=work)
    _git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "edit", cwd=work)
    _git("push", "-q", "origin", "main", cwd=work)


@pytest.fixture
def world(tmp_path, monkeypatch, git_bed, context_source):
    """A registered local project, its real local board, and a real corpus in a git repository."""
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "worktree")
    for var in ("BEEVERFORGE_PANEL_TOKEN", "BEEVERFORGE_PANEL_TOKENS",
                "BEEVERFORGE_PRODUCT_TOKEN", "BEEVERFORGE_PRODUCT_TOKENS"):
        monkeypatch.delenv(var, raising=False)
    (tmp_path / "repo").mkdir()
    bare = _bare_context(git_bed, tmp_path, context_source)
    monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for",
                        lambda project, repo="", *, token=None:
                        str(bare) if repo == DOCS else repo)

    from beeverforge.adapters.board import build_board
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    registry = ProjectRegistry()
    registry.add(Project(name=NAME, repo_path=str(tmp_path / "repo"), language="en",
                         tracker=ProviderRef(kind="local", repo=NAME, options={}),
                         product=ProductConfig(docs_repo=DOCS, admins=["ana"])))
    project = registry.get(NAME)
    LocalBoardSetup().create(project=project, owner="", title=NAME, token=None)
    tracker = build_tracker(project)
    card = tracker.create_ticket(
        title="Monthly close", column="todo",
        body="## Objective\n\nBuild the close\n\n## Source\n\nREQ-0001 — "
             "`requirements/0001-monthly-close.md`\n")
    board = build_board(project)
    return {"tmp": tmp_path, "bare": bare, "project": project, "tracker": tracker,
            "board": board, "card": card, "sink": Sink(), "clock": Clock()}


def _publish(world, **kw):
    return rp.publish_project(world["project"], sink=world["sink"], clock=world["clock"], **kw)


def _by_key(sink: Sink) -> dict[str, dict]:
    return {row.key: row.body for row in sink.rows()}


# ── the model, its fields, and what it withholds ──────────────────────────────────────────────


def test_the_first_round_publishes_every_requirement_and_an_unchanged_round_publishes_nothing(world):
    done = _publish(world)

    assert done.published == 4, done.said
    pub = world["sink"].given[0]
    assert (pub.project, pub.model, pub.unreadable) == (NAME, "requirements", False)
    assert pub.meta == {"accepted": 1, "observed": 1}
    rows = _by_key(world["sink"])
    assert sorted(rows, key=int) == ["1", "2", "3", "4"]
    assert rows["1"] == {
        "number": 1, "title": "Monthly close", "status": "accepted", "live": True,
        "superseded_by": None,
        "filed": {"cards": [{"ref": "#1", "stage": "todo", "closed": False}], "not_filed": 0},
    }
    assert rows["2"]["status"] == "proposed" and rows["3"]["status"] == "observed"
    assert rows["4"]["status"] == "superseded" and rows["4"]["live"] is False
    assert rows["4"]["superseded_by"] == 1
    for row in world["sink"].rows():
        assert row.hash == publication.content_hash(row.body)
        assert not ({"evidence", "asked_by", "dropped_reason", "body", "decisions"}
                    & set(row.body))
        assert "left_out" not in row.body["filed"] and "outcomes" not in row.body["filed"]

    again = _publish(world)
    assert again.published == 0 and len(world["sink"].given) == 1


def test_a_requirement_leaving_the_corpus_is_published_once_with_removed_true(world):
    _publish(world)
    _push(world["bare"], world["tmp"],
          lambda work: (work / "requirements" / "0002-export-to-csv.md").unlink())

    _publish(world)

    assert len(world["sink"].given) == 2
    last = world["sink"].given[1]
    assert [row.key for row in last.rows] == ["2"]
    assert last.rows[0].body == {"number": 2, "removed": True}
    _publish(world)
    assert len(world["sink"].given) == 2, "a removed requirement is published once"


def test_a_requirement_whose_file_could_not_be_read_is_never_published_as_removed(tmp_path: Path):
    one, two = (Requirement(number=n, slug="x", path=f"requirements/000{n}-x.md", title=f"R{n}",
                            status="accepted") for n in (1, 2))
    nothing = {"cards": [], "not_filed": 0}
    sink, clock = Sink(), Clock()
    _round_snapshot(tmp_path, _snapshot((one, nothing), (two, nothing)), sink, clock)

    in_part = rp.Snapshot(requirements=[one], accepted=1, observed=0, whole=False)
    _round_snapshot(tmp_path, in_part, sink, clock)
    assert not any(row.body.get("removed") for row in sink.rows())

    _round_snapshot(tmp_path, _snapshot((one, nothing)), sink, clock)
    assert sink.given[-1].rows[0].body == {"number": 2, "removed": True}


def test_an_unreadable_corpus_publishes_the_marker_never_no_requirements(world, monkeypatch):
    from beeverforge.product.config import ProductLink
    from beeverforge.product.loader import ProductContext

    monkeypatch.setattr(
        "beeverforge.product.loader.load_product_context",
        lambda project, **kw: ProductContext(
            link=ProductLink(active=False, docs_repo=DOCS, kind="off", reason="cannot read")))

    _publish(world)

    pub = world["sink"].given[0]
    assert pub.unreadable is True and pub.rows == []
    assert pub.header()["readable"] is False
    _publish(world)
    assert len(world["sink"].given) == 1


def test_an_unreadable_board_publishes_each_requirement_with_cards_null(world, monkeypatch):
    monkeypatch.setattr("beeverforge.product.board.read_board",
                        lambda project, **kw: ([], "could not list the tickets"))

    _publish(world)

    rows = _by_key(world["sink"])
    assert rows and all(row["filed"]["cards"] is None for row in rows.values()), rows
    assert rows["1"]["filed"]["cards"] is None, "null, never an empty list"


def test_a_board_read_in_part_with_an_error_publishes_cards_null(world, monkeypatch):
    from beeverforge import actions
    from beeverforge.actions import catalog
    from beeverforge.product.triage import Ticket

    card = Ticket(number="1", title="Monthly close", column="todo",
                  body="## Source\n\nREQ-0001 — `requirements/0001-monthly-close.md`\n")
    monkeypatch.setattr("beeverforge.product.board.read_board",
                        lambda project, **kw: ([card], "the second page failed"))
    monkeypatch.setattr("beeverforge.product.board.stages_for",
                        lambda project, read: {"todo": "todo"})

    _publish(world)

    rows = _by_key(world["sink"])
    assert rows and all(row["filed"]["cards"] is None for row in rows.values()), rows
    by = actions.Actor(id="ana", display="Ana", via="api", admin=True)
    live = asyncio.run(catalog._product_requirements(project=NAME, by=by))
    assert live.ok, live.message
    assert all(one["filed"]["cards"] is None for one in live.data["requirements"])


def test_the_live_read_and_the_published_row_agree(world):
    from beeverforge import actions
    from beeverforge.actions import catalog

    _publish(world)
    by = actions.Actor(id="ana", display="Ana", via="api", admin=True)
    live = asyncio.run(catalog._product_requirements(project=NAME, by=by))
    assert live.ok, live.message
    live_rows = {row["number"]: row for row in live.data["requirements"]}
    for key, published in _by_key(world["sink"]).items():
        one = live_rows[int(key)]
        assert published["number"] == one["number"]
        assert published["title"] == one["title"][:200]
        assert published["status"] == one["status"]
        assert published["live"] == one["live"]
        assert published["superseded_by"] == one["superseded_by"]
        assert published["filed"]["not_filed"] == one["filed"]["not_filed"]
        assert published["filed"]["cards"] == [
            {"ref": c["ref"], "stage": c["stage"], "closed": c["closed"]}
            for c in one["filed"]["cards"]]


# ── published on change: the scheduled round, the action path, and the board's action ──────────


def test_the_scheduled_round_publishes_requirements_beside_the_board(world, monkeypatch):
    from beeverforge.runtime.temporal import activities

    monkeypatch.setattr("beeverforge.observability.registry.deployment_metrics_sink",
                        lambda: world["sink"])
    names = asyncio.run(activities.work_history_projects())
    assert names == [NAME], names
    said = asyncio.run(activities.publish_work_history(NAME))
    assert "requirements:" in said, said
    assert len(world["sink"].given) == 1
    assert world["sink"].given[0].model == rp.MODEL


def test_an_accept_publishes_one_row_off_the_actions_path(world, monkeypatch):
    from beeverforge import actions
    from beeverforge.actions import catalog
    from beeverforge.product.authoring import WriteResult

    _publish(world)
    _push(world["bare"], world["tmp"], lambda work: (
        (work / "requirements" / "0002-export-to-csv.md").write_text(
            _requirement(2, "Export to CSV", status="accepted"), encoding="utf-8")))

    class _Module:
        def accept(self, number, **kw):
            return WriteResult(ok=True, ref="REQ-0002", nothing_to_build=True)

    monkeypatch.setattr(catalog, "_product_module",
                        lambda name, **_kw: (_Module(), world["project"], None))
    monkeypatch.setattr("beeverforge.observability.registry.deployment_metrics_sink",
                        lambda: world["sink"])
    by = actions.Actor(id="ana", display="Ana", via="api", admin=True)
    out = asyncio.run(catalog._product_accept(project=NAME, number="2", by=by, yes=True))
    assert out.ok, out.message
    rp.drain()

    assert len(world["sink"].given) == 2
    assert list(_by_key(world["sink"])["2"].values())[0] == 2
    last = world["sink"].given[1]
    assert [row.key for row in last.rows] == ["2"]
    assert last.rows[0].body["status"] == "accepted"


def test_a_card_moved_to_done_changes_filed_after_the_boards_own_publication(world, monkeypatch):
    from beeverforge.lifecycle.ports import Ports

    monkeypatch.setattr("beeverforge.observability.registry.deployment_metrics_sink",
                        lambda: world["sink"])
    _publish(world)
    assert world["board"].set_column(issue=world["card"].lstrip("#"), issue_url="", name="Done")
    Ports(world["project"]).publish_board()
    rp.drain()

    assert len(world["sink"].given) == 2
    changed = world["sink"].given[1]
    assert [row.key for row in changed.rows] == ["1"]
    assert changed.rows[0].body["filed"]["cards"] == [
        {"ref": "#1", "stage": "done", "closed": False}]


# ── bounds and withheld fields ──────────────────────────────────────────────────────────────────


def _snapshot(*rows: tuple[Requirement, dict]) -> rp.Snapshot:
    return rp.Snapshot(
        requirements=[r for r, _f in rows], accepted=1, observed=0,
        filed={r.number: f for r, f in rows},
        nothing_filed={"cards": [], "not_filed": 0})


def _round_snapshot(tmp_path: Path, snapshot: rp.Snapshot, sink: Sink, clock: Clock, **kw):
    return rp.publish_round(NAME, read=lambda: snapshot, sink=sink,
                            state_path=tmp_path / "requirements.json", clock=clock, **kw)


def test_the_bounds_cut_the_cards_and_drop_them_from_an_oversize_row(tmp_path: Path):
    many = [{"ref": f"#{n}", "title": "a card title", "stage": "todo", "closed": False}
            for n in range(1, 206)]
    long_title = "T" * 450
    huge = [{"ref": "R" * 1200, "title": "t", "stage": "s" * 1000, "closed": False}
            for _ in range(12)]
    one = Requirement(number=1, slug="x", path="requirements/0001-x.md", title=long_title,
                      status="accepted", evidence="private evidence", asked_by="a person",
                      dropped_reason="private reason")
    two = Requirement(number=2, slug="y", path="requirements/0002-y.md", title="Huge",
                      status="accepted")
    snapshot = _snapshot((one, {"cards": many, "not_filed": 2, "left_out": [{"front": "x"}]}),
                         (two, {"cards": huge, "not_filed": 0}))
    sink, clock = Sink(), Clock()

    _round_snapshot(tmp_path, snapshot, sink, clock)

    rows = {row.key: row.body for row in sink.rows()}
    assert len(rows["1"]["title"]) == 200
    assert len(rows["1"]["filed"]["cards"]) == 200
    assert rows["1"]["filed"]["more"] == 5
    assert rows["1"]["filed"]["not_filed"] == 2
    assert "left_out" not in rows["1"]["filed"]
    assert "evidence" not in rows["1"] and "asked_by" not in rows["1"]
    assert "dropped_reason" not in rows["1"]
    assert "cards" not in rows["2"]["filed"] and rows["2"]["filed"]["more"] == 12


# ── failure, retry, lock, and the sink's capability ─────────────────────────────────────────────


def test_a_publication_the_sink_did_not_take_is_offered_again_and_state_saved_only_after_landed(
        tmp_path: Path):
    one = Requirement(number=1, slug="x", path="requirements/0001-x.md", title="One",
                      status="accepted")
    snapshot = _snapshot((one, {"cards": [], "not_filed": 0}))
    sink, clock = Sink(lands=False), Clock()
    state = tmp_path / "requirements.json"

    rp.publish_round(NAME, read=lambda: snapshot, sink=sink, state_path=state, clock=clock)
    assert len(sink.given) == 1 and not state.exists()
    sink.lands = True
    rp.publish_round(NAME, read=lambda: snapshot, sink=sink, state_path=state, clock=clock)
    assert len(sink.given) == 2 and state.exists()
    rp.publish_round(NAME, read=lambda: snapshot, sink=sink, state_path=state, clock=clock)
    assert len(sink.given) == 2


def test_a_round_stopped_halfway_publishes_and_remembers_nothing_for_unreached_rows(tmp_path: Path):
    first = [Requirement(number=1, slug="x", path="requirements/0001-x.md", title="One",
                         status="accepted"),
             Requirement(number=2, slug="y", path="requirements/0002-y.md", title="Two",
                         status="accepted")]
    sink, clock = Sink(), Clock()
    state = tmp_path / "requirements.json"
    _round_snapshot(tmp_path, _snapshot(*[(r, {"cards": [], "not_filed": 0}) for r in first]),
                    sink, clock)
    assert len(sink.rows()) == 2

    changed = [r.model_copy(update={"title": r.title + " changed"}) for r in first]
    reads = {"n": 0}

    def read():
        reads["n"] += 1
        return _snapshot(*[(r, {"cards": [], "not_filed": 0}) for r in changed])

    calls = {"n": 0}

    def time_left() -> bool:
        calls["n"] += 1
        return calls["n"] <= 2          # before the read, and before the first row only

    rp.publish_round(NAME, read=read, sink=sink, state_path=state, clock=clock,
                     time_left=time_left)
    assert [row.key for row in sink.given[-1].rows] == ["1"]
    _round_snapshot(tmp_path, _snapshot(*[(r, {"cards": [], "not_filed": 0}) for r in changed]),
                    sink, clock)
    assert [row.key for row in sink.given[-1].rows] == ["2"]
    assert reads["n"] == 1, "the next round reads again"


def test_a_round_finding_the_lock_held_leaves_the_read_to_the_holder(tmp_path: Path):
    one = Requirement(number=1, slug="x", path="requirements/0001-x.md", title="One",
                      status="accepted")
    snapshot = _snapshot((one, {"cards": [], "not_filed": 0}))
    sink, clock = Sink(), Clock()
    state = tmp_path / "requirements.json"
    reads = {"n": 0}

    def read():
        reads["n"] += 1
        return snapshot

    lock = publication.lock_path(state)
    lock.parent.mkdir(parents=True, exist_ok=True)
    with open(lock, "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        done = rp.publish_round(NAME, read=read, sink=sink, state_path=state, clock=clock)
    assert done.published == 0 and reads["n"] == 0
    done = rp.publish_round(NAME, read=read, sink=sink, state_path=state, clock=clock)
    assert done.published == 1 and reads["n"] == 1


def test_a_sink_that_does_not_take_the_model_is_given_nothing_and_the_corpus_is_not_read(
        world, monkeypatch):
    read: list[int] = []

    def forbidden(*a, **k):
        read.append(1)
        raise AssertionError("the corpus was read for a sink that does not take requirements")

    monkeypatch.setattr(rp, "_read_snapshot", forbidden)
    sink = Sink(takes=False)
    done = rp.publish_project(world["project"], sink=sink, clock=world["clock"])
    assert done.published == 0 and sink.given == [] and read == []
    assert "does not take" in done.said, done.said


def test_the_publication_after_a_write_runs_once_and_only_when_the_action_wrote(monkeypatch):
    from beeverforge.actions import catalog

    calls: list[str] = []
    monkeypatch.setattr(catalog, "_schedule_requirements", calls.append)

    async def ok(*, project: str, by=None):
        from beeverforge.actions.base import done

        return done("wrote")

    async def refused(*, project: str, by=None):
        from beeverforge.actions.base import refused
        from beeverforge.actions.catalog import INVALID

        return refused(INVALID, "nothing was written")

    asyncio.run(catalog._publishes_requirements(ok)(project=NAME, by=None))
    asyncio.run(catalog._publishes_requirements(refused)(project=NAME, by=None))

    assert calls == [NAME], calls


def test_every_row_that_writes_the_corpus_or_files_cards_carries_the_publication():
    from beeverforge.actions import catalog

    bare = {row for row in ("product_accept", "product_drop", "product_break_down",
                            "product_baseline", "product_import", "product_file_ticket",
                            "product_file_defect", "product_propose")
            if getattr(catalog.CATALOG[row].run, "publishes_requirements", False) is not True}

    assert not bare, f"these rows write and publish nothing after: {sorted(bare)}"
