"""The product owner, asked about a requirement, reads every question it leaves open — whole, from the
requirement as it is recorded — and never quotes one in a language the person is not speaking.

SEEN ON A DEPLOYMENT: a requirement was recorded as a proposal with several questions open. Asked
what it still lacked, the product owner listed all of them but the last, and said that one was cut
in what it could see. The turn made one model call, and the role answered from what its prompt
held: the reminder of each requirement's open questions names how many there are and the first one
alone (`known.open_lines`, by design), and the requirement's text reached the role only as a hit of
the search before the turn, which carries the first 700 characters of an item. The last question
was past them. And the reply right after the requirement was recorded quoted its first question in
the records' language inside a sentence in the person's: the requirement keeps its questions in the
language its records are written in, and that sentence is a template of ours.

What these pin:

  1. an answer whose message names a requirement with questions open — or whose conversation named
     it last — reads every one of them, whole and numbered, from the requirement's document, past
     any excerpt's length, in the lean prompt and in the one it replaced;
  2. the reminder of the others stays the short one: how many, and the first;
  3. the list is bounded by a generous limit, and where it is cut it says so and names the file;
  4. the platform's own sentence quotes an open question only in the person's language.
"""

from __future__ import annotations

import pytest

from beeverforge.product import known, voice
from beeverforge.product.corpus import Corpus, Requirement
from beeverforge.product.role import ProductRole

#: Four questions, as the role records them in the project's language — the fourth after more than
#: a search hit's excerpt of the document.
QUESTIONS = ["Which statement columns go in the export?",
             "Are the statements of a closed account exported, or left out?",
             "Should an export with no statement in the period be sent at all, and to whom?",
             "Is the export's period always one month, or may each team choose its own?"]


def _req(number: int = 12, questions=tuple(QUESTIONS), *, status: str = "proposed",
         title: str = "Monthly export of the statements") -> Requirement:
    criteria = "\n".join(f"- [ ] the export names the account, its owner and the day of each "
                         f"statement, in layout number {n}" for n in range(1, 8))
    body = (f"## Statement\n\nAcme's finance team receives every statement of the month as one "
            f"file.\n\n## What must be true\n\n{criteria}\n")
    if questions:
        body += "\n## Open questions\n\n" + "\n".join(f"- {q}" for q in questions) + "\n"
    return Requirement(number=number, slug="statement-export", title=title, status=status,
                       path=f"requirements/{number:04d}-statement-export.md", body=body)


class _Asked(Exception):
    pass


def _prompt(monkeypatch, corpus: Corpus, question: str, *, conversation: str = "",
            lean: bool = False) -> str:
    """The prompt an answer to `question` hands the model, as the role writes it."""
    seen: dict[str, str] = {}

    def _ask(self, sandbox, workspace, prompt, phase):
        seen["prompt"] = prompt
        raise _Asked()

    monkeypatch.setattr(ProductRole, "_ask", _ask)
    monkeypatch.setenv("BEEVERFORGE_PRODUCT_LEAN", "on" if lean else "off")
    role = ProductRole(None, corpus=corpus, language="en", spoken="pt-BR",
                       mounted={"docs": "docs", "facts": "facts"} if lean else {})
    role.lookup_written = lean
    with pytest.raises(_Asked):
        role.answer(sandbox=None, workspace=None, question=question, conversation=conversation)
    return seen["prompt"]


def _listed(prompt: str, questions=QUESTIONS) -> list[str]:
    return [q for n, q in enumerate(questions, 1) if f"  {n}. {q}" in prompt]


# ── 1. every question, whole ─────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("lean", [True, False], ids=["lean", "as-before"])
def test_an_answer_about_a_requirement_reads_every_question_it_leaves_open(monkeypatch, lean):
    req = _req()
    assert req.body.index(QUESTIONS[3]) > 700, "the fourth question must lie past an excerpt"

    prompt = _prompt(monkeypatch, Corpus(requirements=[req]),
                     "Quais perguntas do requisito 12 continuam abertas?", lean=lean)

    assert _listed(prompt) == QUESTIONS, prompt[-3000:]
    assert "REQ-0012" in prompt and "4 questions open" in prompt
    assert "every one" in prompt and "the person's language" in prompt


