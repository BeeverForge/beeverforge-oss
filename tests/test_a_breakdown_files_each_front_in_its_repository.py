"""A front meant for another repository of the product is filed on the platform's own board AS a
card of that repository, and everything that says a card is ready asks what the queue asks (#1288).

WHAT WAS MEASURED: the breakdown filed thirteen cards of three other repositories, the role said
that all of them were ready, the person said yes, and the queue refused each — after the yes.

THE RULE:
  1. the breakdown files a front for the repository it names, once per repository, and the card
     says where its change is without saying it does not run;
  2. a repository the product does not declare is a reason a card is not ready, said BEFORE the
     question, by the one reading every surface asks (`runtime/startable.py`) and the doors answer
     (`card_repo.not_run_here`): the queue's proposal, the role's board, the board page, the queue;
  3. the gates a card is checked against are those of the repository its run is in.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.adapters.tracker.parse import parse_ticket_body
from beeverforge.product.config import ProductLink
from beeverforge.product.corpus import Requirement
from beeverforge.product.loader import ProductContext
from beeverforge.product.role import IssueDraft
from beeverforge.roles import waiting
from beeverforge.runtime import startable
from tests.a_product_session import git_bed, session  # noqa: F401 — the fixtures, by name
from tests.several_repositories import API, BODY, LIB, OWN, commit
from tests.several_repositories import shelf as _shelf


@pytest.fixture
def shelf(tmp_path, monkeypatch, git_bed):
    return _shelf(tmp_path, monkeypatch, git_bed)


def _module(shelf, monkeypatch, *sources: str):
    from beeverforge.product.module import ProductModule

    ctx = ProductContext(link=ProductLink(active=True, docs_repo="books-context", kind="ok"))
    mod = ProductModule(shelf.project, context=ctx, tracker=shelf.tracker())
    monkeypatch.setattr(mod, "_sources", lambda: list(sources or (OWN, API, LIB)))
    monkeypatch.setattr(mod, "_docs_url", lambda: "")
    return mod


def _file(mod, repo: str, title: str = "the filter"):
    requirement = Requirement(number=4, slug="filter", path="0004-filter.md", title="Filter",
                              status="accepted")
    draft = IssueDraft(title=title, objective="filter the list", target_repo=repo, cites=4,
                       acceptance_criteria=["the list is filtered"])
    return mod._file_one(draft, requirement, mod._tracker(), None)


# ── 1. filed there ──────────────────────────────────────────────────────────────────────────────

def test_TODAYS_RUN_a_front_is_filed_as_a_card_of_its_repository(shelf, monkeypatch):
    mod = _module(shelf, monkeypatch)
    filed = {repo: _file(mod, repo, f"the filter, {repo}") for repo in (OWN, API, LIB)}

    tracker = shelf.tracker()
    assert all(r.ok and not r.detail for r in filed.values()), filed
    assert tracker.repositories() == {filed[r].ref.lstrip("#"): r for r in (API, LIB)}


def test_the_card_says_where_its_change_is_and_nothing_untrue(shelf, monkeypatch):
    mod = _module(shelf, monkeypatch)
    raw = {repo: shelf.tracker().get_ticket(_file(mod, repo, f"f {repo}").ref).raw
           for repo in (OWN, API)}

    assert f"Its change belongs to `{API}`." in raw[API]
    assert "is not run" not in raw[API]
    assert "Its change belongs" not in raw[OWN]
    # …AND IN ITS OWN TEXT, which a version older than the board's record reads and holds it by
    assert parse_ticket_body(id="#1", title="t", body=raw[API], repo=OWN).belongs_to == API


def test_one_title_for_two_repositories_is_two_cards_and_never_three(shelf, monkeypatch):
    mod = _module(shelf, monkeypatch)
    first, second, again = (_file(mod, repo) for repo in (API, LIB, API))

    assert first.ref != second.ref and again.ref == first.ref and again.existed


def test_a_repository_written_with_a_credential_never_reaches_the_card(shelf, monkeypatch):
    url = "https://somebody:a-secret@code.example/acme/books-api"
    raw = shelf.tracker().get_ticket(_file(_module(shelf, monkeypatch, OWN, url),
                                           "acme/books-api").ref).raw

    assert "acme/books-api" in raw and "secret" not in raw


def test_the_parts_of_a_split_card_stay_in_its_repository(shelf, monkeypatch):
    """The parent's text need not say its repository: the board does."""
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import SplitInput

    ref = shelf.tracker().create_ticket(title="the list", body=BODY, repo=API).lstrip("#")
    children = [{"title": f"part {n}", "objective": "o", "acceptance_criteria": ["c"]}
                for n in (1, 2)]
    monkeypatch.setattr(acts, "_pf_emit", lambda *a, **kw: None)

    acts._do_split(SplitInput(project=OWN, issue=ref, children=children, reasons="too large"))

    parts = [r for r in shelf.tracker().repositories() if r != ref]
    assert len(parts) == 2, shelf.tracker().repositories()
    assert {shelf.tracker().repository_of(p) for p in parts} == {API}


