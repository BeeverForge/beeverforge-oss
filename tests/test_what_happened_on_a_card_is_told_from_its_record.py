"""What happened on a card is read from ITS RECORD: the workspace repair, each pass and who asked
for it, what each pass changed or put back, the review's word, the merge and the deploy
(`lifecycle/story.py`, read by the role's card tool).

SEEN ON A DEPLOYMENT: asked what happened on a card, the product owner said a review had rejected
it for an unrequested file, a second had approved it, and it merged. It never said the workspace
could not be prepared, that the builder's repair changed a requirements file, nor that the Tech
Lead's pass put that file back as it was — all of it in the card's record.

THE RULES.
  1. A pass on the pull request records what it changed and which files it put back as the base has
     them (`JobRunner._what_the_pass_changed`, the `adjusted` row).
  2. The record's lines say each pass with who asked and what it changed; a pass from before the
     record said it is said as not recorded.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.lifecycle import story
from beeverforge.lifecycle.record import History, Row
from beeverforge.product import board_claims

REPAIR = {"command": "pip install -r requirements-dev.txt", "exit_code": 1,
          "changed": ["requirements-dev.txt"], "head": "abcdef1234567890"}
PR = "https://forge.example/acme/web/pull/9"


def _row(seq, event, *, by="the workflow", why="", facts=None, ts=None):
    return Row(card="107", seq=seq, event_id=f"107-{seq}", event=event, by=by, why=why,
               ts=ts or f"2026-12-14T1{seq}:00:00+00:00", facts=dict(facts or {}))


def _the_card_of_the_report():
    from beeverforge.contracts.run import SetupRepair

    repaired = SetupRepair(**REPAIR)
    return History(rows=(
        _row(1, "filed", by="ana"),
        _row(2, "picked_up"),
        _row(3, "pr_opened", facts={"pr_url": PR, "review": "rejected", "setup_repair": {
            **REPAIR, "said": repaired.said(pr_url=PR)}}),
        _row(4, "adjusted", by="the Tech Lead", why="remove the file nobody asked for",
             facts={"pass_number": 1, "pr_url": PR, "changed": ["requirements-dev.txt"],
                    "restored": ["requirements-dev.txt"]}),
        _row(5, "merged", facts={"pr_url": PR, "note": "merged by the policy"}),
        _row(6, "delivered"),
    ))


def _lines(history) -> str:
    return "\n".join(story.key_lines(history, card="107", language="en"))


def test_THE_DEFECT_the_record_says_the_repair_the_pass_and_what_the_pass_put_back():
    said = _lines(_the_card_of_the_report())

    assert "`pip install -r requirements-dev.txt` failed (exit 1)" in said, said
    pass_line = next(x for x in said.splitlines() if "Pass 1" in x)
    assert "asked by the Tech Lead" in pass_line, pass_line
    assert "put back `requirements-dev.txt` as it was" in pass_line, pass_line
    order = [said.index(w) for w in ("could not be prepared", "review", "Pass 1", "Merged")]
    assert order == sorted(order), "the lines are not in the order things happened"


def test_a_pass_from_before_the_record_said_what_it_changed_says_it_was_not_recorded():
    history = History(rows=(_row(1, "adjusted", by="ana", why="rename it",
                                 facts={"pass_number": 1}),))

    assert "what it changed was not recorded" in _lines(history)


def test_a_pass_that_changed_a_file_and_put_nothing_back_says_so_plainly():
    history = History(rows=(_row(1, "adjusted", by="ana", why="rename it", facts={
        "pass_number": 2, "changed": ["a.py"], "restored": []}),))

    said = _lines(history)

    assert "it changed `a.py`" in said and "put back" not in said


def test_a_card_with_no_record_has_no_lines():
    assert story.key_lines(History(rows=()), card="107") == []


def test_the_story_and_the_record_text_carry_the_passes_too():
    told = story.story(_the_card_of_the_report(), card="107")

    [one] = told.passes
    assert "pass 1" in one.said and "put back" in one.said and one.by == "the Tech Lead"
    text = story.told({"107": _the_card_of_the_report()}, project="acme")
    assert "- pass: " in text and "put back `requirements-dev.txt`" in text
    assert told.facts()["passes"][0]["said"] == one.said


@pytest.mark.parametrize("text", [
    "What happened on #107?", "what happened with #107", "What is the story of #107?",
    "O que aconteceu no #107?", "O que se passou com o #107?", "Qual é o histórico do #107?"])
def test_a_question_about_what_happened_on_a_card_asks_for_its_story(text):
    assert board_claims.asked(text).story == ["107"]


@pytest.mark.parametrize("text", [
    "Em que ponto está o #108?", "Qual é o ponto de situação do #108?",
    "Em que estado está o #108?"])
def test_asking_how_far_a_card_got_asks_for_its_state(text):
    # live, 2026-12-15: "Em que ponto está o #N?" — the usual way to ask it in Portuguese — was read
    # as no question about the card, so the platform's own line (who recorded what, and when) was
    # never added to the answer
    assert board_claims.asked(text).states == ["108"]


@pytest.mark.parametrize("text", [
    "Where is #107?", "Put #107 in the queue.", "What is the weather?", "Thanks for #107."])
def test_any_other_message_asks_for_no_story(text):
    assert board_claims.asked(text).story == []


# ── the pass records what it changed ───────────────────────────────────────────────────────────

class _Box:
    """The sandbox's git, answering what the runner asks of it."""

    def __init__(self, touched: str, rc: int = 0) -> None:
        self.touched, self.rc = touched, rc

    def run(self, *, workspace, command, timeout):
        assert command.startswith("git diff --name-only before..after")
        return self.rc, self.touched


