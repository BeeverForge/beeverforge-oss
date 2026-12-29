"""The arms of the knowledge map's comparison are said once, and the vocabulary publishes them.

WHAT WAS MISSING. The dashboard compares tickets by the arm they ran in, and no read carried the
arms' words, so a front end spelled them itself: its labels, which arm is a control, and that `off`
means "this project did not opt into the map", which is one of the two reasons a job records `off`.

THE RULE THIS FILE HOLDS:
  1. `knowledge_arms` names every arm in order, with its words and its part in the comparison;
  2. an arm a job can record is one the vocabulary names;
  3. the difference the dashboard works out takes the treatment, and the control, that the
     vocabulary says it does.
"""

from __future__ import annotations

import ast
import inspect
import json
import textwrap
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.api import metrics_view
from beeverforge.api.app import server_words
from beeverforge.knowledge import experiment
from beeverforge.orchestrator import JobRunner

ROOT = Path(__file__).resolve().parents[1]


def _published(part: str) -> list[str]:
    return [arm["key"] for arm in server_words()["knowledge_arms"] if arm["part"] == part]


# ── 1. the vocabulary carries the arms ──────────────────────────────────────────────────────────

def test_the_vocabulary_names_each_arm_its_words_and_its_part():
    said = server_words()["knowledge_arms"]

    assert [(arm["key"], arm["part"]) for arm in said] == [
        ("injected", "treatment"), ("off", "control"), ("unavailable", "control"),
        ("pre_okf", "baseline")]
    for arm in said:
        assert set(arm) == {"key", "label", "what", "part"} and arm["label"] and arm["what"], arm
    assert len({arm["label"] for arm in said}) == len(said)
    # both reasons a job records `off` for, as the cases below drive them
    assert all(reason in said[1]["what"] for reason in ("the project", "the experiment"))


def test_the_committed_words_are_the_ones_the_code_generates():
    from beeverforge.api import vocabulary

    committed = json.loads((ROOT / vocabulary.COMMITTED).read_text(encoding="utf-8"))

    assert committed == server_words(), f"write it again: {vocabulary.COMMAND}"


# ── 2. what a job records is an arm the vocabulary names ────────────────────────────────────────

@pytest.mark.parametrize(("opted_in", "assigned", "given", "recorded"), [
    (False, "", "", "off"),                         # the project turns the map off …
    (True, "off", "", "off"),                       # … or the experiment left this ticket without
    (True, "injected", "THE MAP", "injected"),
    (True, "", "THE MAP", "injected"),              # no experiment is running
    (True, "", "", "unavailable"),
])
def test_a_job_records_an_arm_the_vocabulary_names(monkeypatch, opted_in, assigned, given,
                                                   recorded):
    monkeypatch.setenv(experiment.ARM_ENV, assigned)
    runner = JobRunner.__new__(JobRunner)
    runner.manifest, runner._knowledge_map = SimpleNamespace(knowledge_map=opted_in), given

    assert runner.knowledge_arm() == recorded
    assert recorded in _published("treatment") + _published("control")


def _answers(node: ast.expr) -> list[ast.expr]:
    return (_answers(node.body) + _answers(node.orelse) if isinstance(node, ast.IfExp) else [node])


def test_no_other_arm_can_be_recorded():
    """Every answer `knowledge_arm` has, read from its code: a fifth one, with no case above, is
    still held to the vocabulary."""
    code = ast.parse(textwrap.dedent(inspect.getsource(JobRunner.knowledge_arm)))
    answers = [answer for node in ast.walk(code) if isinstance(node, ast.Return)
               for answer in _answers(node.value)]
    arms = {getattr(experiment, answer.id) if isinstance(answer, ast.Name)
            else ast.literal_eval(answer) for answer in answers}

    assert arms == set(_published("treatment") + _published("control"))


# ── 3. the difference is between the arms the vocabulary says ───────────────────────────────────

def _tasks(*arms: str) -> list[dict]:
    return [{"knowledge": arm, "tokens": 100 + n, "cost_usd": 1.0, "turns": 5}
            for n, arm in enumerate(arms)]


def test_the_control_is_the_first_one_the_vocabulary_lists_that_has_tickets():
    (treatment,), controls = _published("treatment"), _published("control")

    for n, control in enumerate(controls):
        # the arms from the last to the first, so the order they are met in decides nothing
        ran = [*reversed(controls[n:]), treatment]
        delta = metrics_view._knowledge_ab(_tasks(*ran))["delta"]

        assert (delta["treatment"], delta["control"]) == (treatment, control)


def test_a_ticket_with_no_arm_is_the_baselines_and_is_compared_with_nothing():
    (treatment,), (baseline,) = _published("treatment"), _published("baseline")

    read = metrics_view._knowledge_ab(_tasks(treatment, "", ""))

    assert read["baseline"]["tasks"] == 2 and baseline not in read["arms"]
    assert read["delta"] is None