def test_the_parts_of_a_split_card_whose_text_says_no_repository_stay_in_its_repository(
        shelf, monkeypatch):
    """A hosted board keeps the repository beside the card, never in its text: the parts must not
    depend on the fence the parent's text carries."""
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import SplitInput

    ref = shelf.tracker().create_ticket(title="the list", body=BODY, repo=API).lstrip("#")
    children = [{"title": f"part {n}", "objective": "o", "acceptance_criteria": ["c"]}
                for n in (1, 2)]
    monkeypatch.setattr(acts, "_pf_emit", lambda *a, **kw: None)
    monkeypatch.setattr("beeverforge.adapters.tracker.parse.front_matter_of", lambda raw: {})

    acts._do_split(SplitInput(project=OWN, issue=ref, children=children, reasons="too large"))

    parts = [r for r in shelf.tracker().repositories() if r != ref]
    assert len(parts) == 2, shelf.tracker().repositories()
    assert {shelf.tracker().repository_of(p) for p in parts} == {API}


# ── 2. ready is what the queue says ─────────────────────────────────────────────────────────────

def _tickets(shelf):
    from beeverforge.product.board import read_board

    tickets, error = read_board(shelf.project, limit=0)
    assert not error, error
    return tickets


def _judged(shelf, *refs: str, language=None):
    return startable.of(shelf.project, _tickets(shelf), refs, language=language)


def test_TODAYS_RUN_a_card_of_a_declared_repository_is_ready(shelf):
    ref = shelf.card("the list", belongs_to=API)

    assert _judged(shelf, ref)[ref].can


@pytest.mark.parametrize(("language", "words"), [
    (None, "not one of this product's repositories"),
    ("pt-BR", "não está entre os repositórios deste produto")])
def test_a_card_of_an_undeclared_one_is_not_ready_and_says_which_could_be(shelf, language, words):
    shelf.declares(OWN, LIB)
    ref = shelf.card("the list", belongs_to=API)

    card = _judged(shelf, ref, language=language)[ref]

    assert not card.queueable and [w.kind for w in card.holds] == [startable.REPOSITORY]
    assert words in card.said() and f"`{API}`" in card.said() and f"`{LIB}`" in card.said()
    # …said again in another reader's language from what travelled with the queue
    again = startable.Turned.of([w.data() for w in card.holds])
    assert "repositórios deste produto" in again.said_in("pt-BR")


def test_a_board_of_one_place_says_it_of_every_other_repository(shelf):
    """Jira's board cannot say which repository a card is of, and its cards do not run elsewhere."""
    from beeverforge.contracts.project import ProviderRef

    project = shelf.project.model_copy(update={"tracker": ProviderRef(kind="jira", repo="BKS")})
    card = SimpleNamespace(belongs_to=API)

    found = startable.repositories_of(project, {"BKS-1": card, "BKS-2": SimpleNamespace()})

    assert {r: held.kind for r, held in found.items()} == {"BKS-1": "one_place"}
    judged = startable.judge("BKS-1", startable.Reading(repositories=found))
    assert "only the cards of its own repository" in judged.said()


def test_what_the_product_declares_not_read_is_not_known_never_ready(shelf, monkeypatch):
    from beeverforge.runtime.repo_cache import RepoCache

    ref = shelf.card("the list", belongs_to=API)
    monkeypatch.setattr(RepoCache, "sync", lambda *a, **kw: None)

    card = _judged(shelf, ref)[ref]

    assert not card.can and card.unknown == ("repository",) and not card.holds


def test_TODAYS_RUN_the_proposal_names_it_before_the_question(shelf, monkeypatch):
    """`put every ready card in the queue`: the cards that can start are the question, and the one
    that cannot is said with why above it — never after the yes."""
    from beeverforge.product import queueing

    shelf.declares(OWN, LIB)
    goes, never = shelf.card("the page", belongs_to=LIB), shelf.card("the list", belongs_to=API)
    tickets = _tickets(shelf)
    module = SimpleNamespace(
        project=shelf.project, _read_board=lambda whole=False: (tickets, ""),
        _stages=lambda t: {"Backlog": "backlog"})
    monkeypatch.setattr(queueing, "backlog_now", lambda m: [goes, never])

    chosen = queueing.select(module, {}, "en")
    by_name, said = queueing.cannot_go(module, [goes, never], "en")

    assert chosen.cards == [goes] and len(chosen.left) == 1 and f"`{API}`" in chosen.left[0]
    assert by_name == [goes] and f"`{API}`" in said[0]


