"""What a review is handed of the product's documents is said in the log, every review.

SEEN ON A LIVE CHECK: whether a review had been handed the note its card cites could not be told
from the log. The prompt carries the documents, and nothing else said which ones a review read,
which it could not read, or at which version of the product's context. A reviewer that passed a
criterion "by reading" could not be checked against what it was given.

THE RULE, held here: every review — the run's, a repair's, one read again — writes ONE line with a
stable marker (`BEEVERFORGE_REVIEW_DOCUMENTS`) at the one door every review passes
(`JobRunner._review`): the card, how many documents, the ones read with the characters a bound left
out of each, the ones unread with why, and the commit of the context they were read at. A review
handed none says so too.
"""
# ruff: noqa: F811 — imported fixtures are used as arguments

from __future__ import annotations

import logging

from beeverforge.runtime import product_material as pm
from tests import the_git_bed
from tests.test_every_review_reads_the_documents_the_card_cites import (  # noqa: F401
    NOTE,
    _Approves,
    _card,
    _runner,
    built,
    context,
)

git_bed = the_git_bed.git_bed
MARKER = "BEEVERFORGE_REVIEW_DOCUMENTS"


def _lines(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if MARKER in r.getMessage()]


def test_the_runs_review_says_the_documents_it_was_handed(git_bed, context, tmp_path, caplog):
    from tests.a_product_with_its_context import a_code_repository

    repo = a_code_repository(git_bed, tmp_path / "repo")
    reviewer = _Approves()
    with caplog.at_level(logging.INFO, logger="beeverforge.orchestrator"):
        _runner(tmp_path, repo, reviewer).run("#31")

    lines = _lines(caplog)
    assert len(lines) == len(reviewer.shown) > 0, "one line for each review, no more, no fewer"
    for line in lines:
        assert "card=#31" in line and "count=1" in line, line
        assert f"read=[{NOTE}]" in line and "unread=[]" in line, line
        assert "at=" in line and "at=-" not in line, "the version read is not named"


def test_a_review_read_again_says_them_too(built, tmp_path, caplog):
    repo, *_ = built
    with caplog.at_level(logging.INFO, logger="beeverforge.orchestrator"):
        _runner(tmp_path, repo, _Approves()).review_pr("#31", pr_url="https://forge/pr/1")
    [line] = _lines(caplog)
    assert f"read=[{NOTE}]" in line, line


def test_a_document_that_could_not_be_read_is_named_unread_with_why(built, tmp_path, caplog,
                                                                    monkeypatch):
    repo, *_ = built

    def _down(*_a, **_k):
        raise OSError("the repository did not answer")

    monkeypatch.setattr(pm, "lend", _down)
    with caplog.at_level(logging.INFO, logger="beeverforge.orchestrator"):
        _runner(tmp_path, repo, _Approves()).review_pr("#31", pr_url="https://forge/pr/1")
    [line] = _lines(caplog)
    assert "count=1" in line and "read=[]" in line and f"unread=[{NOTE} (" in line, line
    assert "did not answer" in line


def test_a_review_handed_no_document_says_none(built, tmp_path, caplog):
    repo, *_ = built
    card = _card().model_copy(update={"relevant_docs": []})
    with caplog.at_level(logging.INFO, logger="beeverforge.orchestrator"):
        _runner(tmp_path, repo, _Approves(), card=card).review_pr("#31",
                                                                  pr_url="https://forge/pr/1")
    [line] = _lines(caplog)
    assert "count=0" in line and "read=[]" in line and "unread=[]" in line, line
