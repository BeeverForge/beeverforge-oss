"""A card that belongs to another repository of its product starts from the platform's own board
(#1288), as it does from a hosted one.

WHAT WAS MEASURED on a product of four repositories whose board is the platform's own: thirteen of
nineteen cards a breakdown wrote named another repository than the project's (`belongs_to:`), and
each was refused at the queue, at the pickup and at the pre-flight. On GitHub and on Azure Boards
the same card carries its repository in its ref, and the job clones that one; here a ref is a
number, and nothing asked the board which repository it is of.

THE RULE THIS FILE HOLDS:
  1. the board keeps the repository of a card, whether it was filed with one or only says it in
     its text, and a card written before the board could goes on with nobody touching it;
  2. a card of a repository the product DECLARES is queued, picked up and sized in that repository;
  3. one the product does not declare is refused, naming what it does declare;
  4. its change is built, proposed and merged in its own repository, whose branch, checkout and box
     are no other card's.

Against real git and the real `board.db`: every claim here is about which repository something
happened in.
"""
# ruff: noqa: F811 — `git_bed` is a fixture, imported by name

from __future__ import annotations

import pytest

from beeverforge.adapters.forge.registry import build_forge, clone_url_for
from beeverforge.adapters.tracker.base import CardInWork
from beeverforge.adapters.tracker.registry import build_tracker
from beeverforge.lifecycle import CardEvent, transition
from beeverforge.product import sources
from beeverforge.runtime import card_repo
from beeverforge.runtime.card_repo import _ref_repo, _runner_view
from tests.several_repositories import API, BODY, LIB, OWN, commit, git
from tests.several_repositories import shelf as _shelf
from tests.the_git_bed import git_bed  # noqa: F401 — the fixture, by name

pytestmark = pytest.mark.usefixtures("an_idle_engine_for_pickup")


@pytest.fixture
def shelf(tmp_path, monkeypatch, git_bed):
    # the box gate is not this file's question: every repository's box is proven
    monkeypatch.setattr("beeverforge.box_prove.gate_reason", lambda *a, **kw: None)
    return _shelf(tmp_path, monkeypatch, git_bed)


def _column(shelf, ref: str) -> str:
    return (shelf.board().columns() or {}).get(ref, "")


# ── 1. the board keeps it ───────────────────────────────────────────────────────────────────────

def test_a_card_filed_for_a_repository_is_read_back_with_it(shelf):
    tracker = shelf.tracker()
    ref = tracker.create_ticket(title="the list", body=BODY, repo=API)

    assert tracker.get_ticket(ref).belongs_to == API
    assert tracker.repository_of(ref) == API
    assert {s.ref: s.repo for s in tracker.list_tickets()} == {ref.lstrip("#"): API}
    assert tracker.repositories() == {ref.lstrip("#"): API}


def test_a_card_that_names_none_is_the_projects_own(shelf):
    tracker = shelf.tracker()
    ref = tracker.create_ticket(title="the list", body=BODY)

    assert tracker.get_ticket(ref).belongs_to is None
    assert tracker.repositories() == {} and tracker.repository_of(ref) == ""
    assert _ref_repo(shelf.project, ref) == (OWN, ref.lstrip("#"))


def test_a_card_written_before_the_board_kept_one_is_read_from_its_own_text(shelf):
    ref = shelf.card("the list", belongs_to=API)

    assert shelf.tracker().repository_of(ref) == API
    assert _ref_repo(shelf.project, f"#{ref}") == (API, ref)


def test_a_board_file_made_before_the_column_gains_it_and_its_cards_go_on(tmp_path):
    import sqlite3

    from beeverforge.adapters.tracker.local import LocalTracker

    where = tmp_path / "old.db"
    old = sqlite3.connect(where)
    old.execute("CREATE TABLE cards (project TEXT NOT NULL, ref INTEGER NOT NULL, "
                "title TEXT NOT NULL DEFAULT '', body TEXT NOT NULL DEFAULT '', "
                "state TEXT NOT NULL DEFAULT 'open', closed_reason TEXT NOT NULL DEFAULT '', "
                "column_key TEXT NOT NULL DEFAULT '', author TEXT NOT NULL DEFAULT '', "
                "requester TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, "
                "updated_at TEXT NOT NULL, PRIMARY KEY (project, ref))")
    old.execute("INSERT INTO cards(project, ref, title, body, created_at, updated_at) VALUES "
                "('books', 7, 'the list', ?, '2026-01-01', '2026-01-01')",
                (f"---\nbelongs_to: {API}\n---\n{BODY}",))
    old.commit()
    old.close()

    tracker = LocalTracker("books", db_path=where)

    assert tracker.repository_of("7") == API and tracker.get_ticket("7").belongs_to == API


