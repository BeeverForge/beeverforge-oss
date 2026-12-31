"""A test renamed after it was handed over is still found under the name the card asks for.

Seen on a deployment: the builder handed over names of its own, a later pass renamed the tests to
the names the card's criteria ask for and handed over nothing, and the job went on looking for the
old names and held the criteria as having no test.

Git, the worktree and the gates are real. Only the forge, the tracker and the two models are faked.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

import pytest
import test_walking_skeleton as spine

from beeverforge.contracts import (
    AcceptanceCriterion,
    AgentRunResult,
    Manifest,
    RunResult,
    Ticket,
)
from beeverforge.orchestrator.machine import _plan_lines
from beeverforge.orchestrator.merge_policy import plan_of

repo = spine.repo

PR = "https://forge/pr/1"


@dataclass(frozen=True)
class _Shape:
    """One stack: its test file, and how a test of a given name is written in it."""

    file: str
    written: str
    first: str       # the name the builder chose
    asked: str       # the name the card asks for
    other: str       # a third one, which nobody asked for


SHAPES = [
    _Shape("tests/test_totals.py", "def {}():\n    assert True\n",
           "test_sum_is_whole", "test_totals_are_rounded", "test_something_else"),
    _Shape("web/totals.test.js", "it('{}', () => {{}});\n",
           "adds up whole", "roundsTheTotals", "does something else"),
]


class _Agent(spine.FakeAgent):
    """Writes the test as `wrote` and hands `handed` over; its pass renames it `renamed` and hands
    over nothing."""

    def __init__(self, shape: _Shape, *, wrote: str, handed: str, renamed: str = "") -> None:
        self.shape, self.wrote, self.handed, self.renamed = shape, wrote, handed, renamed

    def _write(self, workspace, name: str) -> None:
        at = workspace.path / self.shape.file
        at.parent.mkdir(exist_ok=True)
        at.write_text(self.shape.written.format(name))

    def execute(self, *, sandbox, workspace, context) -> AgentRunResult:
        self._write(workspace, self.wrote)
        block = json.dumps({"proven_by": {"1": f"{self.shape.file}::{self.handed}"}})
        return AgentRunResult(ok=True, summary=f"done\n```json\n{block}\n```",
                              actions=["Write: a test"])

    def repair(self, *, sandbox, workspace, context, failure_log) -> AgentRunResult:
        self._write(workspace, self.renamed)
        return AgentRunResult(ok=True, summary="renamed it", actions=["Write: a test"])


def _runner(repo, tmp_path, shape: _Shape, agent: _Agent, mark: str = "#"):
    """`mark`: how the card writes one test of a file, `file#test` or `file::test`."""
    ticket = Ticket(id="#9", title="totals", objective="round the totals", repo="o/app",
                    acceptance_criteria=[AcceptanceCriterion(
                        text="the feature exists",
                        verified_by=f"new test: {shape.file}{mark}{shape.asked}")])
    return spine._runner(repo, spine.FakeTracker(ticket), Manifest(validate={"test": "true"}),
                         tmp_path, agent=agent, reviewer=spine.FakeReviewer())


def _read_after_a_pass(repo, tmp_path, shape: _Shape, renamed: str, *, mark: str = "#",
                       agent: _Agent | None = None) -> RunResult:
    agent = agent or _Agent(shape, wrote=shape.first, handed=shape.first, renamed=renamed)
    first = _runner(repo, tmp_path, shape, agent, mark).run("#9")
    assert plan_of(first).proven, first.note
    return _read_after_one_more_pass(repo, tmp_path, shape, agent, first, mark)


def _read_after_one_more_pass(repo, tmp_path, shape: _Shape, agent: _Agent, before: RunResult,
                              mark: str = "#") -> RunResult:
    """One pass that hands over nothing, then the head read again from the decision before it."""
    passed = _runner(repo, tmp_path, shape, agent, mark).repair_ci("#9", "rename it", pr_url=PR,
                                                                  human=True)
    assert passed.named_tests is None, "the pass handed over nothing"
    # as the workflow reads the new head: the pass's gates, and the names of the decision before
    decided = {**passed.decision_inputs(),
               "named_tests": before.decision_inputs()["named_tests"]}
    return _runner(repo, tmp_path, shape, agent, mark).review_pr("#9", pr_url=PR,
                                                                decided_from=decided)


def _looked_for(result: RunResult) -> list[tuple[str, bool | None]]:
    return [(n.test.partition("::")[2], n.found) for n in result.named_tests or ()]


@pytest.mark.parametrize("mark", ["#", "::"], ids=["file#test", "file::test"])
@pytest.mark.parametrize("shape", SHAPES, ids=["python", "javascript"])
def test_a_criterion_is_proven_by_the_name_the_card_asks_for_after_a_rename(repo, tmp_path, shape,
                                                                            mark):
    read = _read_after_a_pass(repo, tmp_path, shape, renamed=shape.asked, mark=mark)

    assert _looked_for(read) == [(shape.asked, True)]
    assert [i for i, _how in plan_of(read).proven] == [0]
    assert not plan_of(read).not_proven


@pytest.mark.parametrize("shape", SHAPES, ids=["python", "javascript"])
def test_with_neither_name_there_the_criterion_is_held_and_both_are_said(repo, tmp_path, shape):
    read = _read_after_a_pass(repo, tmp_path, shape, renamed=shape.other)

    assert plan_of(read).not_proven == ((0, "named-missing"),)
    assert _looked_for(read) == [(shape.first, False), (shape.asked, False)]
    said = "\n".join(_plan_lines(read)).replace("\\", "")   # its markup is escaped
    assert shape.first in said and shape.asked in said


@pytest.mark.parametrize("shape", SHAPES, ids=["python", "javascript"])
def test_after_a_reading_that_found_neither_the_cards_name_written_later_proves_it(
        repo, tmp_path, shape):
    """A later reading starts from the rows of the one before it. The card's own name, said there
    beside the handed one, is still the card's: a pass that then writes it proves the criterion."""
    agent = _Agent(shape, wrote=shape.first, handed=shape.first, renamed=shape.other)
    held = _read_after_a_pass(repo, tmp_path, shape, renamed=shape.other, agent=agent)
    assert plan_of(held).not_proven == ((0, "named-missing"),)

    agent.renamed = shape.asked
    read = _read_after_one_more_pass(repo, tmp_path, shape, agent, held)

    assert _looked_for(read) == [(shape.asked, True)]
    assert [i for i, _how in plan_of(read).proven] == [0]
    assert not plan_of(read).not_proven


