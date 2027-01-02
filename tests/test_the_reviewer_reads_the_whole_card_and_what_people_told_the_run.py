"""The delivery reviewer reads the whole card and what people told the run on it, as the builder does
(BOSS-171).

It read the title, the objective, the criteria and three sections; a section under any other
heading, the text above the first heading, the decision a person gave, the words that lifted the
card's hold and what the last merged change still got wrong never reached it. So it could call
work a person asked for on the card "unrequested scope".
"""

from __future__ import annotations

import re

import pytest

from beeverforge.adapters.reviewer.base import ReviewInput
from beeverforge.adapters.reviewer.claude_code import ClaudeCodeReviewer
from beeverforge.adapters.reviewer.fit import guidelines_for, review_prompt_size
from beeverforge.adapters.reviewer.harness import build_review_prompt
from beeverforge.adapters.tracker.parse import parse_ticket_body
from beeverforge.contracts import Manifest

PROMPTS = [pytest.param(build_review_prompt, id="harness"),
           pytest.param(lambda ri: ClaudeCodeReviewer()._prompt(ri), id="claude_code")]

WRONG = "The export drops every row after the first thousand."
DESIGN = "Use one queue per tenant, never a shared one."
ABOVE = "Asked by the finance team on a Friday."
SIMPLE = """## Objective
Export the report.

## Context
Finance needs it monthly.

## Acceptance criteria
- The export holds every row.

## In scope
- the export

## Out of scope
- the import
"""
WIDE = f"""{ABOVE}

## Objective
Export the report.

## What is wrong today
{WRONG}

## Acceptance criteria
- The export holds every row.

## Design
{DESIGN}
"""


def _ticket(body: str):
    return parse_ticket_body(id="#1", title="Export", body=body, repo="acme/shop")


def _input(body: str, **more) -> ReviewInput:
    return ReviewInput(ticket=_ticket(body), diff="+ x", **more)


def _same_marker(prompt: str) -> str:
    return re.sub(r"(<<<(?:end )?data )[0-9a-f]+>>>", r"\1N>>>", prompt)


@pytest.mark.parametrize("prompt", PROMPTS)
def test_sections_the_parser_does_not_name_and_the_text_above_reach_the_reviewer_fenced(prompt):
    text = prompt(_input(WIDE))

    for written in (WRONG, DESIGN, ABOVE, "What is wrong today", "Design"):
        assert written in text
    blocks = re.findall(r"<<<data ([0-9a-f]+)>>>\n(.*?)\n<<<end data \1>>>", text, flags=re.S)
    fenced = [inside for _, inside in blocks if "### What is wrong today" in inside]
    assert len(fenced) == 1
    for written in (WRONG, DESIGN, ABOVE):
        assert written in fenced[0]


@pytest.mark.parametrize("prompt", PROMPTS)
def test_what_was_said_on_the_card_is_handed_in_the_persons_words_as_asked_for(prompt):
    ri = _input(SIMPLE, decision="DECISION A — keep both (chosen by Ana)",
                said_since=["Ship it with the extra column, please."],
                another_pass=WRONG)

    text = prompt(ri)

    heading = "Said on the card"
    assert heading in text
    for words in ("DECISION A — keep both (chosen by Ana)",
                  "Ship it with the extra column, please.", WRONG):
        assert words in text
        assert re.search(rf"<<<data ([0-9a-f]+)>>>\n{re.escape(words)}\n<<<end data \1>>>", text)
    assert "not unrequested scope" in text.split(heading)[1]


@pytest.mark.parametrize("prompt", PROMPTS)
def test_a_card_with_only_the_named_sections_and_nothing_said_reads_as_before(prompt):
    ri = _input(SIMPLE)
    text = prompt(ri)

    assert "Also written on the card" not in text
    assert "Said on the card" not in text
    headings = re.findall(r"^## (.+?) — DATA", text, flags=re.M)
    assert headings == ["Scope (in scope)", "Context", "Out of scope"]
    assert _same_marker(text) == _same_marker(prompt(ri.model_copy(
        update={"decision": "", "said_since": [], "another_pass": ""})))


def test_a_long_card_keeps_its_criteria_whole_and_the_guidelines_fit_what_it_leaves(
        tmp_path, monkeypatch):
    from beeverforge.contracts.manifest import DocRoles

    monkeypatch.setenv("BEEVERFORGE_PROMPT_BUDGET", "80000")
    (tmp_path / "g.md").write_text("g" * 30_000)
    manifest = Manifest(validate={"test": "true"}, docs=DocRoles(guidelines=["g.md"]))
    short = _input(SIMPLE)
    long = _input(WIDE + "\n## Notes\n" + "n" * 45_000)

    for ri in (short, long):
        ri = ri.model_copy(update={"guidelines": guidelines_for(manifest, tmp_path, ri)})
        assert "The export holds every row." in build_review_prompt(ri)
        assert review_prompt_size(ri) <= 80_000 + 2_000
    whole = guidelines_for(manifest, tmp_path, short)
    cut = guidelines_for(manifest, tmp_path, long)
    assert len(cut[0]) < len(whole[0]), "the card's long section left less room for the guidelines"
    assert "n" * 45_000 in build_review_prompt(long)


@pytest.mark.parametrize("prompt", PROMPTS)
def test_a_review_input_built_before_this_change_still_builds_and_reviews(prompt):
    old = _input(SIMPLE).model_dump()
    for field in ("decision", "said_since", "another_pass"):
        old.pop(field)

    ri = ReviewInput.model_validate(old)

    assert (ri.decision, ri.said_since, ri.another_pass) == ("", [], "")
    assert "# Ticket #1" in prompt(ri)



def test_the_runner_hands_the_reviewer_what_the_builder_is_handed_of_the_words_of_people():
    from types import SimpleNamespace

    from beeverforge.orchestrator.machine import JobRunner

    run = SimpleNamespace(
        _decision="DECISION B — later", _another_pass=WRONG,
        _said_since=[{"author": "ana", "body": "Go ahead.", "standing": "requester"},
                     {"author": "bo", "body": "idle remark", "standing": ""}])

    said = JobRunner._said_for_review(run)

    assert said["decision"] == "DECISION B — later" and said["another_pass"] == WRONG
    assert said["said_since"] == ["Go ahead."], "a remark of someone who may not instruct is not"
