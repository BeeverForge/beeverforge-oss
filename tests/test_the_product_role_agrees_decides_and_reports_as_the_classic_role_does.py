"""What a session's tools that existed did less of than the classic role (#1276, ADR-0061): agree to a
requirement written before, close the questions a decision answers, keep a fact of the business,
take a fault from whoever the delivery was for, ask about a check by hand, read a card's record and
its checks, and say what waits on whom.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import pytest

from beeverforge.product.module import ProductModule
from beeverforge.product.role import ProductAnswer, RequirementDraft
from tests.a_product_session import ADMIN, OUTSIDER, ROOM, Session, git_bed, session  # noqa: F401
from tests.test_the_product_roles_tools_refuse_before_they_write import AGREED, CARD, _board


@pytest.fixture(autouse=True)
def _the_start_check_is_ready(monkeypatch):
    monkeypatch.setattr("beeverforge.actions.catalog._LiveWorld.verdict", lambda self, card: None)


def _written(session: Session, *, questions=()) -> int:
    made = session.desk().module(fresh=True).propose(
        ProductAnswer(ok=True, draft=RequirementDraft(
            title="Monthly pack", why="by hand today", must_be_true=["it holds"],
            questions=list(questions))),
        actor=ADMIN, asked_by=ADMIN, date="2026-12-18", source="test", on_own_behalf=True)
    assert made.ok, made.detail
    return int(made.number)


def _status(session: Session, number: int) -> str:
    return session.desk().module(fresh=True).context().corpus.by_number(number).status




def test_a_requirement_with_questions_open_is_not_agreed_and_they_are_named(session):
    number = _written(session, questions=["Who signs the pack?"])
    session.wrote("agree it")
    text, refused = session.call(session.desk(), "record_requirement", requirement_number=number)
    assert refused and "Nothing was done" in text and "Who signs the pack?" in text










def _did_not_work(session: Session, *, for_whom: str) -> None:
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import ACCEPTANCE, close_by_observation, open_loop
    from beeverforge.product.followup import OWNER
    from beeverforge.product.speaker import sealed

    row = open_loop(ACCEPTANCE, str(AGREED), owner=OWNER, ts="2026-12-18T10:00:00+00:00",
                    about=ROOM, context={"requester": sealed(for_whom), "issues": "7"})
    assert loop_store.write(session.project.name, [
        row, *close_by_observation([row], {(ACCEPTANCE, str(AGREED), ROOM): "did-not-work"})])


def test_the_fault_of_a_delivery_is_written_by_whoever_it_was_for_and_linked_to_it(session,
                                                                                   monkeypatch):
    _did_not_work(session, for_whom=OUTSIDER)
    linked = []
    files = ProductModule.file_defect
    monkeypatch.setattr(ProductModule, "file_defect", lambda self, **k: linked.append(
        k.get("linked")) or files(self, **k))
    session.wrote("the total is still wrong", person=OUTSIDER)
    text, refused = session.call(session.desk(person=OUTSIDER), "write_cards", cards=[CARD],
                                 fault=True, requirement_number=AGREED)
    assert not refused, text
    assert linked == ["7"] and len(_board(session)) == 1






def test_reading_a_card_tells_its_record_and_when_asked_its_checks(session, monkeypatch):
    from beeverforge.lifecycle import story
    from beeverforge.runtime import test_evidence

    text, _ = session.call(session.desk(turn="w"), "write_cards", cards=[CARD], fault=True,
                           requirement_number=AGREED)
    monkeypatch.setattr(story, "key_lines", lambda history, **k: ["merged by hand by a person"])
    monkeypatch.setattr(test_evidence, "of_card", lambda project, card: test_evidence.Evidence(
        card=card))
    monkeypatch.setattr(test_evidence, "told", lambda found, **k: f"no run of {found.card} yet")
    text, _ = session.call(session.desk(), "read_card", number="1")
    assert "## The factory's record of it\n\nmerged by hand by a person" in text
    assert "## Its checks" not in text
    text, _ = session.call(session.desk(turn="t"), "read_card", number="1", tests=True)
    assert "## Its checks\n\nno run of 1 yet" in text


def test_the_overview_says_what_waits_on_whom_and_what_could_not_be_read(session, monkeypatch):
    from beeverforge.product import blockers

    item = blockers.Blocker(key="k", group=blockers.OTHERS, what="#3 waits for its deploy",
                            why="it failed", who="the operators", holds=("4", "5"))
    monkeypatch.setattr(blockers, "now", lambda project, **k: blockers.Read(
        items=[item], unread=["jobs"]))
    text, _ = session.call(session.desk(), "overview")
    assert "# What waits, and on whom" in text
    assert "- [the operators] #3 waits for its deploy it failed (2 cards wait behind it)" in text
    assert "Not read just now: jobs" in text
