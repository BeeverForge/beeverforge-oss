"""A product with several repositories, on the board the platform itself holds: a card a job has
stays in the repository it is worked in, what the product declares is not asked again and again of
a forge that does not answer, the card's own text always says which repository it is of, and a read
of the board costs what its cards need and no more."""

from __future__ import annotations

import logging

import pytest

from beeverforge.adapters import board_db
from beeverforge.adapters.tracker import parse
from beeverforge.adapters.tracker.base import CardInWork
from beeverforge.adapters.tracker.local import LocalTracker
from beeverforge.adapters.tracker.parse import front_matter_of, parse_ticket_body
from beeverforge.product import sources
from tests import the_git_bed
from tests.several_repositories import API, BODY, LIB, OWN
from tests.several_repositories import shelf as _shelf

git_bed = the_git_bed.git_bed

FENCE = '---\nrequester: "someone"\nrequester_forge: "someone"\n---\n'
BROKEN = "---\nrequester: @someone\n---\ntext"


@pytest.fixture
def shelf(tmp_path, monkeypatch, git_bed):
    monkeypatch.setattr("beeverforge.box_prove.gate_reason", lambda *a, **kw: None)
    return _shelf(tmp_path, monkeypatch, git_bed)


def _says(repo: str) -> str:
    return f"---\nbelongs_to: {repo}\n---\n{BODY}"


# ── a card a job has stays where it is worked ───────────────────────────────────────────────────

@pytest.mark.parametrize("column", ["in_progress", "in_review", "needs_review", "needs_action"])
@pytest.mark.parametrize("home", ["", API])
def test_a_card_a_job_has_is_not_moved_by_its_text(shelf, column, home):
    from beeverforge.runtime.card_repo import _ref_repo, branch_of

    tracker = shelf.tracker()
    ref = shelf.card("the list", belongs_to=home, column=column)
    before = (_ref_repo(shelf.project, ref)[0], branch_of(shelf.project, ref))
    text = tracker.get_ticket(ref).raw

    with pytest.raises(CardInWork) as refused:
        tracker.update_body(ref, _says(LIB))

    assert (_ref_repo(shelf.project, ref)[0], branch_of(shelf.project, ref)) == before
    assert tracker.get_ticket(ref).raw == text, "nothing of a refused text is written"
    said = str(refused.value)
    assert f"#{ref}" in said and f"`{home or OWN}`" in said and f"`{LIB}`" in said
    assert "backlog" in said, "it says when the card may be moved"


def test_the_refusal_is_said_in_the_projects_language(shelf):
    from beeverforge.adapters.tracker.registry import build_tracker

    ref = shelf.card("the list", column="in_progress")
    words = {}
    for language in ("pt-BR", "en"):
        project = shelf.project.model_copy(update={"language": language})
        with pytest.raises(CardInWork) as refused:
            build_tracker(project).update_body(ref, _says(API))
        words[language] = str(refused.value)

    assert "Nada foi alterado" in words["pt-BR"] and "Nothing was changed" in words["en"]


@pytest.mark.parametrize("column", ["backlog", "todo"])
def test_a_card_nobody_works_on_is_moved_by_its_text(shelf, column):
    tracker = shelf.tracker()
    ref = shelf.card("the list", column=column)

    tracker.update_body(ref, _says(API))

    assert tracker.repository_of(ref) == API


@pytest.mark.parametrize("same", [OWN, OWN.upper()])
def test_a_text_that_names_the_repository_the_card_is_in_is_written(shelf, same):
    tracker = shelf.tracker()
    own = shelf.card("ours", column="in_progress")
    theirs = shelf.card("theirs", belongs_to=API, column="in_progress")

    tracker.update_body(own, _says(same))
    tracker.update_body(theirs, _says(API) + "one more line\n")

    assert tracker.get_ticket(own).raw == _says(same)
    assert tracker.get_ticket(theirs).raw.endswith("one more line\n")


# ── the card's own text says which repository it is of ──────────────────────────────────────────

def _in_the_text(tracker, ref) -> str:
    """The repository a reader of the text alone finds: what an earlier version of the platform
    holds a card by."""
    return parse_ticket_body(id="", title="", body=tracker.get_ticket(ref).raw,
                             repo="").belongs_to or ""


