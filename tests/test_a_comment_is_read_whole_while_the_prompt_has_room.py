"""A person's comment reaches the role whole while the prompt has room (ADR-0056).

THE DEFECT. The prompt of a pass has one budget (160,000 bytes by default), and below it each reader
cut a comment at a ceiling of its own: 3,000 characters for the builder, 1,500 for the Tech Lead,
400 in an answer, 3,000 on the product page. A comment of 6,000 characters reached none of them
whole, with the prompt nowhere near its budget.

WHAT IS HELD HERE, with the real brief rendering and a fake tracker and model:
- a comment of 6,000 characters reaches the builder (and a remote box's builder, through the
  variable it travels in), the Tech Lead's reply and its answer, and the product role whole, the
  prompt within its budget;
- with the prompt at its budget each reader cuts it with the mark it had, at the length it is
  really cut at, and never shorter than before the rule;
- a comment handed at length costs nobody what they were handed before: not another comment on its
  way to a remote box, nor, for a remark that instructs nobody, a document of the project's;
- the sizer's rehearsal reads the comments as the builder will;
- a read of the budget that fails hands the comment under the ceiling of before, logs why, and the
  next try reads the budget again;
- a job row whose comments are no list costs that thread, never the answer;
- a workflow begun before the change replays on the new code.
"""
from __future__ import annotations

import logging
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from temporalio.testing import ActivityEnvironment

from beeverforge.adapters.agent import base, techlead
from beeverforge.adapters.agent.base import AgentContext, CardComment
from beeverforge.contracts import Ticket
from beeverforge.contracts.ticket import REQUESTER
from beeverforge.orchestrator import context as orchestrator_context
from beeverforge.product import page
from beeverforge.runtime import boxed_job, card_state
from beeverforge.runtime.temporal import activities, card_comments
from beeverforge.runtime.temporal.io import AskInput
from beeverforge.runtime.temporal.io import CardComment as CardCommentInput
from beeverforge.techlead import comments, conversation
from beeverforge.util import room
from tests import test_waiting_comments_get_the_room_in_turn as _the_engine_owner
from tests.test_a_persons_comment_on_a_card_is_answered_on_the_card import SINCE, said
from tests.test_a_question_on_a_card_is_answered_never_carried_out import _Recorded

engine = _the_engine_owner.engine  # the fixture, shared by name

BODY = "Please keep the export a CSV. " + "x" * 5_951 + " END-OF-THE-COMMENT"
assert len(BODY) == 6_000


def _context(budget: int | None = 160_000, body: str = BODY) -> AgentContext:
    return AgentContext(
        ticket=Ticket(id="#7", title="add health check", objective="expose /health", repo="o/r"),
        said_since=[CardComment(author="ana", at="2027-01-01T10:00", text=body,
                                standing=REQUESTER)],
        prompt_budget=budget)


def _within(brief: str, context: AgentContext) -> bool:
    return base._size(brief) + base._size(context.plan) <= context.prompt_budget


# ── the builder ─────────────────────────────────────────────────────────────────────────────────

def test_a_comment_of_6000_characters_reaches_the_builder_whole_within_the_budget():
    context = _context()

    brief = base.ticket_brief(context, most=None)

    assert BODY in brief and "[… cut:" not in brief
    assert _within(brief, context)


def test_a_comment_of_6000_characters_reaches_a_remote_boxs_builder_whole():
    """Through the variable a remote box is handed, and read back the way the box reads it."""
    context = _context(body="").model_copy(
        update={"said_since": [CardComment.of(c) for c in _travels((BODY, REQUESTER))]})

    brief = base.ticket_brief(context, most=None)

    assert BODY in brief and "[… cut:" not in brief
    assert _within(brief, context)


def _travels(*said: tuple[str, str]) -> list[dict]:
    """The comments `(body, standing)` as a remote box reads them, by the box's own reader, inside
    the variable's bound."""
    env = activities._the_said_env([{"author": "ana", "created_at": "2027-01-01T10:00",
                                     "body": body, "standing": standing}
                                    for body, standing in said])
    assert len(env["BEEVERFORGE_SAID_SINCE"]) <= activities.SAID_ENV_MAX_CHARS
    return boxed_job.config_from_env({"BEEVERFORGE_PROJECT": "p", "BEEVERFORGE_ISSUE": "7",
                                      "BEEVERFORGE_REPO": "o/r", **env}).said_since