def test_a_text_written_again_without_the_repository_keeps_the_card_in_it(shelf):
    """A refinement that loses the front matter would send the next run to the project's own."""
    tracker = shelf.tracker()
    for ref in (shelf.card("said in its text", belongs_to=API),
                tracker.create_ticket(title="filed with it", body=BODY, repo=API)):
        tracker.update_body(ref, BODY)

        assert tracker.repository_of(ref) == API, ref


def test_a_text_that_names_another_repository_moves_the_card_there(shelf):
    tracker = shelf.tracker()
    ref = shelf.card("the list", belongs_to="books-appi")

    tracker.update_body(ref, f"---\nbelongs_to: {API}\n---\n{BODY}")

    assert tracker.repository_of(ref) == API


@pytest.mark.parametrize("column", ["in_progress", "in_review", "needs_review"])
def test_a_card_being_built_stays_in_the_repository_its_job_cloned(shelf, column):
    tracker = shelf.tracker()
    ref = shelf.card("the list", belongs_to=API, column=column)

    with pytest.raises(CardInWork):
        tracker.update_body(ref, f"---\nbelongs_to: {LIB}\n---\n{BODY}")

    assert tracker.repository_of(ref) == API


def test_one_title_in_two_repositories_is_two_cards(shelf):
    tracker = shelf.tracker()
    there = tracker.create_ticket(title="the docs", body=BODY, repo=API)
    here = tracker.create_ticket(title="the docs", body=BODY)

    assert tracker.find_ticket(title="the docs", repo=API) == there
    assert tracker.find_ticket(title="the docs", repo="") == here
    assert tracker.find_ticket(title="the docs", repo=LIB) is None
    assert tracker.find_ticket(title="the docs") == here, "asked of any repository, the newest"


# ── 2. it starts ────────────────────────────────────────────────────────────────────────────────

def test_TODAYS_RUN_a_card_of_a_declared_repository_is_queued(shelf):
    ref = shelf.card("the list", belongs_to=API)

    moved = transition(shelf.project, ref, CardEvent.PROMOTED, by="ana")

    assert not moved.refused, moved.refused
    assert _column(shelf, ref) == "TO-DO"


def test_TODAYS_RUN_a_card_of_a_declared_repository_is_picked_up(shelf):
    there = shelf.card("the list", belongs_to=API, column="todo")
    here = shelf.card("the page", column="todo")

    assert shelf.queued() == [there] and _column(shelf, there) == "TO-DO", "a lane of one"

    shelf.tracker().close_ticket(there, "", delivered=True)
    assert shelf.queued() == [here]


def test_TODAYS_RUN_a_card_of_a_declared_repository_is_sized_in_that_repository(
        shelf, monkeypatch):
    """The pre-flight clones the card's repository, under a checkout of its own."""
    from beeverforge.runtime.repo_cache import RepoCache
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import PreflightInput

    synced: list[tuple[str, str]] = []

    def sync(self, key, url, base=""):
        synced.append((key, str(url)))
        if key.endswith("--docs"):
            return real(self, key, url, base)

    real = RepoCache.sync
    monkeypatch.setattr(RepoCache, "sync", sync)
    ref = shelf.card("the list", belongs_to=API)

    verdict = acts._do_preflight(PreflightInput(project=OWN, issue=ref))

    assert verdict.verdict != "unclear", verdict
    assert (f"{OWN}--{API}", str(shelf.paths[API])) in synced, synced
    assert not [k for k, _ in synced if k == OWN], "the project's own repository was read for it"