@pytest.mark.parametrize("question, conversation, read", [
    ("E a última?", "[product owner] O requisito 12 tem 4 perguntas.\n[person] certo", True),
    ("E a última?", "[product owner] O requisito 12 tem 4 perguntas.\n"
                    "[person] e o requisito 2?", False),
    ("Como está o quadro?", "", False)],
    ids=["named-last", "another-named-last", "none-named"])
def test_the_requirement_in_focus_is_the_one_the_conversation_named_last(
        monkeypatch, question, conversation, read):
    corpus = Corpus(requirements=[_req(), _req(2, questions=(), title="The list")])

    prompt = _prompt(monkeypatch, corpus, question, conversation=conversation)

    assert (_listed(prompt) == QUESTIONS) is read, prompt[-3000:]


# ── 2. the reminder stays short ──────────────────────────────────────────────────────────────────

def test_the_others_are_reminded_by_how_many_and_the_first(monkeypatch):
    corpus = Corpus(requirements=[_req(), _req(13, title="Yearly export of the statements")])

    prompt = _prompt(monkeypatch, corpus, "Quais perguntas do requisito 12 continuam abertas?")

    assert f"REQ-0013 — 4 questions open; the first: “{QUESTIONS[0]}”" in prompt
    assert prompt.count(f"  4. {QUESTIONS[3]}") == 1, "the requirement not asked about was listed"
    plain = ProductRole(None, corpus=corpus)
    assert "  4. " not in "\n".join(plain._requirements_pointer(None)), (
        "a prompt that answers nobody carries the whole list")


def test_what_an_answer_was_about_is_not_carried_to_the_next_prompt(monkeypatch):
    monkeypatch.setattr(ProductRole, "_ask", lambda *_a, **_k: (_ for _ in ()).throw(_Asked()))
    role = ProductRole(None, corpus=Corpus(requirements=[_req()]))
    with pytest.raises(_Asked):
        role.answer(sandbox=None, workspace=None, question="E o requisito 12?")

    assert "  4. " not in "\n".join(role._requirements_pointer(None))


# ── 3. bounded, and the cut said ─────────────────────────────────────────────────────────────────

def test_a_list_past_the_limit_says_where_it_was_cut_and_names_the_file(monkeypatch):
    long = [f"Question {n}: " + " ".join(["which of the statements goes to which team"] * 30)
            for n in range(1, 16)]
    corpus = Corpus(requirements=[_req(questions=long)])

    lines = known.every_open_line(corpus, "o requisito 12?")
    block = "\n".join(lines)

    assert sum(len(q) for q in long) > known.WHOLE_MAX
    assert len(block) < known.WHOLE_MAX + 1000, len(block)
    said = [n for n, q in enumerate(long, 1) if f"  {n}. {q}" in block]
    assert said == list(range(1, len(said) + 1)) and said, block[:400]
    cut = lines[-1]
    assert "cut" in cut and "requirements/0012-statement-export.md" in cut, cut
    assert f"{len(said) + 1} to {len(long)}" in cut, cut


def test_a_turn_about_a_requirement_with_nothing_open_reads_no_list():
    corpus = Corpus(requirements=[_req(questions=()), _req(5, status="accepted")])

    assert known.every_open_line(corpus, "o requisito 12 e o requisito 5?") == []


# ── 4. the platform's own sentence ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("language, first, quoted", [
    ("pt-BR", "Who receives the exported file?", False),
    ("pt-BR", "Quem recebe o arquivo exportado?", True),
    ("en", "Who receives the exported file?", True),
    ("en", "Quem recebe o arquivo exportado?", False),
    # its words do not say: NOT quoted — "cannot tell" quoted an English question in a Portuguese
    # conversation (`test_a_refusal_and_a_question_are_said_in_the_persons_language.py`)
    ("pt-BR", "Do the archived rows go in it?", False)],
    ids=["pt-with-en", "pt-with-pt", "en-with-en", "en-with-pt", "unread"])
def test_an_open_question_is_quoted_only_in_the_persons_language(language, first, quoted):
    said = voice.agreement_waits(number=12, count=4, first=first, language=language)
    written = voice.written_up(title="Statement export", url="u", number=12, language=language,
                               questions=[first, *QUESTIONS[1:]])

    assert (first in said) is quoted and (first in written) is quoted, (said, written)
    opens = "4 perguntas continuam em aberto" if language == "pt-BR" else "4 questions are"
    assert opens in said and opens in written, said
    assert not known.offers_the_agreement(said) and not known.offers_the_agreement(written)
