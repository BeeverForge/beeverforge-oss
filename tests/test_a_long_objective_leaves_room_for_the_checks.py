"""A pull request's description on a forge that limits it keeps the checks and the review.

Seen on a deployment on Azure Repos, which accepts 4,000 characters: a card with a long objective
opened a pull request whose description was cut in the middle of its checks. What the last ones
took and counted was not there, and neither was the review. The objective stands whole on the card.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.adapters.forge.azure_devops import AzureReposForge
from beeverforge.adapters.forge.base import DESCRIPTION_CUT_NOTE, description_ceiling
from beeverforge.contracts import JobState, ReviewResult, RunResult
from beeverforge.contracts.manifest import Manifest
from beeverforge.contracts.run import CountedTests, PassAccount, ValidationResult
from beeverforge.orchestrator.description import bring_up_to_date
from beeverforge.orchestrator.machine import _OBJECTIVE_CUT, JobRunner
from tests.test_a_failing_setup_is_not_silent import _ticket

AZURE = SimpleNamespace(description_limit=AzureReposForge.description_limit,
                        description_length=AzureReposForge.description_length)
CHECKS = ("test", "lint", "types", "web")
LONG = "The first sentence says what it is for. " + "One more thing the change does. " * 200


def _body(objective: str, forge: object = AZURE, *, command: str = "") -> str:
    ran = [ValidationResult(name=n, command=command or f"run-{n}", exit_code=0, passed=True,
                            seconds=60.0 + i, limit_seconds=1800,
                            tests=CountedTests(passed=100 + i, failed=0, tool="pytest"))
           for i, n in enumerate(CHECKS)]
    host = SimpleNamespace(_say=lambda key, **kw: key, manifest=Manifest(), forge=forge)
    return JobRunner._pr_body(host, _ticket().model_copy(update={"objective": objective}), RunResult(
        ticket_id="#1", state=JobState.PR_OPEN, validations=ran, total_cost_usd=1.5,
        review=ReviewResult(decision="approved", score=90, summary="It does what was asked."),
        agent_account="> it is done", agent_account_chars=12))


def _keeps_what_only_it_says(body: str) -> None:
    rows = body.splitlines()
    for i, name in enumerate(CHECKS):
        assert any(f"`{name}`" in r and f"1 min {i:02d} s" in r and f"{100 + i} passed" in r
                   for r in rows), name
    assert any(r.startswith("## Review") for r in rows)
    assert "Cost: $1.5" in body
    assert DESCRIPTION_CUT_NOTE not in AzureReposForge._fit_description(body)


def test_a_long_objective_gives_way_and_says_where_the_rest_is():
    body = _body(LONG)
    _keeps_what_only_it_says(body)
    assert "The first sentence says what it is for." in body
    assert body.count(_OBJECTIVE_CUT) == 1


@pytest.mark.parametrize("objective, forge", [("It is short.", AZURE), (LONG, object())],
                         ids=["one that fits", "a forge with no limit"])
def test_an_objective_is_whole_where_there_is_room(objective, forge):
    body = _body(objective, forge)
    assert objective.strip() in body and _OBJECTIVE_CUT not in body


def test_a_later_pass_keeps_it_within_the_limit_and_says_it_once():
    passes = [PassAccount(kind="adjust", head=f"{n}" * 40, words="It did one more thing. " * 8)
              for n in range(6)]
    body = _body(LONG)
    for one in passes:
        body = bring_up_to_date(body, review=None, diff=None, passes=[one],
                                ceiling=description_ceiling(AZURE))
    _keeps_what_only_it_says(body)
    assert body.count(_OBJECTIVE_CUT) == 1


MANY = "a line of it\n" * 600


@pytest.mark.parametrize("block, closes_it", [
    ("```\n" + MANY + "```", "```"),
    ("~~~\n" + MANY + "~~~", "~~~"),
    ("````\n```\n" + MANY + "```\n````", "````"),
    ("````\n```\ninside\n```\n" + MANY + "````", "````"),
], ids=["a code block", "one of tildes", "cut inside a block within a block",
        "cut after the inner block closed"])
def test_a_code_block_the_cut_leaves_open_is_closed_above_the_checks(block, closes_it):
    body = _body("What it is for.\n\n" + block)
    above = [row for row in body[:body.index(_OBJECTIVE_CUT)].splitlines() if row]
    assert above[-1] == closes_it
    _keeps_what_only_it_says(body)


def test_a_comment_the_cut_leaves_open_does_not_hide_the_checks():
    body = _body("What it is for.\n\n<!-- " + MANY + "-->")
    assert "<!--" not in body[:body.index("## Validations")]
    _keeps_what_only_it_says(body)


@pytest.mark.parametrize("block", [
    "<details><summary>More</summary>\n\n" + MANY + "</details>",
    "<details>\n<DETAILS open>\n\n" + MANY + "</DETAILS>\n</details>",
], ids=["a folded block", "one inside another"])
def test_a_folded_block_the_cut_leaves_open_is_closed_above_the_checks(block):
    body = _body("What it is for.\n\n" + block)
    above = body[:body.index("## Validations")].lower()
    assert above.count("<details") == above.count("</details>") > 0
    _keeps_what_only_it_says(body)


def test_a_fold_written_inside_a_code_block_closes_nothing():
    body = _body("What it is for.\n\n```\n<details>\n" + MANY + "</details>\n```")
    assert "</details>" not in body[:body.index("## Validations")]


@pytest.mark.parametrize("tag", ["<details " + "data-x " * 900 + ">",
                                 "<details\n" + "  data-x\n" * 900 + ">"],
                         ids=["on one row", "over several rows"])
def test_a_tag_the_cut_leaves_half_written_is_dropped(tag):
    body = _body("What it is for. " + tag + "\ninside\n</details>")
    assert "<details" not in body[:body.index("## Validations")]
    _keeps_what_only_it_says(body)


def test_a_less_than_sign_in_a_sentence_is_no_tag_and_stays():
    body = _body("The answer must come in < 200 ms. " + "One more thing the change does. " * 200)
    assert "in < 200 ms. One more thing the change does. One more" in body
    _keeps_what_only_it_says(body)


def test_a_fold_named_in_a_code_span_closes_nothing():
    body = _body("What it is for.\n\n<details><summary>More</summary>\n\n"
                 "The tag `</details>` ends it.\n\n" + MANY + "</details>")
    above = [row for row in body[:body.index(_OBJECTIVE_CUT)].splitlines() if row]
    assert above[-1] == "</details>"
    _keeps_what_only_it_says(body)


def test_the_objective_gives_way_before_any_pass_line():
    passes = [PassAccount(kind="adjust", head=f"{n}" * 40, words=f"It did thing number {n}.")
              for n in range(1, 5)]
    body = bring_up_to_date(_body(LONG), review=None, diff=None, passes=passes,
                            ceiling=description_ceiling(AZURE))
    assert body.count(_OBJECTIVE_CUT) == 1
    for one in passes:
        assert one.words in body
    _keeps_what_only_it_says(body)


def test_a_long_command_is_shown_by_its_beginning():
    row = next(r for r in _body("It is short.", command="scan " + "x" * 900).splitlines()
               if "`test`" in r)
    assert "`scan xxx" in row and "…`" in row and "100 passed" in row
    assert len(row) < 300
