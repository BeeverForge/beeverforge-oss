"""A person's comment reaches the role whole while the prompt has room (BOSS-118, ADR-0056).

THE DEFECT. The prompt of a pass has one budget (160,000 bytes by default), and below it each reader
cut a comment at a ceiling of its own: 3,000 characters for the builder, 1,500 for the Tech Lead,
400 in an answer, 3,000 on the product page. A comment of 6,000 characters reached none of them
whole, with the prompt nowhere near its budget.

WHAT IS HELD HERE, with the real brief rendering and a fake tracker and model:
- a comment of 6,000 characters reaches the builder (and a remote box's builder, through the
  variable it travels in), the Tech Lead's reply and its answer, and the product role whole, the
  prompt within its budget;
- with the prompt at its budget each reader cuts it with the mark it had;
- a read of the budget that fails hands the comment under the ceiling of before, logs why, and the
  next try reads the budget again;
- a workflow begun before the change replays on the new code.
"""
from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest

from beeverforge.adapters.agent import base
from beeverforge.adapters.agent.base import AgentContext, CardComment
from beeverforge.contracts import Ticket
from beeverforge.contracts.ticket import REQUESTER
from beeverforge.orchestrator import context as orchestrator_context
from beeverforge.product import page
from beeverforge.runtime import boxed_job, card_state
from beeverforge.runtime.temporal import activities, card_comments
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

    brief = base.ticket_brief(context)

    assert BODY in brief and "[… cut:" not in brief
    assert _within(brief, context)


def test_a_comment_of_6000_characters_reaches_a_remote_boxs_builder_whole():
    """Through the variable a remote box is handed, and read back the way the box reads it."""
    env = activities._the_said_env([{"author": "ana", "created_at": "2027-01-01T10:00",
                                     "body": BODY, "standing": REQUESTER}])
    cfg = boxed_job.config_from_env({"BEEVERFORGE_PROJECT": "p", "BEEVERFORGE_ISSUE": "7",
                                     "BEEVERFORGE_REPO": "o/r", **env})
    context = _context(body="").model_copy(
        update={"said_since": [CardComment.of(c) for c in cfg.said_since]})

    brief = base.ticket_brief(context)

    assert BODY in brief and "[… cut:" not in brief
    assert _within(brief, context)


def test_a_comment_too_long_for_a_variable_is_cut_on_its_way_with_the_words_of_the_brief():
    env = activities._the_said_env([{"author": "ana", "body": "y" * 40_000, "standing": REQUESTER}])

    [handed] = __import__("json").loads(env["BEEVERFORGE_SAID_SINCE"])

    assert handed["body"].endswith(" [… cut: kept 16,000 of 40,000 characters]")


def test_with_the_prompt_at_its_budget_the_builders_comment_is_cut_with_its_mark():
    fixed = base._fixed_bytes(_context(), failures="", this_pass="repair",
                              nonce=base._brief_nonce(_context(), ""))
    context = _context(budget=fixed + base._SAID_MARKS + 2_500)

    brief = base.ticket_brief(context)

    assert "[… cut: kept 2" in brief and f"of {len(BODY):,} characters]" in brief
    assert "END-OF-THE-COMMENT" not in brief
    assert "[1 comment(s) cut at" in brief
    assert _within(brief, context)


def test_with_no_budget_the_builders_comment_keeps_the_ceiling_of_before():
    brief = base.ticket_brief(_context(budget=None))

    assert f"[… cut: kept {base.SAID_ONE_MAX_CHARS:,} of {len(BODY):,} characters]" in brief


def test_a_budget_that_cannot_be_measured_hands_the_comment_under_its_old_ceiling_and_says_why(
        monkeypatch, caplog):
    def broken(*a, **kw):
        raise OSError("the brief could not be rendered to measure it")

    context = _context()
    with monkeypatch.context() as m, caplog.at_level(logging.WARNING):
        m.setattr(base, "_fixed_bytes", broken)
        brief = base.ticket_brief(context)

    assert f"[… cut: kept {base.SAID_ONE_MAX_CHARS:,} of {len(BODY):,} characters]" in brief
    assert room.UNREAD in caplog.text and "could not be rendered to measure it" in caplog.text
    # the next try reads it again, and the comment is whole
    assert BODY in base.ticket_brief(context)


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


def test_with_the_prompt_at_its_budget_the_product_role_cuts_the_comment_with_its_mark(
        board, monkeypatch):
    board(BODY)
    monkeypatch.setenv(orchestrator_context.ENV_VAR_PROMPT_BUDGET, str(page._PROMPT_AROUND + 2_000))

    text = page._the_card(SimpleNamespace(name="acme"), "7")

    assert "more characters left out — read the whole comment on card #7 on the board]" in text
    assert "END-OF-THE-COMMENT" not in text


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