def _runner(box, *, head="after", paths_after=frozenset()):
    return SimpleNamespace(sandbox=box, _head=lambda _ws: head,
                           _pr_paths_or_none=lambda _ws, _base: set(paths_after))


def _measured(runner, *, before_paths):
    from beeverforge.orchestrator.machine import JobRunner

    return JobRunner._what_the_pass_changed(runner, object(), "main", "before", before_paths)


def test_a_pass_records_the_files_it_changed_and_the_ones_it_put_back():
    runner = _runner(_Box("requirements-dev.txt\nsrc/a.py\n"), paths_after={"src/a.py"})

    changed, put_back = _measured(runner, before_paths={"requirements-dev.txt", "src/a.py"})

    assert changed == ["requirements-dev.txt", "src/a.py"]
    assert put_back == ["requirements-dev.txt"], "it was in the change before the pass, not after"


def test_a_file_the_pass_added_is_changed_and_never_put_back():
    runner = _runner(_Box("src/new.py\n"), paths_after={"src/new.py"})

    assert _measured(runner, before_paths=set()) == (["src/new.py"], [])


def test_a_pass_that_pushed_nothing_or_that_git_could_not_measure_claims_nothing():
    same = _runner(_Box("a.py\n"), head="before")
    assert _measured(same, before_paths=set()) == ([], [])
    unread = _runner(_Box("", rc=128))
    assert _measured(unread, before_paths=set()) == ([], [])
    unmeasured = _runner(_Box("a.py\n"), paths_after={"a.py"})
    assert _measured(unmeasured, before_paths=None) == (["a.py"], [])


def test_the_adjusted_row_carries_what_the_pass_changed_when_it_was_measured(monkeypatch):
    import asyncio

    from beeverforge.lifecycle import transition as door
    from beeverforge.runtime.temporal import activities
    from beeverforge.runtime.temporal.io import AdjustedInput

    seen: list[dict] = []
    monkeypatch.setattr(activities, "ProjectRegistry", lambda: SimpleNamespace(
        get=lambda name: SimpleNamespace(name=name, language="en")))
    monkeypatch.setattr(activities, "_tracker_for", lambda project: None)
    import beeverforge.lifecycle as lifecycle

    monkeypatch.setattr(lifecycle, "transition", lambda project, issue, event, **kw: (
        seen.append(kw["facts"]) or SimpleNamespace(refused="", effects=[])))
    assert door is not None

    def run(**more):
        asyncio.run(activities.card_adjusted(AdjustedInput(
            project="acme", issue="107", pr_url=PR, pass_number=1, by="the Tech Lead",
            instruction="remove the file", **more)))

    run(changed=["requirements-dev.txt"], restored=["requirements-dev.txt"], measured=True)
    run()

    assert seen[0]["changed"] == ["requirements-dev.txt"]
    assert seen[0]["restored"] == ["requirements-dev.txt"]
    assert "changed" not in seen[1], "a pass nobody measured says nothing it does not know"