def test_a_start_by_name_goes_through(shelf):
    from beeverforge.runtime.start_scope import refusal

    assert refusal(shelf.project, shelf.card("the list", belongs_to=API)) == ""


def test_a_card_with_no_repository_is_handled_as_before(shelf):
    ref = shelf.card("the page")

    assert not transition(shelf.project, ref, CardEvent.PROMOTED, by="ana").refused
    assert shelf.queued() == [ref]
    assert _runner_view(shelf.project, ref) == (shelf.project, OWN)
    assert card_repo.branch_of(shelf.project, ref) == f"beeverforge/{ref}"
    assert card_repo.branch_id_of_a_job(shelf.project, ref) == ""


# ── 3. one the product does not declare ─────────────────────────────────────────────────────────

def test_a_card_of_an_undeclared_repository_is_refused_at_every_door(shelf):
    from beeverforge.runtime.start_scope import refusal
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import PreflightInput

    shelf.declares(OWN, LIB)
    ref = shelf.card("the list", belongs_to=API)

    moved = transition(shelf.project, ref, CardEvent.PROMOTED, by="ana")
    said = [moved.refused, refusal(shelf.project, ref),
            acts._do_preflight(PreflightInput(project=OWN, issue=ref)).questions[0]]

    for sentence in said:
        assert f"`{API}`" in sentence, sentence
        assert f"`{OWN}`, `{LIB}`" in sentence, "it does not say what it could be corrected to"
    assert _column(shelf, ref) == "Backlog"


def test_a_card_of_an_undeclared_repository_dragged_into_the_queue_is_taken_out(shelf):
    shelf.declares(OWN, LIB)
    ref = shelf.card("the list", belongs_to=API, column="todo")

    assert shelf.queued() == []

    assert _column(shelf, ref) != "TO-DO"
    assert any(f"`{API}`" in c.body for c in shelf.tracker().comments(ref) or [])


def test_what_the_product_declares_not_read_refuses_nothing_for_good(shelf, monkeypatch):
    """Not known is not "not declared": the card stays in the queue, and nothing is said on it."""
    from beeverforge.runtime.repo_cache import RepoCache

    ref = shelf.card("the list", belongs_to=API, column="todo")
    waiting = shelf.card("the other list", belongs_to=API)
    real = RepoCache.sync
    monkeypatch.setattr(RepoCache, "sync", lambda self, key, url, base="": (
        None if key.endswith("--docs") else real(self, key, url, base)))

    assert shelf.queued() == [] and _column(shelf, ref) == "TO-DO"
    assert shelf.tracker().comments(ref) == []
    moved = transition(shelf.project, waiting, CardEvent.PROMOTED, by="ana")
    assert moved.refused and moved.unread, "a failure to read is said as one"

    monkeypatch.setattr(RepoCache, "sync", real)
    later = sources._now() + sources.ASKED_AGAIN_AT_MOST
    monkeypatch.setattr(sources, "_now", lambda: later)
    assert shelf.queued() == [ref]


def test_a_declared_name_is_the_same_repository_written_the_same_way(shelf):
    """A match on the name alone would clone whatever `books-api` the card's writer spells."""
    held = card_repo.not_run_here(shelf.project, f"somebody/{API}")

    assert held is not None and held.kind == card_repo.UNDECLARED


def test_the_refusal_is_said_in_the_projects_language(shelf):
    project = shelf.project.model_copy(update={"language": "pt-BR"})
    shelf.declares(OWN)
    ref = shelf.card("a lista", belongs_to=API)

    said = transition(project, ref, CardEvent.PROMOTED, by="ana").refused

    assert "não está entre os repositórios deste produto" in said and "posto na fila" in said


# ── 4. built, proposed and merged in its own repository ─────────────────────────────────────────

def test_TODAYS_RUN_its_job_works_in_its_repositorys_checkout(shelf):
    ref = shelf.card("the list", belongs_to=API)

    view, key = _runner_view(shelf.project, ref)

    assert view.repo_path == str(shelf.paths[API]), "the path was respelled, not asked for"
    assert view.name == OWN and view.tracker == shelf.project.tracker, "the board is the product's"
    assert key == f"{OWN}--{API}"
    assert build_forge(view).push_remote() == str(shelf.paths[API])
    assert build_tracker(view).get_ticket(ref).title == "the list"


