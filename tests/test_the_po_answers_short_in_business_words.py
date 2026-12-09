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
    assert "three to five sentences" in answer and "about eighty words" in answer
    assert "at most ONE question" in answer
    assert "Offer the detail instead of giving it" in answer


def test_the_instruction_of_the_answer_points_at_the_rule(answer):
    assert 'the way "How you talk" says: a few sentences and one question at most' in answer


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