def test_a_comment_too_long_for_a_variable_is_cut_on_its_way_with_the_words_of_the_brief():
    [handed] = _travels(("y" * 40_000, REQUESTER))

    kept = handed["body"].count("y")
    assert handed["body"] == "y" * kept + f" [… cut: kept {kept:,} of 40,000 characters]"
    assert kept > 31_000, "alone, it has the variable to itself"


@pytest.mark.parametrize("standing", [REQUESTER, ""])
def test_a_comment_cut_again_by_the_brief_still_says_how_long_it_was_written(standing):
    """Cut on its way to a remote box, and again by a brief with little room: the mark counts what
    the person wrote, never what was left of it after the first cut."""
    [handed] = _travels(("y" * 60_000, standing))
    context = _context().model_copy(
        update={"said_since": [CardComment.of(handed)], "prompt_budget": 1})

    brief = base.ticket_brief(context, most=None)

    assert "y" * 3_000 + " [… cut: kept 3,000 of 60,000 characters]" in brief
    assert brief.count("[… cut:") == 1


def test_a_mark_a_person_wrote_is_their_words_and_one_handed_whole_says_no_length():
    theirs = "see this [… cut: kept 9 of 99 characters]"
    [handed] = _travels((theirs, REQUESTER))

    assert "whole" not in handed and CardComment.of(handed).text == theirs
    assert CardComment.of({**handed, "whole": "many"}).length == len(theirs)


@pytest.mark.parametrize("text", ["y" * 20_000, 'a "quote"\n' * 2_000],
                         ids=["plain", "taking more room as JSON"])
def test_two_very_long_instructions_both_reach_a_remote_boxs_builder(text):
    """Each was cut at 8,000 on its way, so both arrived: one handed at more must not cost the
    other, and what the two leave goes to the newest."""
    older, newer = _travels(("OLDER " + text, REQUESTER), ("NEWER " + text, REQUESTER))

    assert older["body"].startswith("OLDER") and newer["body"].startswith("NEWER")
    assert len(newer["body"]) > len(older["body"]) >= 8_000
    context = _context().model_copy(update={
        "said_since": [CardComment.of(c) for c in (older, newer)]})
    brief = base.ticket_brief(context, most=None)
    assert older["body"] in brief and newer["body"] in brief and "left out" not in brief


def test_as_many_long_comments_reach_a_remote_box_as_before():
    """Three of 8,000 characters fitted with room over, and the oldest of four was left out."""
    *kept, note = _travels(*((f"{n} " + "y" * 30_000, REQUESTER) for n in range(4)))

    assert [c["body"][0] for c in kept] == ["1", "2", "3"] and "1 comment(s)" in note["body"]
    assert all(len(c["body"]) >= 7_990 for c in kept)


def test_what_is_left_of_the_variable_goes_to_the_instruction_before_the_remark():
    asked, remark = _travels(("a" * 20_000, REQUESTER), ("b" * 20_000, ""))

    assert asked["body"] == "a" * 20_000 and len(remark["body"]) >= 7_990


def test_with_the_prompt_at_its_budget_the_builders_comment_is_cut_with_its_mark():
    fixed = base.budgeted_bytes(_context(body=""))
    context = _context(budget=fixed + base._SAID_MARKS + 4_500)

    brief = base.ticket_brief(context, most=None)

    assert "[… cut: kept 4," in brief and f"of {len(BODY):,} characters]" in brief
    assert "END-OF-THE-COMMENT" not in brief
    assert "[1 comment(s) cut at" in brief
    assert _within(brief, context)


def _as_before(text: str) -> str:
    """The words a comment was handed as before the rule: 3,000 characters, and the mark."""
    return text if len(text) <= 3_000 else (
        text[:3_000] + f" [… cut: kept 3,000 of {len(text):,} characters]")


def _at_budget(said: list[CardComment], beyond: int) -> str:
    """The section of `said` with `beyond` bytes of room past what it was handed before."""
    before = sum(base._size(_as_before(c.text)) for c in said)
    return "\n".join(base.said_since_section(said, "n", room=before + beyond))


def test_an_instruction_is_never_cut_below_what_it_was_handed_before_when_documents_fill_the_prompt():
    context = _context(budget=1_000)
    context = context.model_copy(update={"documents": [base.InlinedDocument(
        source="baseline", path="rules.md", text="r" * 4_000, chars_on_disk=4_000)]})
    assert base.fit_documents(context).room == 0

    brief = base.ticket_brief(context, most=None)

    assert f"[… cut: kept {base.SAID_ONE_MAX_CHARS:,} of {len(BODY):,} characters]" in brief
    assert BODY[:base.SAID_ONE_MAX_CHARS] in brief