@pytest.mark.parametrize("written", [
    BODY, FENCE + BODY, BROKEN, "---\nbelongs_to:\n---\n" + BODY, "", "---\r\nareas: web\r\n---\r\nx",
])
def test_a_text_written_again_without_the_repository_gains_it(shelf, written):
    tracker = shelf.tracker()
    ref = shelf.card("said in its text", belongs_to=API)

    tracker.update_body(ref, written)

    assert (_in_the_text(tracker, ref), tracker.repository_of(ref)) == (API, API)
    raw, had = tracker.get_ticket(ref).raw, front_matter_of(written)
    assert {**front_matter_of(raw), "belongs_to": ""} == {**had, "belongs_to": ""}
    assert raw.endswith(written.rpartition("---")[2])
    assert "\r\n" not in written or raw.count("\n") == raw.count("\r\n"), "one line ending"


def test_a_card_filed_for_a_repository_says_it_in_its_text(shelf):
    tracker = shelf.tracker()
    ref = tracker.create_ticket(title="filed with it", body=FENCE + BODY, repo=API)

    assert _in_the_text(tracker, ref) == API
    with board_db.connect() as conn:
        (row,) = conn.execute("SELECT repo FROM cards WHERE project = ?", (OWN,)).fetchall()
    assert row["repo"] == API, "and the board records it beside the card"


def test_a_card_of_the_projects_own_repository_keeps_the_text_it_was_given(shelf):
    tracker = shelf.tracker()
    ref = tracker.create_ticket(title="ours", body=FENCE + BODY)
    assert tracker.get_ticket(ref).raw == FENCE + BODY

    tracker.update_body(ref, BODY)

    assert tracker.get_ticket(ref).raw == BODY


# ── what the product declares, while its context repository cannot be fetched ───────────────────

@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(sources, "_now", lambda: now[0])
    sources._DECLARED_AT.clear()
    return now


def _fetches(monkeypatch, answers: list[bool]) -> list[int]:
    """How often the context repository is fetched, the fetch answering as `answers[0]` says."""
    from beeverforge.runtime import repo_cache

    real, asked = repo_cache.RepoCache.sync, []

    def sync(self, project, clone_url, base_branch=""):
        asked.append(1)
        return real(self, project, clone_url, base_branch) if answers[0] else None

    monkeypatch.setattr(repo_cache.RepoCache, "sync", sync)
    return asked


def test_a_forge_that_does_not_answer_is_asked_once_and_then_after_a_pause_that_grows(
        shelf, clock, monkeypatch, caplog):
    answers = [False]
    asked = _fetches(monkeypatch, answers)
    waited = []
    with caplog.at_level(logging.WARNING, logger="beeverforge"):
        for _ in range(7):
            at, before = clock[0], len(asked)
            while len(asked) == before:          # the queue is read every few seconds
                assert sources.declared_by(shelf.project).error
                clock[0] += 5
            waited.append(clock[0] - 5 - at)
            assert clock[0] < 10_000, "it is asked again one day"

    assert len(asked) == 7
    assert waited[0] == 0 and waited[1] < waited[2] < waited[3], waited
    assert waited[-1] == waited[-2] <= sources.ASKED_AGAIN_AT_MOST + 5, waited
    said = [r for r in caplog.records if "BEEVERFORGE_SOURCES_UNREAD" in r.getMessage()]
    assert len(said) == 1 and OWN in said[0].getMessage()

    answers[0] = True
    clock[0] += sources.ASKED_AGAIN_AT_MOST
    assert sources.declared_by(shelf.project).repos == [OWN, API, LIB]
    sources.declared_by(shelf.project)
    assert len(asked) == 8, "an answer is kept as it always was"


def test_a_stretch_that_begins_again_is_said_again_and_starts_with_the_short_pause(
        shelf, clock, monkeypatch, caplog):
    answers = [False]
    asked = _fetches(monkeypatch, answers)
    with caplog.at_level(logging.WARNING, logger="beeverforge"):
        for answering in (False, True, False):
            clock[0] += sources.DECLARED_KEPT_SECONDS
            answers[0] = answering
            sources.declared_by(shelf.project)
        assert len(asked) == 3
        clock[0] += sources.ASKED_AGAIN_FIRST
        sources.declared_by(shelf.project)

    assert len(asked) == 4, "the pause of the stretch before is not this one's"
    said = [r for r in caplog.records if "BEEVERFORGE_SOURCES_UNREAD" in r.getMessage()]
    assert len(said) == 2