def test_TODAYS_RUN_its_pull_request_is_opened_read_and_merged_there(shelf):
    ref = shelf.card("the list", belongs_to=API)
    branch = card_repo.branch_of(shelf.project, ref)
    api = shelf.paths[API]
    git(api, "checkout", "-q", "-b", branch)
    change = commit(api, {"list.py": "print('the books')\n"}, "the list")
    git(api, "checkout", "-q", "main")
    view, _key = _runner_view(shelf.project, ref)

    pr = build_forge(view).open_pr(head=branch, base="main", title="the list", body="")

    # …and whoever merges it holds the project's forge, not the view's
    forge = build_forge(shelf.project)
    assert forge.pr_for_head(branch, repo=API) == pr
    assert forge.pr_for_head(branch) == "", "it was recorded as the project's own"
    assert "the books" in (forge.pr_diff(pr=pr) or "")
    forge.merge_pr(pr=pr)
    assert forge.pr_merged(pr=pr)
    assert git(api, "rev-parse", "main") == change
    assert not (shelf.paths[OWN] / "list.py").exists()


def test_two_projects_cards_of_one_number_never_share_a_branch(shelf):
    """`books-api` has a board of its own, whose card 1 works on `beeverforge/1` of its repository;
    the card 1 of `books` that belongs there too would find that pull request as its own."""
    mine = shelf.card("asked on the shelf's board", belongs_to=API)
    theirs = shelf.card("asked on the api's board", name=API)
    assert mine == theirs == "1"

    branches = {card_repo.branch_of(shelf.project, mine),
                card_repo.branch_of(shelf.registered(API), theirs)}

    assert len(branches) == 2
    assert card_repo.branch_of(shelf.project, mine) != card_repo.branch_of(shelf.project, mine, 1)


@pytest.mark.parametrize("name", ["a product", "..odd.", "web..core", "é"])
def test_a_branch_named_with_its_project_is_one_git_takes(shelf, name):
    named = card_repo.beside_the_project(name, "12")

    git(shelf.paths[OWN], "check-ref-format", "--branch", f"beeverforge/{named}")


def test_every_runner_of_its_job_is_told_the_branch_the_workflow_names(shelf, monkeypatch):
    """The run, a repair and a re-review find the branch the open pull request tracks."""
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import (
        CiRepairInput,
        JobParams,
        ReviewPassInput,
        RunJobInput,
    )

    ref = shelf.card("the list", belongs_to=API)
    built: list[dict] = []

    class _Stop(Exception):
        pass

    def runner(view, issue, **kw):
        built.append({"at": view.repo_path, **{k: kw.get(k) for k in ("repo_key", "branch_id")}})
        raise _Stop

    monkeypatch.setattr(acts, "build_runner", runner)
    monkeypatch.setattr(acts, "_a_job_started", lambda *a: [])
    monkeypatch.setattr(acts, "_resolved_image", lambda *a, **kw: "")
    named = {"project": OWN, "issue": ref, "sandbox": "worktree"}
    for run in (lambda: acts._do_run_job(RunJobInput(**named)),
                lambda: acts._run_review_pass(ReviewPassInput(**named, pr_url="x")),
                lambda: acts._run_ci_repair(CiRepairInput(**named, pr_url="x"), ci_log="red")):
        with pytest.raises(_Stop):
            run()

    stamped = card_repo.branch_id_of_a_job(shelf.project, ref)
    assert built == [{"at": str(shelf.paths[API]), "repo_key": f"{OWN}--{API}",
                      "branch_id": stamped}] * 3
    assert JobParams(project=OWN, issue=ref).branch_id == "", "a history from before names none"


def test_the_runner_names_the_branch_it_is_told(shelf):
    from beeverforge import factory
    from beeverforge.contracts import Ticket

    ref = shelf.card("the list", belongs_to=API)
    view, key = _runner_view(shelf.project, ref)
    runner = factory.build_runner(view, ref, sandbox="worktree", image="", review=False,
                                  repo_key=key,
                                  branch_id=card_repo.branch_id_of_a_job(shelf.project, ref))

    ticket = Ticket(id=f"#{ref}", title="t", objective="o", repo=OWN)
    assert runner._job_branch(ticket) == card_repo.branch_of(shelf.project, ref)
    assert runner.repo_path == shelf.paths[API]