@pytest.mark.parametrize("shape", SHAPES, ids=["python", "javascript"])
def test_a_handed_name_that_is_there_proves_it_though_the_cards_name_is_not(repo, tmp_path, shape):
    agent = _Agent(shape, wrote=shape.first, handed=shape.first)

    first = _runner(repo, tmp_path, shape, agent).run("#9")

    assert _looked_for(first) == [(shape.first, True)]
    assert [i for i, _how in plan_of(first).proven] == [0]


def _named_after_a_pass(repo, tmp_path, shape: _Shape, *, card: str, handed: list[str],
                        wrote: list[str]) -> RunResult:
    """A card whose one criterion asks for `card`; the builder handed `handed` over and the head
    holds the tests `wrote`."""
    class Agent(spine.FakeAgent):
        def execute(self, *, sandbox, workspace, context) -> AgentRunResult:
            at = workspace.path / shape.file
            at.parent.mkdir(exist_ok=True)
            at.write_text("".join(shape.written.format(name) for name in wrote))
            block = json.dumps({"proven_by": {"1": [f"{shape.file}::{h}" for h in handed]}})
            return AgentRunResult(ok=True, summary=f"done\n```json\n{block}\n```",
                                  actions=["Write: a test"])

    ticket = Ticket(id="#9", title="totals", objective="round the totals", repo="o/app",
                    acceptance_criteria=[AcceptanceCriterion(
                        text="the feature exists", verified_by=f"new test: {card}")])
    return spine._runner(repo, spine.FakeTracker(ticket), Manifest(validate={"test": "true"}),
                         tmp_path, agent=Agent(), reviewer=spine.FakeReviewer()).run("#9")


@pytest.mark.parametrize("shape", SHAPES, ids=["python", "javascript"])
def test_a_card_that_names_only_a_file_stands_for_no_handed_name(repo, tmp_path, shape):
    """A file would prove every criterion that names it: a handed test nobody wrote stays missing
    though the card's file is there."""
    got = _named_after_a_pass(repo, tmp_path, shape, card=shape.file,
                              handed=[shape.first, shape.other], wrote=[shape.first])

    assert _looked_for(got) == [(shape.first, True), (shape.other, False)]
    assert plan_of(got).not_proven == ((0, "named-missing"),)


@pytest.mark.parametrize("shape", SHAPES, ids=["python", "javascript"])
def test_the_cards_one_test_stands_only_for_the_handed_names_that_are_gone(repo, tmp_path, shape):
    got = _named_after_a_pass(repo, tmp_path, shape, card=f"{shape.file}#{shape.asked}",
                              handed=[shape.first, shape.other],
                              wrote=[shape.first, shape.asked])

    assert _looked_for(got) == [(shape.first, True), (shape.asked, True)]
    assert [i for i, _how in plan_of(got).proven] == [0]


@pytest.mark.parametrize("shape", SHAPES, ids=["python", "javascript"])
def test_a_handed_name_that_is_the_cards_own_is_still_a_handed_name(repo, tmp_path, shape):
    """The builder handed over the card's test and one more, and the card's is not there: it was
    handed over, so nothing stands for it."""
    got = _named_after_a_pass(repo, tmp_path, shape, card=f"{shape.file}#{shape.asked}",
                              handed=[shape.asked, shape.other], wrote=[shape.other])

    assert _looked_for(got) == [(shape.asked, False), (shape.other, True)]
    assert plan_of(got).not_proven == ((0, "named-missing"),)


@pytest.mark.parametrize("file", ["tests/c#/test_totals.py", "tests/test_c#.py"],
                         ids=["in a folder's name", "in the file's own name"])
def test_a_hash_in_the_path_is_still_a_file_of_the_card(repo, tmp_path, file):
    shape = _Shape(file, "def {}():\n    assert True\n", "test_sum_is_whole", "", "")
    class Agent(spine.FakeAgent):
        def execute(self, *, sandbox, workspace, context) -> AgentRunResult:
            at = workspace.path / shape.file
            at.parent.mkdir(parents=True, exist_ok=True)
            at.write_text(shape.written.format(shape.first))
            return AgentRunResult(ok=True, summary="done", actions=["Write: a test"])

    ticket = Ticket(id="#9", title="totals", objective="round the totals", repo="o/app",
                    acceptance_criteria=[AcceptanceCriterion(
                        text="the feature exists", verified_by=f"new test: {shape.file}")])
    got = spine._runner(repo, spine.FakeTracker(ticket), Manifest(validate={"test": "true"}),
                        tmp_path, agent=Agent(), reviewer=spine.FakeReviewer()).run("#9")

    assert [(n.test, n.found) for n in got.named_tests or ()] == [(shape.file, True)]