def test_two_long_instructions_are_both_handed_whole_where_there_is_room():
    """Before the rule both were handed, 3,000 characters each: handing the newest whole must not
    push the older one out."""
    older = CardComment(author="ana", text=BODY.replace("CSV", "PDF"), standing=REQUESTER)
    newer = CardComment(author="ana", text=BODY, standing=REQUESTER)
    context = _context().model_copy(update={"said_since": [older, newer]})

    brief = base.ticket_brief(context, most=None)

    assert older.text in brief and newer.text in brief
    assert "left out" not in brief and _within(brief, context)


def test_the_line_under_the_comments_gives_the_length_each_was_really_cut_at():
    """The newest is served first, so two comments are cut at two lengths: both are said, and the
    figure of one that was handed whole is not."""
    text = "z" * 9_000
    said = [CardComment(author="ana", text=text, standing=REQUESTER) for _ in range(2)]

    both = _at_budget(said, 1_000)

    assert "[… cut: kept 3,000 of" in both and "[… cut: kept 4,000 of" in both
    assert "[2 comment(s) cut at 3,000 and 4,000 characters]" in both

    short = CardComment(author="ana", text="Keep it short.", standing=REQUESTER)
    assert "[1 comment(s) cut at 4,000 characters]" in _at_budget([short, said[0]], 1_000)


def test_a_long_instruction_leaves_the_remarks_what_they_were_handed_before():
    asked = CardComment(author="ana", text="a" * 50_000, standing=REQUESTER)
    remark = CardComment(author="bob", text="b" * 2_900)

    section = _at_budget([remark, asked], 10_000)

    assert remark.text in section and "[… cut: kept 13,000 of 50,000 characters]" in section


def test_with_no_budget_the_builders_comment_keeps_the_ceiling_of_before():
    brief = base.ticket_brief(_context(budget=None), most=None)

    assert f"[… cut: kept {base.SAID_ONE_MAX_CHARS:,} of {len(BODY):,} characters]" in brief


def test_a_budget_that_cannot_be_measured_hands_the_comment_under_its_old_ceiling_and_says_why(
        monkeypatch, caplog):
    def broken(*a, **kw):
        raise OSError("the brief could not be rendered to measure it")

    context = _context()
    with monkeypatch.context() as m, caplog.at_level(logging.WARNING):
        m.setattr(base, "_fixed_bytes", broken)
        brief = base.ticket_brief(context, most=None)

    assert f"[… cut: kept {base.SAID_ONE_MAX_CHARS:,} of {len(BODY):,} characters]" in brief
    assert room.UNREAD in caplog.text and "could not be rendered to measure it" in caplog.text
    # the next try reads it again, and the comment is whole
    assert BODY in base.ticket_brief(context, most=None)


def _guideline(chars: int) -> base.InlinedDocument:
    return base.InlinedDocument(source="docs.guidelines", path="stories.md", open_at="stories.md",
                                text="g" * chars, chars_on_disk=chars)


@pytest.mark.parametrize("words", [60_000, 6_000])
def test_a_remark_displaces_no_document_and_an_instruction_does(words):
    """Somebody who may not instruct the card writes at length: before, that took 3,000 characters
    and the documents the rest. What a person asks comes before a document; a remark after it."""
    guideline = _guideline(20_000)
    empty = base.budgeted_bytes(_context(body=""))
    context = _context(budget=empty + 30_000, body="w" * words)
    context = context.model_copy(update={"documents": [guideline]})
    remark = context.model_copy(update={"said_since": [CardComment(author="bob", text="w" * words)]})

    beside = base.ticket_brief(remark, most=None)

    assert guideline.text in beside and _within(beside, remark)
    assert ("w" * words in beside) is (words == 6_000), "what the documents leave is the remark's"
    assert "w" * 6_000 in beside
    assert (guideline.text in base.ticket_brief(context, most=None)) is (words == 6_000)
    assert base.fit_documents(remark).used == base.budgeted_bytes(remark)


# ── the sizer's rehearsal, which reads what the builder will ────────────────────────────────────

def test_the_sizer_reads_a_comment_of_6000_characters_whole_as_the_builder_will():
    text = techlead._ticket_text(_context())

    assert BODY in text and "[… cut:" not in text