def test_a_card_held_meanwhile_is_not_one_more_line_in_the_log(shelf, clock, monkeypatch, caplog):
    from beeverforge.runtime import card_repo

    _fetches(monkeypatch, [False])
    with caplog.at_level(logging.WARNING, logger="beeverforge"):
        for _ in range(5):
            assert card_repo.not_run_here(shelf.project, API).kind == card_repo.UNREAD

    assert len([r for r in caplog.records if "SOURCES_UNREAD" in r.getMessage()]) == 1


# ── what a read of the board costs ──────────────────────────────────────────────────────────────

@pytest.fixture
def parsed(monkeypatch):
    """Every YAML fence read while a test looks."""
    real, seen = parse.yaml_io.load, []
    monkeypatch.setattr(parse.yaml_io, "load", lambda text: (seen.append(text), real(text))[1])
    return seen


def _board(tmp_path, *bodies: str) -> LocalTracker:
    tracker = LocalTracker("books", db_path=tmp_path / "board.db")
    for i, body in enumerate(bodies):
        tracker.create_ticket(title=f"card {i}", body=body)
    return tracker


def test_a_board_whose_cards_name_no_repository_is_read_without_reading_one_fence(tmp_path, parsed):
    tracker = _board(tmp_path, *[f'---\nrequester: "person {i} of this board"\n---\n{"x" * 2500}'
                                 for i in range(144)])
    parsed.clear()

    assert len(tracker.list_tickets()) == 144
    assert tracker.repositories() == {}

    assert parsed == []


def test_a_fence_that_names_a_repository_is_read_once(tmp_path, parsed):
    tracker = _board(tmp_path, *[f"---\nbelongs_to: r{i}\n---\n{BODY}" for i in range(30)])
    parsed.clear()

    for _ in range(5):
        assert [s.repo for s in tracker.list_tickets()].count("") == 0
        assert len(tracker.repositories()) == 30

    assert len(parsed) == 30


def test_a_text_that_speaks_of_the_key_outside_its_fence_names_no_repository(tmp_path):
    tracker = _board(tmp_path, BODY + "\nwrite `belongs_to: books-api` on it\n",
                     FENCE + "belongs_to: books-api\n")

    assert [s.repo for s in tracker.list_tickets()] == ["", ""] and tracker.repositories() == {}


# ── a fence that does not read is said once for a card and its text ─────────────────────────────

def _unread(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if "front matter" in r.getMessage()]


def test_a_fence_that_does_not_parse_is_said_once_for_a_card_and_its_text(tmp_path, caplog):
    other = BROKEN.replace("requester", "belongs_to")
    tracker = _board(tmp_path, BROKEN, other, other)
    with caplog.at_level(logging.WARNING):
        for _ in range(5):
            assert len(tracker.list_tickets()) == 3 and tracker.repositories() == {}
            for ref in ("1", "2", "3"):
                assert tracker.get_ticket(ref).raw

        assert sorted(line.partition("#")[2][:1] for line in _unread(caplog)) == ["1", "2", "3"]

        tracker.update_body("1", BROKEN + " and more")      # the same fence under another text
        tracker.get_ticket("1")
        assert len(_unread(caplog)) == 3
        tracker.update_body("1", BROKEN.replace("@someone", "@another"))
        tracker.get_ticket("1")
        assert len(_unread(caplog)) == 4


def test_a_board_read_alone_says_which_card_it_could_not_read_a_repository_of(tmp_path, caplog):
    tracker = _board(tmp_path, BODY, "---\nbelongs_to: @books-api\n---\ntext")
    with caplog.at_level(logging.WARNING):
        for _ in range(3):
            assert [s.repo for s in tracker.list_tickets()] == ["", ""]

    (line,) = _unread(caplog)
    assert "#2 of books" in line


def test_a_fence_that_does_not_parse_is_parsed_once(parsed):
    for _ in range(5):
        assert front_matter_of(BROKEN) == {}
        assert parse_ticket_body(id="#1", title="t", body=BROKEN, repo="").raw == BROKEN

    assert len(parsed) == 1
