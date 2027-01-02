"""A comment handed whole never costs the pass it is handed to, nor the prompt its budget (ADR-0056).

THE DEFECT, TWICE. A prompt that travels as ONE ARGUMENT of a command line (a harness that reads no
staged prompt, a box that stages none, a staging that failed) is refused past `ARGV_PROMPT_CEILING`,
about 127,000 bytes QUOTED, under the 160,000 bytes of the prompt budget. Comments that had been cut
at 3,000 characters took it there, so a pass that ran before was refused, and a remark of somebody
who may not instruct the card was enough. And the product role's page kept back a guess of what
stands around it, in characters, where the budget counts bytes.

WHAT IS HELD HERE, through each adapter's real command and a whole turn of the role's session:
- every pass that carries comments runs, whatever is in them, and they are still handed past their
  old ceiling where the argument has room;
- a prompt nothing can deliver is refused by name as it was;
- a harness that delivers as they did before, and declares nothing, is handed what it was before;
- what the product role is told at one message stays in the budget, whatever stands around the page.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name
from __future__ import annotations

import json
import shlex
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.adapters.agent import base, techlead
from beeverforge.adapters.agent.base import AgentContext, CardComment, SessionTurn
from beeverforge.adapters.agent.claude_code import ClaudeCodeAdapter
from beeverforge.adapters.agent.codex import CodexAdapter
from beeverforge.adapters.agent.kimi import KimiAdapter
from beeverforge.adapters.agent.opencode import OpenCodeAdapter
from beeverforge.adapters.agent.techlead import HarnessTechLead
from beeverforge.adapters.sandbox.base import Workspace
from beeverforge.contracts import Ticket
from beeverforge.contracts.ticket import REQUESTER
from beeverforge.orchestrator import context as orchestrator_context
from beeverforge.product import page
from beeverforge.runtime import card_state
from beeverforge.techlead import comments, conversation
from beeverforge.util import room
from tests.a_product_session import ADMIN, git_bed, session  # noqa: F401
from tests.a_scripted_session import Scripted
from tests.test_a_conversation_is_one_session_that_goes_on import World
from tests.test_a_persons_comment_on_a_card_is_answered_on_the_card import SINCE, said
from tests.test_a_question_on_a_card_is_answered_never_carried_out import _Recorded

WORKSPACE = Workspace(path=Path("/nowhere"), branch="b", base_branch="main")


class _Box:
    """A box with no staging channel, which refuses what Linux would: one argument too long."""

    def __init__(self) -> None:
        self.commands: list[str] = []

    def harness_path(self, name: str) -> str:
        return f"/opt/{name}"

    def run(self, *, workspace, command: str, timeout: int, on_output=None) -> tuple[int, str]:
        assert len(command.encode()) < base.MAX_ARG_STRLEN, "OSError: Argument list too long"
        self.commands.append(command)
        return 0, '{"role": "assistant", "content": "It waits for you."}'


class _Staging(_Box):
    """A box that stages its input, and keeps what it was handed."""

    def __init__(self) -> None:
        super().__init__()
        self.staged: list[str] = []

    def stage_input(self, *, workspace, text: str) -> str | None:
        self.staged.append(text)
        return "/tmp/prompt.txt"


class _FullDisk(_Box):
    """A box whose staging fails, as one on a full disk."""

    def stage_input(self, *, workspace, text: str) -> str | None:
        return None


WORDS = {"plain": "w" * 400_000, "quotes": "it's 'so' " * 40_000}


def _context(text: str, *, standing: str = REQUESTER, plan: str = "p" * 20_000) -> AgentContext:
    return AgentContext(
        ticket=Ticket(id="#7", title="add health check", objective="expose /health", repo="o/r"),
        said_since=[CardComment(author="ana", at="2027-01-01T10:00", text=text,
                                standing=standing)],
        plan=plan, prompt_budget=orchestrator_context.DEFAULT_PROMPT_BUDGET)


def _its_command(box: _Box, harness: str) -> str:
    """The command that carried the prompt: the one run of the harness, and not a refusal."""
    carried = [c for c in box.commands if f"/opt/{harness}" in c]
    assert carried, "the prompt was refused"
    return carried[0]


def _past_its_old_ceiling(command: str) -> None:
    assert "[… cut: kept " in command, "a cut comment says so"
    kept = int(command.split("[… cut: kept ")[1].split(" of ")[0].replace(",", ""))
    assert kept > base.SAID_ONE_MAX_CHARS, kept
    assert len(command) > base.ARGV_PROMPT_CEILING - 5_000, "the room there is, is used"


PASSES = {
    "plan": lambda agent, **kw: agent.plan(**kw),
    "execute": lambda agent, **kw: agent.execute(**kw),
    "repair": lambda agent, **kw: agent.repair(failure_log="E   assert 1 == 2\n" * 400, **kw),
}


@pytest.mark.parametrize("words", sorted(WORDS))
@pytest.mark.parametrize("standing", [REQUESTER, ""], ids=["instruction", "remark"])
@pytest.mark.parametrize("name", sorted(PASSES))
def test_a_pass_on_the_command_line_runs_whatever_is_said_on_the_card(name, standing, words):
    box = _Staging()      # the box stages; this harness cannot read what is staged
    context = _context(WORDS[words], standing=standing)

    PASSES[name](KimiAdapter(), sandbox=box, workspace=WORKSPACE, context=context)

    _past_its_old_ceiling(_its_command(box, "kimi"))


@pytest.mark.parametrize("box", [_Box, _FullDisk], ids=["no channel", "a staging that failed"])
@pytest.mark.parametrize("adapter, harness", [
    (ClaudeCodeAdapter, "claude"), (CodexAdapter, "codex"), (OpenCodeAdapter, "opencode")])
@pytest.mark.parametrize("name", sorted(PASSES))
def test_a_box_that_stages_nothing_runs_it_on_every_harness(name, adapter, harness, box):
    box = box()

    PASSES[name](adapter(), sandbox=box, workspace=WORKSPACE, context=_context(WORDS["plain"]))

    _past_its_old_ceiling(_its_command(box, harness))
    # and only there: a box that stages is handed all the budget has room for, once
    staging = _Staging()
    PASSES[name](adapter(), sandbox=staging, workspace=WORKSPACE, context=_context(WORDS["plain"]))
    assert len(staging.staged) == 1 and room.size(staging.staged[0]) > 140_000


@pytest.mark.parametrize("words", sorted(WORDS))
@pytest.mark.parametrize("documents", [1, 3, 30])
def test_an_instruction_that_left_documents_out_is_cut_only_as_far_as_the_argument_needs(
        documents, words):
    """90,000 bytes of documents fit once the comment is at its old ceiling, and took its room:
    the comment comes before them (ADR-0056), on the command line too."""
    box = _Box()
    context = _context(WORDS[words]).model_copy(update={"documents": [
        base.InlinedDocument(source="docs.guidelines", path=f"{n}.md", open_at=f"{n}.md",
                             text="d" * (90_000 // documents), chars_on_disk=90_000 // documents)
        for n in range(documents)]})

    KimiAdapter().execute(sandbox=box, workspace=WORKSPACE, context=context)

    command = _its_command(box, "kimi")
    _past_its_old_ceiling(command)
    assert "d" * 1_000 not in command


@pytest.mark.parametrize("brief", [
    base.ticket_brief, lambda c: base.ticket_brief(c, most=0),
    lambda c: techlead._ticket_text(c, most=0)], ids=["says nothing", "at 0", "the sizer's"])
def test_the_text_of_before_has_the_documents_a_long_instruction_leaves_out(brief):
    context = _context(WORDS["plain"]).model_copy(update={"documents": [
        base.InlinedDocument(source="docs.guidelines", path="0.md", open_at="0.md",
                             text="d" * 90_000, chars_on_disk=90_000)]})

    assert "d" * 1_000 not in base.ticket_brief(context, most=None)
    assert "d" * 1_000 in brief(context)


def test_what_an_elastic_text_holds_past_its_ceiling_is_the_comments_not_the_length():
    """A comment of 90,000 bytes that left out a document of 89,000, which is back at 0."""
    def said(most: int | None) -> str:
        return "w" * min(90_000, 90_000 if most is None else 10 + most) + (
            "d" * 89_000 if most == 0 else "")
    prompt = room.elastic(said)
    other = room.elastic(lambda most: "q" * (10 if most is None else min(most, 10)))

    assert prompt.past() == 89_990
    both = room.joined("{}\n{}".format, prompt, other)
    assert both.at(89_990) == prompt + "\n" and both.at(89_995) == prompt + "\nqqqqq"
    assert 50_000 - room._NEAR <= len(both.within(50_000, room.size)) <= 50_000


def test_a_prompt_said_again_shorter_reports_the_documents_left_out_once(caplog):
    context = _context(WORDS["plain"]).model_copy(update={"documents": [
        base.InlinedDocument(source="docs.guidelines", path=f"{n}.md", open_at=f"{n}.md",
                             text="d" * 50_000, chars_on_disk=50_000) for n in range(6)]})

    with caplog.at_level("WARNING"):
        KimiAdapter().execute(sandbox=_Box(), workspace=WORKSPACE, context=context)

    assert caplog.text.count("declared documents out of this pass") == 1


def test_the_recovery_pass_runs_too():
    box = _Box()

    ClaudeCodeAdapter().recover(sandbox=box, workspace=WORKSPACE, brief="it stopped",
                                context=_context(WORDS["plain"]))

    _past_its_old_ceiling(_its_command(box, "claude"))


#: every harness, on a box it can hand a prompt to only as an argument
ON_THE_COMMAND_LINE = [
    (HarnessTechLead(KimiAdapter()), "kimi", _Staging),
    (HarnessTechLead(CodexAdapter()), "codex", _Box),
    (HarnessTechLead(OpenCodeAdapter()), "opencode", _Box), (ClaudeCodeAdapter(), "claude", _Box)]


@pytest.mark.parametrize("lead, harness, box", ON_THE_COMMAND_LINE)
def test_the_sizer_runs_whatever_is_said_on_the_card(lead, harness, box):
    box = box()

    lead.size(sandbox=box, workspace=WORKSPACE, context=_context(WORDS["plain"]))

    _past_its_old_ceiling(_its_command(box, harness))


def test_a_prompt_too_large_without_its_comments_is_refused_by_name_and_not_for_the_comment():
    """The size it names is the prompt's with the comment at its old ceiling: what is left to
    shrink is the plan, not what somebody said."""
    box = _Box()

    res = CodexAdapter().execute(sandbox=box, workspace=WORKSPACE,
                                 context=_context(WORDS["plain"], plan="p" * 130_000))

    assert not res.ok and not box.commands
    assert "cannot be handed over off the command line" in res.summary
    size = int(res.summary.split(" is ")[1].split(" bytes")[0].replace(",", ""))
    assert 130_000 < size < 155_000, size


# ── a harness written before the declaration ────────────────────────────────────────────────────

class _AnAddOn:
    """A third party's harness as the built-in ones were: it delivers with `stage_prompt`, which
    refuses what one argument cannot carry, and declares nothing."""

    name = "theirs"

    def execute(self, *, sandbox, workspace, context):
        return self.ask(sandbox=sandbox, workspace=workspace, phase="execute",
                        prompt=f"You build.\n\n{base.ticket_brief(context)}{context.plan}")

    def ask(self, *, sandbox, workspace, prompt, phase="ask"):
        path = base.stage_prompt(sandbox, workspace, prompt, phase=phase, project="acme")
        sandbox.run(workspace=workspace, timeout=1,
                    command=f"/opt/theirs {path or shlex.quote(prompt)}")
        return base.AgentRunResult(ok=True, summary="It waits for you.")


@pytest.mark.parametrize("box", [_Box, _FullDisk, _Staging])
@pytest.mark.parametrize("agent, call", [
    (_AnAddOn(), "execute"), (HarnessTechLead(_AnAddOn()), "size")])
def test_a_harness_that_declares_nothing_is_handed_the_comment_it_always_was(agent, call, box):
    box = box()

    assert getattr(agent, call)(sandbox=box, workspace=WORKSPACE,
                                context=_context(WORDS["plain"])).ok

    handed = (getattr(box, "staged", None) or box.commands)[0]
    assert "w" * 3_000 + " [… cut: kept 3,000 of 400,000 characters]" in handed


@pytest.mark.parametrize("declares", ["yes", 1, None, False])
def test_only_a_literal_true_declares(declares):
    prompt = room.elastic(lambda most: "whole" if most is None else f"cut at {most}")
    agent = SimpleNamespace(hands_over=declares)

    assert base.as_it_can_deliver(agent, prompt) == "cut at 0"
    agent.hands_over = True
    assert base.as_it_can_deliver(agent, prompt) is prompt


def test_the_documents_left_out_are_still_reported_for_a_harness_that_declares_nothing(caplog):
    context = _context("short").model_copy(update={"documents": [
        base.InlinedDocument(source="docs.guidelines", path=f"{n}.md", open_at=f"{n}.md",
                             text="d" * 50_000, chars_on_disk=50_000) for n in range(6)]})

    with caplog.at_level("WARNING"):
        base.ticket_brief(context)

    assert caplog.text.count("declared documents out of this pass") == 1


# ── the Tech Lead ───────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def lead(monkeypatch, tmp_path):
    """The real `conversation.answer` on a harness that reads no staged prompt: the box it ran in,
    over the job rows given. The repository could not be cloned, so the comments of the parked
    cards are in the prompt and not in files beside it."""
    def over(rows: list[dict]) -> _Box:
        box = _Staging()
        monkeypatch.setattr("beeverforge.adapters.agent.build_techlead",
                            lambda project: HarnessTechLead(KimiAdapter()))
        monkeypatch.setattr("beeverforge.adapters.sandbox.registry.judging_worktree",
                            lambda project, root: box)
        monkeypatch.setattr(conversation, "jobs_read", lambda project: rows)
        monkeypatch.setattr(conversation, "jobs_about", lambda project, jobs, card: jobs)
        monkeypatch.setattr(conversation, "clone_repo", lambda project: (tmp_path, False))
        monkeypatch.setattr(conversation.scratch, "discard", lambda path: None)
        return box
    return over


_PROJECT = SimpleNamespace(name="acme", language="en")


@pytest.mark.parametrize("words", sorted(WORDS))
@pytest.mark.parametrize("techlead, harness, channel", ON_THE_COMMAND_LINE)
def test_the_tech_lead_answers_about_a_card_with_a_very_long_comment(
        lead, monkeypatch, techlead, harness, channel, words):
    from beeverforge.adapters.tracker.base import TicketComment

    box = lead([{"issue": "7", "state": "failed", "title": "t", "comments": [
        TicketComment(author="ana", body=WORDS[words], created_at="2027-01-01T10:00")]}])

    if channel is _Box:
        monkeypatch.setattr(box, "stage_input", lambda *, workspace, text: None)
    monkeypatch.setattr("beeverforge.adapters.agent.build_techlead", lambda project: techlead)

    conversation.answer(_PROJECT, "why?", whole=True)

    command = _its_command(box, harness)
    assert "comment truncated" in command and len(command) > 30_000


def test_the_tech_lead_answers_through_a_harness_that_declares_nothing(lead, monkeypatch):
    from beeverforge.adapters.tracker.base import TicketComment

    box = lead([{"issue": "7", "state": "failed", "title": "t", "comments": [
        TicketComment(author="ana", body=WORDS["plain"], created_at="2027-01-01T10:00")]}])
    monkeypatch.setattr(box, "stage_input", lambda *, workspace, text: None)
    monkeypatch.setattr("beeverforge.adapters.agent.build_techlead",
                        lambda project: HarnessTechLead(_AnAddOn()))

    answer = conversation.answer(_PROJECT, "why?", whole=True)

    assert answer.text == "It waits for you." and not answer.failed
    assert "w" * 400 in box.commands[0] and "w" * 1_000 not in box.commands[0]


@pytest.mark.parametrize("words", sorted(WORDS))
def test_the_tech_lead_replies_to_a_very_long_comment(lead, words):
    box = lead([])
    live = comments.live_world(_PROJECT, None, whole=True)
    world = replace(_Recorded(card_state.NOT_STARTED, held=False).world(), reply=live.reply,
                    around=live.around)
    [one] = comments.people_said("12", [said("po-admin-12", WORDS[words])], answered=set(),
                                 since=SINCE)

    comments.reply_to(_PROJECT, world, one, whole=True)

    command = _its_command(box, "kimi")
    assert "this comment was cut here" in command and len(command) > 30_000
    assert "only the beginning of the comment" in command


# ── the product role ────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def told(session, monkeypatch):
    """What the product role is told at the first message of a conversation, written from a card
    whose four comments are very long, by everything that is real but the model: `around` is what
    was said in the conversation before it."""
    import beeverforge.adapters.tracker.registry as registry
    from beeverforge.product import engine
    from beeverforge.roles import recollection
    from beeverforge.roles import session as roles_session

    class _Card:
        def get_ticket(self, ref):
            return SimpleNamespace(title="Export", state="open", labels=[])

        def comments(self, ref):
            return [SimpleNamespace(author="ana", body="z" * 90_000) for _ in range(4)]

    def over(around: str) -> tuple[str, int]:
        harness = Scripted("All is well.")
        monkeypatch.setattr("beeverforge.adapters.agent.build_product", lambda project: harness)
        monkeypatch.setattr(roles_session, "_said_before", lambda ex, arrival_ts, room=None: (
            around if room is None else around.encode()[:room].decode(errors="ignore")))
        blocks = recollection.Remembered(
            product_block="What the product remembers\n- " + "é" * 1_500,
            held_block="Held in confidence\n- " + "é" * 1_000)
        monkeypatch.setattr(recollection, "of_a_message", lambda project, **kw: blocks)
        real = page._the_card
        with monkeypatch.context() as m:
            def the_card(*given, **named):
                with monkeypatch.context() as inner:
                    inner.setattr(registry, "build_tracker", lambda project, token=None: _Card())
                    return real(*given, **named)

            m.setattr(page, "_the_card", the_card)
            engine.turn(session.project, engine.Message(
                id="m1", project="acme", speaker=ADMIN, conversation=f"person:{ADMIN}",
                text="why did this stop?", context={"page": "card", "card": "7"}))
        [run] = harness.runs
        assert "é" * 1_500 in run.message and around in run.message
        return run.message, room.size(run.message) + run.instructions.stat().st_size
    return over


@pytest.mark.parametrize("words", sorted(WORDS))
def test_a_sessions_message_is_read_on_standard_input_and_never_is_an_argument(
        tmp_path, monkeypatch, words):
    """Against a program that stands where the CLI does and keeps its command line and its input."""
    message = WORDS[words][:160_000]
    world = World(tmp_path, monkeypatch)
    (tmp_path / "plan.json").write_text('[{"say": "done"}]')
    page_ = tmp_path / "role.md"
    page_.write_text("the role")
    agent = world.module._agent
    sandbox, _ground = world.module._workspace()

    ran = agent.converse(
        SessionTurn(message=message, session="s-1", home=tmp_path / "home", instructions=page_,
                    tools=("true",), seconds=60),
        sandbox=sandbox, workspace=Workspace(path=str(world.view), branch="main",
                                             base_branch="main"))

    [run] = [json.loads(line) for line in (tmp_path / "runs.jsonl").read_text().splitlines()]
    assert ran.ok and run["message"] == message
    assert max(len(arg) for arg in run["argv"]) < 1_000


@pytest.mark.parametrize("before", ["said before", "и" * 24_000], ids=["little", "much"])
def test_all_a_session_is_told_as_it_opens_stays_in_the_budget_and_uses_it(told, before):
    """24,000 characters of a conversation in Cyrillic are 48,000 bytes: the page kept back
    24,000 for them, and nothing for what the session remembers."""
    message, whole = told(before)

    budget = orchestrator_context.DEFAULT_PROMPT_BUDGET
    assert budget - 2_000 < whole <= budget, whole
    assert message.count("more characters left out") == 4