def test_with_its_text_at_the_budget_the_sizer_reads_the_comment_cut_with_its_mark():
    context = _context(budget=base._size(techlead._ticket_text(_context(body="")))
                       + base._SAID_MARKS + 4_500)

    text = techlead._ticket_text(context)

    assert "[… cut: kept 4," in text and "END-OF-THE-COMMENT" not in text
    assert base._size(text) <= context.prompt_budget


# ── the Tech Lead's reply to a comment ──────────────────────────────────────────────────────────

def _reply(body: str, *, whole: bool = True) -> str:
    recorded = _Recorded(card_state.NOT_STARTED, held=False)
    [one] = comments.people_said("12", [said("po-admin-12", body)], answered=set(), since=SINCE)
    comments.reply_to(SimpleNamespace(name="acme", language="en"), recorded.world(), one,
                      whole=whole)
    [prompt] = recorded.prompts
    return prompt


def test_a_comment_of_6000_characters_reaches_the_tech_lead_whole_within_the_budget():
    prompt = _reply(BODY)

    assert BODY in prompt and "only the beginning of the comment" not in prompt
    assert room.size(prompt) <= orchestrator_context.DEFAULT_PROMPT_BUDGET


def test_a_comment_begun_before_the_change_is_quoted_to_the_tech_lead_as_it_was():
    prompt = _reply(BODY, whole=False)

    assert f"the first {comments.QUOTED:,} shown" in prompt and "END-OF-THE-COMMENT" not in prompt


def test_with_the_prompt_at_its_budget_the_tech_leads_comment_is_cut_with_its_mark(monkeypatch):
    around = room.size(_reply("?"))
    monkeypatch.setenv(orchestrator_context.ENV_VAR_PROMPT_BUDGET, str(around + 2_000))

    prompt = _reply(BODY)

    assert "this comment was cut here: 6,000 characters in total" in prompt
    assert "only the beginning of the comment" in prompt and "END-OF-THE-COMMENT" not in prompt
    assert room.size(prompt) <= around + 2_000 + 400    # the mark and the sentence it adds


def test_a_prompt_with_no_room_left_quotes_the_tech_lead_no_less_than_before(monkeypatch):
    monkeypatch.setenv(orchestrator_context.ENV_VAR_PROMPT_BUDGET, "1")

    assert f"the first {comments.QUOTED:,} shown" in _reply(BODY)


def test_a_budget_nobody_can_read_hands_the_tech_lead_the_old_quote_and_the_next_try_reads_it(
        monkeypatch, caplog):
    monkeypatch.setenv(orchestrator_context.ENV_VAR_PROMPT_BUDGET, "lots")
    with caplog.at_level(logging.WARNING):
        prompt = _reply(BODY)

    assert f"the first {comments.QUOTED:,} shown" in prompt
    assert room.UNREAD in caplog.text and "lots" in caplog.text
    monkeypatch.delenv(orchestrator_context.ENV_VAR_PROMPT_BUDGET)
    assert BODY in _reply(BODY)


# ── the Tech Lead's answer: the comments of a card ──────────────────────────────────────────────

def _jobs(body: str) -> list[dict]:
    from beeverforge.adapters.tracker.base import TicketComment

    return [{"issue": "7", "state": "failed", "title": "t",
             "comments": [TicketComment(author="ana", body=body, created_at="2027-01-01T10:00")]}]


def test_a_comment_of_6000_characters_reaches_the_tech_leads_answer_whole_within_the_budget():
    jobs = _jobs(BODY)
    shared = conversation._comment_room(jobs, "why?", "snapshot", "", ())

    digest = conversation.comment_digest(jobs, room=shared)

    assert "END-OF-THE-COMMENT" in digest and "comment truncated" not in digest
    assert room.size(digest) < orchestrator_context.DEFAULT_PROMPT_BUDGET


def test_with_the_prompt_at_its_budget_the_tech_leads_answer_cuts_the_comment_with_its_mark(
        monkeypatch):
    monkeypatch.setenv(orchestrator_context.ENV_VAR_PROMPT_BUDGET, "9000")
    jobs = _jobs(BODY)

    digest = conversation.comment_digest(
        jobs, room=conversation._comment_room(jobs, "why?", "snapshot", "", ()))

    assert "…(comment truncated)" in digest and "END-OF-THE-COMMENT" not in digest