def test_a_queued_one_has_no_number_and_the_board_page_says_why(shelf, monkeypatch):
    from beeverforge.product.board_view import product_board

    shelf.declares(OWN, LIB)
    queued = shelf.card("the list", belongs_to=API, column="todo")
    waiting, fine = shelf.card("another", belongs_to=API), shelf.card("the page", belongs_to=LIB)

    page = product_board(shelf.project, jobs=[], tracker=shelf.tracker())

    [first] = page["columns"]["todo"]
    assert first["ref"] == queued and first["position"] is None and f"`{API}`" in first[
        "turned_away"]
    backlog = {c["ref"]: c for c in page["columns"]["backlog"]}
    assert backlog[waiting]["ready"] is False and f"`{API}`" in backlog[waiting]["reason"]
    assert not backlog[fine]["cannot_start"]
    assert {r: c["repository"] for r, c in backlog.items()} == {waiting: API, fine: LIB}


def test_TODAYS_RUN_the_roles_tool_puts_no_question_whose_yes_is_refused(session):
    """The session's own door to the queue shows the cards and waits for a yes: one the queue will
    refuse is said to the role instead, and nothing is put in front of the person."""
    tracker = session.desk().module()._tracker()
    ref = tracker.create_ticket(title="the list", body=BODY, repo="somebody/else").lstrip("#")
    session.wrote("put it in the queue")
    desk = session.desk()

    text, refused = session.call(desk, "start_work", cards=[ref])

    assert refused and "`somebody/else`" in text and "Nothing was queued" in text, text
    waiting.mark_shown(desk.project, desk.turn, desk._now().timestamp())
    from beeverforge.roles.product_tools import overview

    [line] = [x for x in overview(session.desk()).splitlines() if x.startswith(f"- #{ref} ")]
    assert "(in `somebody/else`): CANNOT START" in line


def test_a_declaration_nobody_could_read_refuses_no_card_there(session, monkeypatch):
    """It is the queue that asks again: the role never says of it that it cannot start."""
    from beeverforge.product.sources import Declared

    monkeypatch.setattr("beeverforge.product.sources.declared_by",
                        lambda _project: Declared(error="the clone timed out"))
    tracker = session.desk().module()._tracker()
    ref = tracker.create_ticket(title="the list", body=BODY, repo="somebody/else").lstrip("#")
    session.wrote("put it in the queue")

    text, refused = session.call(session.desk(), "start_work", cards=[ref])

    assert not refused, text


@pytest.mark.parametrize(("language", "words"), [
    ("en", "I left out #1: its change is in the code of `somebody/else`"),
    ("pt-BR", "Deixei de fora o #1: a mudança dele é no código de `somebody/else`")])
def test_TODAYS_RUN_the_roles_own_proposal_offers_none_either(session, language, words):
    from beeverforge.product.voice import queue_proposal

    module = session.desk().module()
    module.project = module.project.model_copy(update={"language": language})
    module._tracker().create_ticket(title="the list", body=BODY, repo="somebody/else")

    state, proposal, error = module.propose_queue()

    assert not error and not proposal.items, (proposal, error)
    assert words in queue_proposal(state, proposal, language=language)


# ── 3. the gates of its own repository ──────────────────────────────────────────────────────────

GATED = "version: 1\nbase_branch: main\nvalidate:\n  contract-tests: make contract\n"


def test_TODAYS_RUN_a_card_is_checked_against_the_gates_of_its_own_repository(shelf):
    """A criterion proven by a gate only the other repository has: the project's own gates would
    call it not ready, and the door before the lane, which reads the card's repository, starts
    it."""
    from beeverforge import namespace
    from beeverforge.techlead import sight

    commit(shelf.paths[LIB], {namespace.MANIFEST: GATED}, "its gates")
    for belongs_to, stops in ((LIB, False), ("", True)):
        fence = (f"---\n{f'belongs_to: {belongs_to}' if belongs_to else 'delivers: code'}\n"
                 f"proves_with: ['gate: contract-tests']\n---\n")
        ref = shelf.card(f"proven by a gate {belongs_to}", body=fence + BODY)

        found = sight.checked(shelf.project, _tickets(shelf), [ref])

        assert (found.verdicts[ref] is not None) is stops, (belongs_to, found.verdicts)


def test_an_undeclared_repository_is_never_fetched_to_check_a_card(shelf, monkeypatch):
    from beeverforge.techlead import sight

    shelf.declares(OWN, LIB)
    ref = shelf.card("the list", belongs_to=API)
    asked: list[str] = []
    real = sight._manifest_of
    monkeypatch.setattr(sight, "_manifest_of", lambda project, repo="": (
        asked.append(repo), real(project, repo))[1])

    sight.checked(shelf.project, _tickets(shelf), [ref])

    assert API not in asked
