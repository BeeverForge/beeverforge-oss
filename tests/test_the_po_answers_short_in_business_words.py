"""The PO answers in a few sentences, in business words (#76525).

People copied the PO's answers into ChatGPT to understand them: the median answer was 277 words on
one factory and 457 on another, and between a tenth and a quarter of the answers named source files.
The cause was in the instructions: the role was ordered to read the code and cite the file, its
length rule was "be concise", and one line said "length is not a problem".

What is pinned is the PROMPT of an answer (the model's own length is measured on the factory, not
here): it carries a rule for a chat answer, it asks for one question at a time and detail on
request, it speaks only about the business, and it no longer orders a file to be cited anywhere.
Nothing cuts the model's text at runtime.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.the_product_role_as_recorded import the_prompts

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def answer(tmp_path_factory) -> str:
    return the_prompts(tmp_path_factory.mktemp("answer"))["prompts/answer.txt"].decode()


def test_the_answer_prompt_carries_the_rule_for_a_chat_answer(answer):
    assert "# How you talk" in answer
    rule = answer.split("# How you talk", 1)[1].split("\n# ", 1)[0]
    assert "at most three sentences" in rule and "about sixty words" in rule
    assert "at most ONE question" in rule
    assert "Offer the detail instead of giving it" in rule
    # a list is short, and says how much is left out (the status answer listed many cards)
    assert "at most three items" in rule and "how many more there are" in rule
    assert "only when the person asks for detail" in rule
    assert "Follow the person on length" in rule and "too long" in rule and "more detail" in rule


def test_the_instruction_of_the_answer_points_at_the_rule(answer):
    assert 'the way "How you talk" says: a few sentences and one question at most' in answer


def test_the_source_is_read_and_never_cited(answer):
    assert "say what the product does, never the file or the repository" in answer


def test_the_answer_prompt_speaks_only_about_the_business(answer):
    assert "the problem, who has it, what must be true, what stays out" in answer
    assert "Never say a file name, a path, code" in answer
    for word in ("ticket", "PR", "job", "workflow", "sandbox", "frame"):
        assert re.search(rf"\b{word}\b", answer.split("# How you talk", 1)[1].split("\n# ", 1)[0])


def test_the_model_may_read_but_not_say_and_an_engineer_who_asks_may_be_told(answer):
    rule = answer.split("# How you talk", 1)[1].split("\n# ", 1)[0]
    assert "read the project to understand it" in rule
    assert "explicitly asks for technical detail" in rule


@pytest.mark.parametrize("order", [
    "Cite the file you read",
    "name the file that does it",
    "a file and line, an issue number",
    "Length is not a problem",
])
def test_no_instruction_orders_a_file_to_be_cited_or_the_answer_to_be_long(answer, order):
    assert order not in answer


def test_the_default_role_no_longer_orders_a_file_and_line():
    role = (ROOT / "beeverforge" / "org_defaults" / "roles" / "product.md").read_text()
    assert "a file and\nline" not in role and "file and line" not in role
    assert "never quote a file" in role


def test_the_old_length_rule_is_gone():
    source = (ROOT / "beeverforge" / "product" / "role.py").read_text()
    assert "Be concise and concrete; no preamble" not in source
    assert "Length is not a problem" not in source


# ═══ no factory internals in an answer about what is being done (2026-12-09) ════════════════════
#
# Asked "what is being done right now?", the PO said the engine that fetches work from the TO-DO
# column was paused and that whoever operates it must update it to a version of the factory, and it
# wrote column names in capitals. A business person owns none of that.

def _register(answer: str) -> str:
    """The rule as one run of words: where a line breaks is not what the rule says."""
    return " ".join(answer.split("# How you talk", 1)[1].split("\n# ", 1)[0].split())


def test_the_register_keeps_the_factory_s_insides_from_a_business_person(answer):
    rule = _register(answer)

    assert "what is being built, what waits for whom, what is delivered" in rule
    for inside in ("the engine", "the poller", "versions of the factory", "who operates it",
                   "column names in capitals"):
        assert inside in rule, f"the rule does not name {inside!r}"
    assert "nothing is being built right now; the factory is paused" in rule
    assert "how the factory works" in rule, "an engineer or admin who asks HOW may get more"


def test_the_briefing_tells_the_role_to_say_the_situation_in_business_words():
    from types import SimpleNamespace

    from beeverforge.product.role import ProductRole

    class _Harness:
        name = "recording"

    role = ProductRole(_Harness(), briefing=SimpleNamespace(lines=["moving: 2 cards"], raw=False),
                       mounted={"docs": "docs", "code": "code", "facts": ".facts-ab12"})
    prompt = role._prompt("say what is being done", "## Question\nwhat is being done?",
                          audience="client", briefed=True)
    situation = prompt.split("# The situation now", 1)[1].split("\n# ", 1)[0]

    assert "business words" in situation
    assert "never the engine, the poller, a version of the factory, who operates it" in situation
    assert "nothing is being built right now; the factory is paused" in situation