def test_the_start_stamps_the_branch_on_the_job(shelf, monkeypatch):
    import asyncio

    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import StartJobsInput

    there, here = shelf.card("the list", belongs_to=API), shelf.card("the page")
    started: dict[str, str] = {}

    class _Engine:
        async def start_workflow(self, _name, params, **_kw):
            started[params.issue] = params.branch_id

    monkeypatch.setattr(acts, "engine_client", lambda: _Engine())
    monkeypatch.setattr("beeverforge.adapters.sandbox.registry.durable_refusal", lambda s: "")

    asyncio.run(acts.start_jobs(StartJobsInput(project=OWN, issues=[there, here],
                                               sandbox="container")))

    assert started == {there: f"{OWN}--{there}", here: ""}


def test_two_repositories_of_the_product_share_no_checkout_and_no_box(shelf):
    from beeverforge.adapters.sandbox.container import _container_name

    ref = {repo: shelf.card(f"for {repo}", belongs_to=repo) for repo in (API, LIB)}
    own = shelf.card("for its own")
    keys = [_runner_view(shelf.project, r)[1] for r in (own, ref[API], ref[LIB])]

    assert len(set(keys)) == 3
    boxes = {_container_name(key, card_repo.branch_of(shelf.project, r).replace("/", "-"))
             for key, r in zip(keys, (own, ref[API], ref[LIB]), strict=True)}
    assert len(boxes) == 3


def test_a_repository_named_as_the_context_checkout_is_has_one_of_its_own(shelf):
    from beeverforge.product.loader import DOCS_CACHE_SUFFIX

    assert card_repo._checkout_key(shelf.project, "docs") != f"{OWN}{DOCS_CACHE_SUFFIX}"


def test_a_repository_is_proven_by_its_bare_name(shelf):
    """`box prove books --repo books-api` read the name as a ref, and proved the project's own box
    under the project's own key."""
    view, key = card_repo.repository_view(shelf.project, API)

    assert (view.repo_path, key) == (str(shelf.paths[API]), f"{OWN}--{API}")
    assert card_repo.repository_view(shelf.project, OWN) == (shelf.project, OWN)


# ── the spellings a hosted forge takes ──────────────────────────────────────────────────────────

def _azure(**kw):
    from beeverforge.contracts.project import Project, ProviderRef

    options = {"organization": "acme", "project": "shelves"}
    return Project(name="books", tracker=ProviderRef(kind="local", repo="books"),
                   repo_path=kw.get("repo_path", "https://dev.azure.com/acme/shelves/_git/web"),
                   forge=ProviderRef(kind="azure_devops", repo="web", options=options))


@pytest.mark.parametrize("said", [
    "shelves/api", "acme/shelves/api", "https://dev.azure.com/acme/shelves/_git/api",
    "https://somebody:a-secret@dev.azure.com/acme/shelves/_git/api"])
def test_however_the_product_writes_a_repository_it_is_cloned_from_one_place(said):
    repo = card_repo.coordinate(said)

    assert "secret" not in repo
    assert clone_url_for(_azure(), repo) == "https://dev.azure.com/acme/shelves/_git/api"
    view, _key = card_repo.repository_view(_azure(), repo)
    assert view.repo_path == "https://dev.azure.com/acme/shelves/_git/api"


def test_the_projects_address_is_moved_to_the_repository_and_nothing_else_of_it():
    """The organisation or the project may carry the repository's own name."""
    from beeverforge.contracts.project import ProviderRef

    project = _azure(repo_path="https://dev.azure.com/web/web-shelves/_git/web").model_copy(
        update={"forge": ProviderRef(kind="azure_devops", repo="web", options={
            "organization": "web", "project": "web-shelves"})})

    view, _key = card_repo.repository_view(project, "web-shelves/api")

    assert view.repo_path == "https://dev.azure.com/web/web-shelves/_git/api"