def test_a_prompt_with_no_room_left_shows_the_answers_comment_no_less_than_before(monkeypatch):
    monkeypatch.setenv(orchestrator_context.ENV_VAR_PROMPT_BUDGET, "1")
    jobs = _jobs(BODY)
    shared = conversation._comment_room(jobs, "why?", "snapshot", "", ())

    assert shared == 0
    assert conversation.comment_digest(jobs, room=shared) == conversation.comment_digest(jobs)


@pytest.mark.parametrize("lines", [1, 200])
def test_what_short_comments_do_not_use_goes_to_the_long_one(monkeypatch, lines):
    """24 comments, 23 of one line: the long one is whole while the prompt is within its budget,
    and past it is cut where the budget ends, not at a 24th of it."""
    from beeverforge.adapters.tracker.base import TicketComment

    long = "\n".join("y" * (60_000 // lines) for _ in range(lines)) + " END-OF-THE-COMMENT"
    bodies = [long, *["Yes."] * 23]
    jobs = [{"issue": str(n), "state": "failed", "title": "t", "comments": [
        TicketComment(author="ana", body=b, created_at="2027-01-01T10:00")
        for b in bodies[3 * n:3 * n + 3]]} for n in range(8)]

    def digest() -> str:
        return conversation.comment_digest(
            jobs, room=conversation._comment_room(jobs, "why?", "snapshot", "", ()))

    assert "END-OF-THE-COMMENT" in digest() and "comment truncated" not in digest()

    around = conversation.bytes_around(conversation.Factory(None, jobs, "snapshot"))
    monkeypatch.setenv(orchestrator_context.ENV_VAR_PROMPT_BUDGET, str(around + 30_000))
    cut = digest()
    assert cut.count("comment truncated") == 1 and 29_000 < cut.count("y") < 31_000


def test_a_log_of_many_lines_is_cut_where_its_room_ends():
    """The lines that are not shown take no room: 3,000 of them in 6,000 bytes show about 5,500."""
    log = "\n".join("z" * 18 for _ in range(3_000))

    text = conversation.render_comments(_jobs(log)[0]["comments"], room=6_000)

    before = conversation.render_comments(_jobs(log)[0]["comments"])
    assert "comment truncated" in text and 5_000 < text.count("z") < 6_000
    assert room.size(text) <= room.size(before) + 6_000


@pytest.mark.parametrize(("room_", "asked", "each"), [
    (100, [], 0), (100, [10, 20], 20), (100, [10, 90], 90), (100, [10, 91], 90),
    (100, [0, 80, 70], 50), (0, [5, 5], 0)])
def test_the_room_is_shared_by_what_each_asks(room_, asked, each):
    assert room.each_of(room_, asked) == each
    assert sum(min(one, each) for one in asked) <= room_


@pytest.fixture
def handed(monkeypatch, tmp_path):
    """Runs the real `conversation.answer` over the job rows given, with a fake model: what the
    model was handed is kept."""
    seen: dict = {}

    class _Model:
        hands_over = True

        def chat(self, **kw):
            seen.update(kw)
            return SimpleNamespace(summary="It waits for you.", raw_output="")

    monkeypatch.setattr("beeverforge.adapters.agent.build_techlead", lambda project: _Model())
    monkeypatch.setattr("beeverforge.adapters.sandbox.registry.judging_worktree",
                        lambda project, root: None)

    def over(jobs, *, cloned: bool = False) -> dict:
        checkout = tmp_path / "checkout"
        checkout.mkdir(exist_ok=True)
        monkeypatch.setattr(conversation, "jobs_read", lambda project: jobs)
        monkeypatch.setattr(conversation, "clone_repo", lambda project: (checkout, cloned))
        monkeypatch.setattr(conversation.scratch, "discard", lambda path: None)
        return seen
    return over


_PROJECT = SimpleNamespace(name="acme", language="en")


@pytest.mark.parametrize("odd", [7, True, "unreadable", {"error": "timeout"}, object()])
def test_a_job_row_whose_comments_are_no_list_costs_that_thread_and_not_the_answer(handed, odd):
    rows = [*_jobs(BODY), {"issue": "8", "state": "failed", "title": "u", "comments": odd}]
    seen = handed(rows)

    answer = conversation.answer(_PROJECT, "why?", whole=True)

    assert answer.text == "It waits for you." and not answer.failed
    assert "END-OF-THE-COMMENT" in seen["context"]
    assert "UNREADABLE" in seen["context"].split("--- #8")[1]
    # and as files: no file for it, and the gap said
    assert set(conversation._comment_files(rows, room=9_000)) == {"7"}
    assert "the ticket thread for 8 could not be read" in conversation._gaps(rows)


@pytest.mark.parametrize("whole", [True, False])
def test_the_live_reply_carries_the_rule_to_the_real_answer(handed, whole):
    """`live_world` → `conversation.answer`, no step of it faked but the model: the comments of the
    card reach it whole under the rule, and at 400 characters for a comment begun before it."""
    seen = handed(_jobs(BODY))

    text, _ = comments.live_world(_PROJECT, None, whole=whole).reply("why did it stop?", ())

    assert text == "It waits for you." and seen["question"] == "why did it stop?"
    assert ("END-OF-THE-COMMENT" in seen["context"]) is whole
    assert ("comment truncated" in seen["context"]) is not whole


@pytest.mark.parametrize("cloned", [True, False])
@pytest.mark.parametrize("length", [200_000, 3_000])
def test_the_reply_and_all_the_answer_puts_beside_it_stay_in_one_budget(
        handed, monkeypatch, cloned, length):
    """The comment is sized before `conversation.answer` adds the factory to the same prompt: a
    long one filled the budget by itself, and the rest went on top."""
    budget = 80_000
    monkeypatch.setenv(orchestrator_context.ENV_VAR_PROMPT_BUDGET, str(budget))
    rows = [{**_jobs(BODY)[0], "issue": "12", "title": "t" * 20_000}]
    seen = handed(rows, cloned=cloned)
    asked: list[str] = []
    monkeypatch.setattr(conversation, "jobs_read", lambda project: asked.append("") or rows)
    monkeypatch.setattr(conversation, "jobs_about", lambda project, jobs, card: jobs)
    live = comments.live_world(_PROJECT, None, whole=True)
    world = replace(_Recorded(card_state.NOT_STARTED, held=False).world(), reply=live.reply,
                    around=live.around)
    [one] = comments.people_said("12", [said("po-admin-12", "y" * length)], answered=set(),
                                 since=SINCE)

    comments.reply_to(_PROJECT, world, one, whole=True)

    prompt = room.size(seen["question"]) + room.size(seen["context"])
    assert prompt <= budget, prompt
    assert "t" * 20_000 in seen["context"] and len(asked) == 1, "the factory is read once"
    quoted = seen["question"].count("y")
    assert quoted > 15_000 if length == 200_000 else "y" * length in seen["question"]


def test_a_factory_that_cannot_be_measured_leaves_the_old_quote_and_says_why(caplog):
    def broken(card, can):
        raise OSError("the factory could not be read")

    recorded = _Recorded(card_state.NOT_STARTED, held=False)
    [one] = comments.people_said("12", [said("po-admin-12", BODY)], answered=set(), since=SINCE)
    with caplog.at_level(logging.WARNING):
        comments.reply_to(_PROJECT, replace(recorded.world(), around=broken), one, whole=True)

    assert f"the first {comments.QUOTED:,} shown" in recorded.prompts[0]
    assert room.UNREAD in caplog.text and "the factory could not be read" in caplog.text


@pytest.mark.parametrize("whole", [True, False])
async def test_the_activity_hands_the_rule_of_a_question_to_its_answer(handed, monkeypatch, whole):
    """The activity itself, over the real `conversation.answer`: with the flag dropped on its way
    the comments go back to 400 characters, and nothing else would say so."""
    monkeypatch.setattr(activities, "ProjectRegistry", lambda: {"acme": _PROJECT})
    seen = handed(_jobs(BODY))

    await activities.techlead_ask(AskInput(project="acme", question="why?", whole=whole))

    assert ("END-OF-THE-COMMENT" in seen["context"]) is whole


@pytest.mark.parametrize("whole", [True, False])
async def test_the_activity_hands_the_rule_of_a_comment_to_its_answer(monkeypatch, whole):
    """The same for the comment on a card, through the real `comments.answer`, to the two that read
    the flag: the reply that quotes the comment, and the world that asks the Tech Lead."""
    given: dict = {}
    [one] = comments.people_said("12", [said("po-admin-12", BODY)], answered=set(), since=SINCE)
    monkeypatch.setattr(card_comments, "_of", lambda inp: (_PROJECT, None))
    monkeypatch.setattr(comments, "_find", lambda tracker, card, ident: (one, []))
    monkeypatch.setattr(comments, "is_closed", lambda tracker, card: False)
    monkeypatch.setattr("beeverforge.memory.store.read", lambda name, strict=False: [])
    monkeypatch.setattr(comments, "live_world", lambda *a, whole=False, **kw: given.update(
        world=whole))
    monkeypatch.setattr(comments, "reply_to", lambda *a, whole=False: given.update(
        reply=whole) or comments.Reply("Yes.", "answered"))

    worked = await ActivityEnvironment().run(card_comments.work_out_card_comment, CardCommentInput(
        project="acme", card="12", comment=one.id, whole=whole))

    assert worked["state"] == comments.DONE and given == {"world": whole, "reply": whole}


def test_an_answer_begun_before_the_change_cuts_a_comment_at_400_as_it_did():
    digest = conversation.comment_digest(_jobs(BODY))

    assert "…(comment truncated)" in digest and digest.count("x") < 500


def test_an_unreadable_budget_leaves_the_answers_comment_at_400_and_says_why(monkeypatch, caplog):
    monkeypatch.setenv(orchestrator_context.ENV_VAR_PROMPT_BUDGET, "lots")
    jobs = _jobs(BODY)
    with caplog.at_level(logging.WARNING):
        shared = conversation._comment_room(jobs, "why?", "snapshot", "", ())

    assert shared is None and room.UNREAD in caplog.text


# ── the product role ────────────────────────────────────────────────────────────────────────────

class _Board:
    def __init__(self, body: str):
        self.body = body

    def get_ticket(self, ref):
        return SimpleNamespace(title="Export", state="open", labels=[])

    def comments(self, ref, limit=None):
        return [SimpleNamespace(author="ana", body=self.body)]


@pytest.fixture
def board(monkeypatch):
    def put(body: str):
        import beeverforge.adapters.tracker.registry as registry

        monkeypatch.setattr(registry, "build_tracker", lambda project, token=None: _Board(body))
        monkeypatch.setattr("beeverforge.credentials.tracker_token_for", lambda p: "t")
    return put


def test_a_comment_of_6000_characters_reaches_the_product_role_whole_within_the_budget(board):
    board(BODY)

    text = page._the_card(SimpleNamespace(name="acme"), "7")

    assert BODY in text and "left out" not in text
    assert room.size(text) < orchestrator_context.DEFAULT_PROMPT_BUDGET


def test_the_product_role_reads_a_long_comment_whole_beside_short_ones(board, monkeypatch):
    """60,000 characters beside three of a word, with half the budget free: nobody is cut."""
    long = "y" * 60_000 + " END-OF-THE-COMMENT"
    board("")
    monkeypatch.setattr(_Board, "comments", lambda self, ref, limit=None: [
        SimpleNamespace(author="ana", body=b) for b in ("Yes.", long, "No.", "Maybe.")])

    text = page._the_card(SimpleNamespace(name="acme"), "7", around=90_000)

    assert long in text and "left out" not in text


def test_with_the_prompt_at_its_budget_the_product_role_cuts_the_comment_with_its_mark(
        board, monkeypatch):
    board(BODY)
    monkeypatch.setenv(orchestrator_context.ENV_VAR_PROMPT_BUDGET, "52000")

    text = page._the_card(SimpleNamespace(name="acme"), "7", around=48_000)

    assert "more characters left out — read the whole comment on card #7 on the board]" in text
    assert "END-OF-THE-COMMENT" not in text


def test_a_prompt_with_no_room_left_hands_the_product_role_no_less_than_before(board, monkeypatch):
    board(BODY)
    monkeypatch.setenv(orchestrator_context.ENV_VAR_PROMPT_BUDGET, "1")

    text = page._the_card(SimpleNamespace(name="acme"), "7")

    assert f"[… {len(BODY) - page.COMMENT_CHARS} more characters left out" in text


def test_a_budget_nobody_can_read_leaves_the_product_roles_comment_at_its_old_ceiling(
        board, monkeypatch, caplog):
    board(BODY)
    monkeypatch.setenv(orchestrator_context.ENV_VAR_PROMPT_BUDGET, "lots")
    with caplog.at_level(logging.WARNING):
        text = page._the_card(SimpleNamespace(name="acme"), "7")

    assert f"[… {len(' '.join(BODY.split())) - page.COMMENT_CHARS} more characters left out" in text
    assert room.UNREAD in caplog.text


# ── a workflow begun before the change replays on the new code ──────────────────────────────────

@pytest.mark.owns_its_engine
@pytest.mark.parametrize("old", [True, False])
async def test_a_comment_begun_before_the_change_replays_and_one_begun_after_it_is_read_whole(
        engine, monkeypatch, old):
    """A history recorded without the marker (the previous release's) replays on this code, and the
    comment it carries is worked out as it was; one recorded with it is handed the room."""
    import uuid

    from temporalio import activity, workflow
    from temporalio.contrib.pydantic import pydantic_data_converter
    from temporalio.worker import Replayer, Worker

    from beeverforge.runtime.temporal import TASK_QUEUE

    real = workflow.patched
    seen: list[bool] = []

    @activity.defn(name="acknowledge_card_comment")
    async def acknowledge(inp: CardCommentInput) -> bool:
        return True

    @activity.defn(name="work_out_card_comment")
    async def work_out(inp: CardCommentInput) -> dict:
        seen.append(inp.whole)
        return {"state": "done", "text": "Yes.", "outcome": "answered", "merge_at": -1}

    @activity.defn(name="post_card_comment_reply")
    async def post(inp) -> bool:
        return True

    marker = card_comments.A_COMMENT_IS_QUOTED_WHOLE
    with monkeypatch.context() as m:
        if old:
            m.setattr(workflow, "patched", lambda name: False if name == marker else real(name))
        async with Worker(engine.client, task_queue=TASK_QUEUE,
                          workflows=[card_comments.CardCommentWorkflow],
                          activities=[acknowledge, work_out, post]):
            handle = await engine.client.start_workflow(
                card_comments.CardCommentWorkflow.run,
                CardCommentInput(project="p", card="1", comment="c" * 16),
                id=f"c-{uuid.uuid4()}", task_queue=TASK_QUEUE)
            assert await handle.result() == "answered"
    history = await handle.fetch_history()

    assert seen == [not old]
    await Replayer(workflows=[card_comments.CardCommentWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(history)


def _markers_of(history) -> str:
    """What the markers of a history say, as one text."""
    return " ".join(payload.data.decode() for event in history.events
                    for details in event.marker_recorded_event_attributes.details.values()
                    for payload in details.payloads)


@pytest.mark.owns_its_engine
@pytest.mark.parametrize("old", [True, False])
async def test_a_question_begun_before_the_change_replays_and_one_begun_after_it_is_read_whole(
        engine, monkeypatch, old):
    """The same for `AskWorkflow`, which has the marker of its own."""
    import uuid

    from temporalio import activity, workflow
    from temporalio.contrib.pydantic import pydantic_data_converter
    from temporalio.worker import Replayer, Worker

    from beeverforge.runtime.temporal import TASK_QUEUE
    from beeverforge.runtime.temporal import workflow as workflows

    real = workflow.patched
    seen: list[bool] = []

    @activity.defn(name="techlead_ask")
    async def ask(inp: AskInput) -> dict:
        seen.append(inp.whole)
        return {"text": "It waits.", "suggestion": [], "spend": {}}

    marker = workflows._A_COMMENT_IS_QUOTED_WHOLE
    with monkeypatch.context() as m:
        if old:
            m.setattr(workflow, "patched", lambda name: False if name == marker else real(name))
        async with Worker(engine.client, task_queue=TASK_QUEUE,
                          workflows=[workflows.AskWorkflow], activities=[ask]):
            handle = await engine.client.start_workflow(
                workflows.AskWorkflow.run, AskInput(project="p", question="why?"),
                id=f"q-{uuid.uuid4()}", task_queue=TASK_QUEUE)
            assert (await handle.result())["text"] == "It waits."
    history = await handle.fetch_history()

    assert seen == [not old]
    assert (marker in _markers_of(history)) is not old
    await Replayer(workflows=[workflows.AskWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(history)


#: Recorded by the code before the marker, with its activities stood in for: one question to the
#: Tech Lead and one comment on a card, each from its start to its answer.
RECORDED = Path(__file__).parent / "fixtures" / "histories_before_a_comment_was_quoted_whole"


@pytest.mark.parametrize("name", ["a_question", "a_comment"])
async def test_a_history_recorded_by_the_code_before_the_marker_replays_unchanged(name):
    """No engine is started here, so the default gate runs it too."""
    from temporalio.client import WorkflowHistory
    from temporalio.contrib.pydantic import pydantic_data_converter
    from temporalio.worker import Replayer

    from beeverforge.runtime.temporal.workflow import AskWorkflow

    recorded = WorkflowHistory.from_json(name, (RECORDED / f"{name}.json").read_text())
    assert card_comments.A_COMMENT_IS_QUOTED_WHOLE not in _markers_of(recorded)

    await Replayer(workflows=[AskWorkflow, card_comments.CardCommentWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(recorded)
