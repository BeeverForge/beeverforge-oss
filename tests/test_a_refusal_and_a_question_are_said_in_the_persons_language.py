"""What the platform says to a person is in their language whole: no clause of another inside it.

WHAT HAPPENED (a test product, Portuguese conversations, one evening).
  (a) A wait was refused in Portuguese with an English clause in the middle: "não pode esperar por
      79, which already waits for it…". The Portuguese sentence was filled with a detail the rule
      had written in English.
  (b) After a requirement was filed, the platform said "…A primeira: How many days without use
      count as 'a long time'?" in a Portuguese conversation. The question is quoted when its words
      say it is the person's language, and also when they do not say: a long question with one
      English marker word was "not known", and quoted.

THE RULES.
  1. Why a card cannot wait for another — itself, a card the board does not hold, a circle — is
     said in the person's language, the circle shown as it is. Every door that refuses a wait fills
     the sentence with that, never with the rule's English clause (the census below).
  2. A question in the records' language is quoted only when its words say it IS the person's
     language; when they cannot tell, the sentence that does not quote it is said.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from beeverforge.product import voice, waits_written
from beeverforge.product.module import _a_wait_that_cannot_be
from beeverforge.product.triage import Ticket
from tests.the_tree_read_once import parsed

ROOT = Path(__file__).resolve().parent.parent
BODY = "## Objective\n\nCount the records.\n\n## Acceptance criteria\n\n- [ ] the count is shown\n"


def _waiting(*on: str) -> str:
    return f"---\ndepends_on: {json.dumps(list(on))}\n---\n\n{BODY}" if on else BODY


BOARD = [Ticket(number="79", title="Store", body=_waiting("#80")),
         Ticket(number="80", title="Show", body=_waiting())]


# ── 1. a refusal ─────────────────────────────────────────────────────────────────────────────────

def test_THE_CONVERSATION_a_wait_refused_in_portuguese_has_no_english_clause():
    said = waits_written.a_wait_refused("80", _waiting(), _waiting("#79"),
                                        board=lambda: (BOARD, ""), language="pt-BR")

    assert said is not None and said.said == (
        "o #80 não pode esperar por #79, que já espera por ele (#80 → #79 → #80). Nada mudou."), \
        said


@pytest.mark.parametrize("number, wait, en, pt", [
    ("80", "#80", "itself (#80)", "ele mesmo (#80)"),
    ("80", "#99", "#99, which is not on the board", "#99, que não está no quadro"),
    ("80", "#79", "#79, which already waits for it (#80 → #79 → #80)",
     "#79, que já espera por ele (#80 → #79 → #80)"),
])
def test_why_a_card_cannot_wait_is_said_in_either_language(number, wait, en, pt):
    bad = _a_wait_that_cannot_be(number, [wait], BOARD)

    assert bad == en, "the rule's own clause, which the log and the operators read, changed"
    assert voice.wait_cannot_be(bad, language="en") == en
    assert voice.wait_cannot_be(bad, language="pt-BR") == pt
    assert voice.wait_cannot_be(bad, language="pt-PT") == pt


def test_a_clause_with_no_reason_known_is_said_as_it_was():
    assert voice.wait_cannot_be("#7, for a reason of its own", language="pt-BR") == (
        "#7, for a reason of its own")


def _refusals_of_a_wait() -> list[tuple[str, int, ast.expr | None]]:
    """Every `correction_refused("dependency", …)` of the package: where, and its `detail`."""
    found = []
    for path in sorted((ROOT / "beeverforge").rglob("*.py")):
        tree = parsed(path)
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr",
                                                                               "")) ==
                    "correction_refused" and node.args and isinstance(node.args[0], ast.Constant)
                    and node.args[0].value == "dependency"):
                detail = next((k.value for k in node.keywords if k.arg == "detail"), None)
                found.append((str(path.relative_to(ROOT)), node.lineno, detail))
    return found


@pytest.mark.whole_tree
def test_every_door_that_refuses_a_wait_says_why_in_the_persons_language():
    """THE CENSUS: a refusal of a wait is filled with `voice.wait_cannot_be`, never with the rule's
    English clause — one door fixed and the next left as it was is the defect again."""
    doors = _refusals_of_a_wait()

    assert len(doors) >= 3, doors
    wrong = [f"{where}:{line}" for where, line, detail in doors
             if not (isinstance(detail, ast.Call)
                     and getattr(detail.func, "id", getattr(detail.func, "attr", ""))
                     == "wait_cannot_be")]
    assert not wrong, f"a wait refused with a detail no language reads: {wrong}"


# ── 2. a question quoted ─────────────────────────────────────────────────────────────────────────

QUESTION = "How many days without use count as 'a long time'?"


@pytest.mark.parametrize("language, first, quoted", [
    ("pt-BR", QUESTION, False),
    ("pt-BR", "Do the archived rows go in it?", False),
    ("pt-BR", "Quem recebe o arquivo exportado?", True),
    ("en", "Who receives the exported file?", True),
    ("en", "Quem recebe o arquivo exportado?", False),
], ids=["THE-CONVERSATION", "cannot-tell", "pt-with-pt", "en-with-en", "en-with-pt"])
def test_a_question_is_quoted_only_when_its_words_say_it_is_the_persons_language(
        language, first, quoted):
    said = voice.written_up(title="Dormant accounts", url="u", number=7, language=language,
                            questions=[first, "Who is told?"])

    assert (first in said) is quoted, said
