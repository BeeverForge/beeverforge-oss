"""What lifted the hold reaches the builder (K7 of the call of 2026-12-11).

WHAT HAPPENED. A card awaiting refinement was lifted by a person's instruction written on it as a
comment — the exact path the document must have, and the exact words to use for missing evidence.
The start door counted that comment (`endings.a_person_spoke_since`) and the card started. The
builder delivered the document at another path, without those words: it never saw the comment.
`ticket_brief` carried the card's fields and nothing of its thread.

THE RULE PINNED HERE. What a person said on the card since its last ending is the instruction for
the next run, and the run is handed it:

  1. one function says what was said since (`endings.said_since`), and the door's "a person spoke"
     is that function's answer — the two cannot disagree: a person's comment after the newest
     ending is carried, the platform's own never, one from before the ending never;
  2. the card's next run reads them from its record and its thread (`endings.instruction_for`);
  3. the builder's brief carries them as their own section — who, when, the text, between the
     brief's own markers — bounded, saying what it left out; the planner reads the same brief
     (whose words bind and whose are context: `test_only_who_may_instruct_instructs_the_builder`);
  4. the worker hands them to the run, on the worker's box and on a remote box alike;
  5. an instruction given through `product_resume_parked` keeps reaching the brief as it did.
"""
# ruff: noqa: F811 — `deployment` and `repo` are fixtures, imported by name

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from beeverforge.adapters.agent.base import AgentContext, CardComment, ticket_brief
from beeverforge.contracts import AgentRunResult, JobState, Manifest, RunResult, Ticket
from beeverforge.contracts.ticket import AcceptanceCriterion
from beeverforge.runtime import endings
from beeverforge.runtime.temporal.io import RunJobInput
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ASKER,
    _queued,
    _refined,
    _requeued,
    _tracker,
    deployment,
    refined_history,
    said,
)
from tests.test_walking_skeleton import repo  # noqa: F401 — the fixture

INSTRUCTION = ("put the analysis at docs/analysis/pricing-rules.md and write 'evidence not "
               "provided' wherever a rule has no source")
AFTER, BEFORE = "2026-12-09T09:00:00+00:00", "2026-12-07T09:00:00+00:00"


# ── 1. one function for "what was said since" ──────────────────────────────────────────────────

def test_what_was_said_since_is_a_persons_comment_after_the_ending_and_nothing_else():
    thread = [said(ASKER, "please write the analysis", BEFORE),
              said("beeverforge[bot]", "the job started", AFTER),
              said(ASKER, INSTRUCTION, AFTER)]
    since = refined_history().rows[-1].facts[endings.ENDED]["at"]

    got = endings.said_since(thread, since)

    assert [(c["author"], c["body"]) for c in got] == [(ASKER, INSTRUCTION)]
    assert got[0]["created_at"] == AFTER


def test_the_door_and_the_brief_read_the_same_answer():
    since = "2026-12-08T10:00:00+00:00"
    for thread in ([], [said(ASKER, "x", BEFORE)], [said("beeverforge[bot]", "x", AFTER)],
                   [said(ASKER, INSTRUCTION, AFTER)], [said(ASKER, "undated", "")]):
        assert endings.a_person_spoke_since(thread, since) is bool(
            endings.said_since(thread, since)), thread


# ── 2. the card's next run reads them from its record and its thread ───────────────────────────

def test_the_next_run_reads_what_a_person_said_since_the_card_last_ended(deployment):
    ref = _queued(deployment)
    tracker = _tracker(deployment)
    tracker.say(ref, "please write the analysis", author=ASKER)
    _refined(deployment, ref)
    _requeued(deployment, ref)
    tracker.say(ref, INSTRUCTION, author=ASKER)

    got = endings.instruction_for(deployment, ref, tracker=tracker)

    assert [(c["author"], c["body"]) for c in got] == [(ASKER, INSTRUCTION)], got


def test_a_card_that_never_ran_carries_what_a_person_said_on_it(deployment):
    """CHANGED BY T1: a card that never ended without delivering is handed what was said on it
    since it last ran — here it never ran, so everything a person said. Before, it carried nothing,
    and an instruction written on a card that never ran reached no run."""
    ref = _queued(deployment)
    tracker = _tracker(deployment)
    tracker.say(ref, INSTRUCTION, author=ASKER)

    got = endings.instruction_for(deployment, ref, tracker=tracker)
    assert [(c["author"], c["body"]) for c in got] == [(ASKER, INSTRUCTION)]


def test_a_thread_that_cannot_be_read_carries_nothing_and_says_so(deployment, caplog):
    ref = _queued(deployment)
    _refined(deployment, ref)

    class _Unreadable:
        def comments(self, _ref):
            raise RuntimeError("the tracker is down")

    assert endings.instruction_for(deployment, ref, tracker=_Unreadable()) == []
    assert any("BEEVERFORGE_INSTRUCTION_UNREAD" in r.getMessage() for r in caplog.records)


def test_a_thread_the_tracker_could_not_look_at_is_unread_never_nobody_said_anything(
        deployment, caplog):
    """THE SHAPE EVERY ADAPTER USES: `comments` answers `None` for "could not look" (the port's
    contract) and never raises. Here the real local tracker is asked for a card it does not hold."""
    tracker = _tracker(deployment)
    assert tracker.comments("#9999") is None

    got = endings.instruction_for(deployment, "#9999", tracker=tracker)

    assert got == []
    assert any("BEEVERFORGE_INSTRUCTION_UNREAD" in r.getMessage() for r in caplog.records)
    with pytest.raises(endings.Unread):
        endings.said_since(None, "")
    with pytest.raises(endings.Unread):
        endings.a_person_spoke_since(None, "")


def test_a_thread_that_was_read_and_is_empty_is_not_said_to_be_unread(deployment, caplog):
    ref = _queued(deployment)

    assert endings.instruction_for(deployment, ref, tracker=_tracker(deployment)) == []
    assert not any("BEEVERFORGE_INSTRUCTION_UNREAD" in r.getMessage() for r in caplog.records)


# ── 3. the brief carries them, fenced and bounded ──────────────────────────────────────────────

def _card() -> Ticket:
    return Ticket(id="#67", title="Write the pricing rules analysis", objective="An analysis",
                  repo="acme", acceptance_criteria=[AcceptanceCriterion(text="every rule")])


def test_the_brief_carries_who_said_it_when_and_the_text_fenced():
    """CHANGED 2026-12-13: the section said "follow it" over a block fenced as data never to be
    obeyed. What the card's requester said is now fenced as an INSTRUCTION, which binds."""
    brief = ticket_brief(AgentContext(ticket=_card(), said_since=[
        CardComment(author=ASKER, at=AFTER, text=INSTRUCTION, standing="requester")]))
    plain = ticket_brief(AgentContext(ticket=_card()))

    heading = "### Said on this card since its last run, by people who may instruct it"
    assert heading in brief and heading not in plain
    section = brief[brief.index(heading):]
    assert INSTRUCTION in section and ASKER in section and AFTER[:16] in section
    # fenced: the text sits between the brief's own markers, like every person's words
    opened, closed = section.index("<<<instruction "), section.index("<<<end instruction ")
    assert opened < section.index(INSTRUCTION) < closed, section


def test_the_brief_is_bounded_and_says_what_it_left_out():
    many = [CardComment(author=ASKER, at=f"2026-12-09T09:{i:02d}:00+00:00",
                        text=f"instruction {i} " + "x" * 3000, standing="requester")
            for i in range(10)]

    brief = ticket_brief(AgentContext(ticket=_card(), said_since=many))
    section = brief[brief.index("### Said on this card since its last run"):]

    assert "instruction 9 " in section, "the newest instruction is the one kept first"
    assert "instruction 0 " not in section
    assert "left out" in section
    shown = section.count("\n- ")
    assert f"[{shown} comment(s) cut at" in section, (
        "a comment that was left out is counted as cut too")
    assert len(section) < endings_bound() + 2000


def endings_bound() -> int:
    from beeverforge.adapters.agent.base import SAID_SINCE_MAX_CHARS

    return SAID_SINCE_MAX_CHARS


# ── 4. the worker hands them to the run ────────────────────────────────────────────────────────

def _worker_side(monkeypatch, said_since):
    import beeverforge.runtime.temporal.activities as acts

    ran: list[dict] = []
    project = SimpleNamespace(name="p", knowledge_experiment=False)
    monkeypatch.setattr(acts, "ProjectRegistry", lambda: SimpleNamespace(get=lambda _n: project))
    monkeypatch.setattr(acts, "_runner_view", lambda _p, _i: (project, ""))
    monkeypatch.setattr(acts, "installed_box_traits", lambda _s: SimpleNamespace(remote=False))
    monkeypatch.setattr(endings, "instruction_for", lambda _p, _card, *, tracker: said_since)

    def runner(*_a, **_kw):
        def run(issue, **kw):
            ran.append(kw)
            return RunResult(ticket_id=issue, state=JobState.PR_OPEN)

        return SimpleNamespace(run=run, tracker=object(), knowledge_arm=lambda: None)

    monkeypatch.setattr(acts, "build_runner", runner)
    return acts, ran


def test_the_worker_hands_the_run_what_was_said_since(monkeypatch):
    comment = {"author": ASKER, "created_at": AFTER, "body": INSTRUCTION}
    acts, ran = _worker_side(monkeypatch, [comment])

    acts._do_run_job(RunJobInput(project="p", issue="67", sandbox="worktree"))  # noqa: SLF001

    assert ran[0]["said_since"] == [comment]


def test_a_run_with_nothing_said_since_is_run_as_before(monkeypatch):
    acts, ran = _worker_side(monkeypatch, [])

    acts._do_run_job(RunJobInput(project="p", issue="67", sandbox="worktree"))  # noqa: SLF001

    assert "said_since" not in ran[0]


def test_a_remote_box_is_told_what_was_said_since():
    import beeverforge.runtime.temporal.activities as acts
    from beeverforge.runtime import boxed_job

    comment = {"author": ASKER, "created_at": AFTER, "body": INSTRUCTION}
    env = acts._the_said_env([comment])  # noqa: SLF001
    assert acts._the_said_env([]) == {}  # noqa: SLF001
    cfg = boxed_job.config_from_env({"BEEVERFORGE_PROJECT": "p", "BEEVERFORGE_ISSUE": "67",
                                     "BEEVERFORGE_REPO": "acme/x", **env})
    assert cfg.said_since == [comment]
    junk = boxed_job.config_from_env({"BEEVERFORGE_PROJECT": "p", "BEEVERFORGE_ISSUE": "67",
                                      "BEEVERFORGE_REPO": "acme/x",
                                      "BEEVERFORGE_SAID_SINCE": "{not json"})
    assert junk.said_since == []
    assert json.loads(env["BEEVERFORGE_SAID_SINCE"]) == [comment]


def _the_remote_launch(monkeypatch, *, said):
    """`_run_remote` as the worker runs it, the launcher replaced by a capture of what it is
    handed: the project, the journal and the card's tracker are stood in for; the merge of the
    comments into the box's environment is the real one."""
    import beeverforge.observability.registry as obs
    import beeverforge.paths as paths
    import beeverforge.runtime.temporal.activities as acts

    project = SimpleNamespace(name="p", knowledge_experiment=False)
    launched: dict = {}
    monkeypatch.setattr(acts, "ProjectRegistry", lambda: SimpleNamespace(get=lambda _n: project))
    monkeypatch.setattr(obs, "journal_for", lambda *_a, **_k: object())
    monkeypatch.setattr(paths, "events_file", lambda *_a, **_k: "events.jsonl")
    monkeypatch.setattr(acts, "_tracker_for_the_card", lambda _p, _i: object())
    monkeypatch.setattr(endings, "instruction_for", lambda _p, _card, *, tracker: said)
    monkeypatch.setattr(acts, "_remote_launch",
                        lambda *a, **k: launched.update(k) or RunResult(
                            ticket_id="67", state=JobState.PR_OPEN))
    return acts, launched


def test_a_remote_box_is_launched_with_what_was_said_since(monkeypatch):
    from beeverforge.runtime.temporal.io import RunJobInput

    comment = {"author": ASKER, "created_at": AFTER, "body": INSTRUCTION}
    acts, launched = _the_remote_launch(monkeypatch, said=[comment])

    acts._run_remote(RunJobInput(project="p", issue="67", sandbox="fargate"))  # noqa: SLF001

    assert json.loads(launched["extra_env"]["BEEVERFORGE_SAID_SINCE"]) == [comment]


def test_a_remote_box_is_launched_as_before_when_nothing_was_said(monkeypatch):
    from beeverforge.runtime.temporal.io import RunJobInput

    acts, launched = _the_remote_launch(monkeypatch, said=[])

    acts._run_remote(RunJobInput(project="p", issue="67", sandbox="fargate"))  # noqa: SLF001

    assert "BEEVERFORGE_SAID_SINCE" not in launched["extra_env"]


def test_a_card_whose_tracker_cannot_be_built_launches_its_box_without_and_says_so(
        monkeypatch, caplog):
    """The box is launched with the card alone, and the log says by name that its instruction was
    not read: `_tracker_for_the_card` answers None, which `_said_since` reads as nothing to ask."""
    from temporalio.testing import ActivityEnvironment

    import beeverforge.adapters.tracker.registry as trackers
    import beeverforge.runtime.temporal.activities as acts

    def _down(_view):
        raise RuntimeError("the tracker's credentials are gone")

    monkeypatch.setattr(trackers, "build_tracker", _down)
    monkeypatch.setattr(acts, "_runner_view", lambda project, _issue: (project, ""))

    got = ActivityEnvironment().run(acts._tracker_for_the_card,  # noqa: SLF001
                                    SimpleNamespace(name="p"), "67")

    assert got is None
    assert any("BEEVERFORGE_INSTRUCTION_UNREAD" in r.getMessage() for r in caplog.records)
    assert acts._said_since(SimpleNamespace(name="p"), "67", None) == []  # noqa: SLF001


def test_the_box_hands_the_run_what_was_said_since(monkeypatch, tmp_path):
    """`run_boxed` reads the comments from its environment and hands them to the runner."""
    import beeverforge.factory as factory
    from beeverforge.runtime import boxed_job

    comment = {"author": ASKER, "created_at": AFTER, "body": INSTRUCTION}
    cfg = boxed_job.config_from_env({"BEEVERFORGE_PROJECT": "p", "BEEVERFORGE_ISSUE": "67",
                                     "BEEVERFORGE_REPO": "acme/x",
                                     "BEEVERFORGE_SAID_SINCE": json.dumps([comment])})
    ran: dict = {}

    def _runner(*_a, **_k):
        def run(issue, **kw):
            ran.update(kw)
            return RunResult(ticket_id=issue, state=JobState.PR_OPEN)

        return SimpleNamespace(run=run, knowledge_arm=lambda: None)

    monkeypatch.setattr(boxed_job, "_clone", lambda *_a, **_k: None)
    monkeypatch.setattr(factory, "build_runner", _runner)
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))

    boxed_job.run_boxed(cfg, workdir=tmp_path, token=None)

    assert ran["said_since"] == [comment]


def test_the_attended_driver_hands_the_run_what_was_said_since(monkeypatch):
    """`beeverforge run` and `poll` — the one-machine deployment's only scheduler — hand the run
    the instruction a person gave, as the worker does."""
    from beeverforge import cli

    comment = {"author": ASKER, "created_at": AFTER, "body": INSTRUCTION}
    ran: list[dict] = []

    def _runner(*_a, **_k):
        def run(issue, **kw):
            ran.append(kw)
            return RunResult(ticket_id=issue, state=JobState.PR_OPEN)

        return SimpleNamespace(run=run, tracker=object())

    monkeypatch.setattr(cli, "build_runner", _runner)
    monkeypatch.setattr(endings, "instruction_for", lambda _p, _card, *, tracker: [comment])
    monkeypatch.setattr("beeverforge.lifecycle.handed_back.apply", lambda *_a, **_k: [])
    monkeypatch.setattr("beeverforge.observability.job_record.record_job", lambda **_k: None)
    monkeypatch.setattr("beeverforge.observability.job_record.record_job_ending",
                        lambda **_k: None)
    monkeypatch.setattr("beeverforge.observability.job_record.record_ending",
                        lambda *_a, **_k: None)

    cli._drive_one(SimpleNamespace(name="p"), "67", sandbox="worktree", image="")  # noqa: SLF001

    assert ran == [{"said_since": [comment]}]


def test_the_builder_and_the_planner_are_handed_it_in_their_brief(repo, tmp_path):
    """End to end on a real repository: the run hands the agent a context carrying what was said,
    and the brief it is prompted with — the planner's and the executor's — has it."""
    from tests.test_walking_skeleton import FakeForge, FakeTracker, _runner

    seen: list[AgentContext] = []

    class _Agent:
        def execute(self, *, sandbox, workspace, context):
            seen.append(context)
            (workspace.path / "analysis.md").write_text("# rules\n")
            return AgentRunResult(ok=True, summary="the analysis", cost_usd=0.01,
                                  actions=["Edit: analysis.md"])

        def repair(self, *, sandbox, workspace, context, failure_log):
            return AgentRunResult(ok=True)

    ticket = Ticket(id="#1", title="analysis", objective="write it", repo="o/app",
                    acceptance_criteria=[AcceptanceCriterion(text="the analysis exists")])
    runner = _runner(repo, FakeTracker(ticket),
                     Manifest(validate={"test": "true", "security": "true"}), tmp_path,
                     agent=_Agent(), forge=FakeForge())
    runner.run("#1", said_since=[{"author": ASKER, "created_at": AFTER, "body": INSTRUCTION}])

    [context] = seen
    assert [(c.author, c.text) for c in context.said_since] == [(ASKER, INSTRUCTION)]
    assert INSTRUCTION in ticket_brief(context)


# ── 5. an instruction through resume keeps reaching the brief ──────────────────────────────────

def test_an_instruction_given_on_resume_is_still_in_the_brief():
    """`product_resume_parked` writes the instruction into the card's body under its own heading;
    the brief carries every section of the body its fields do not, as it did."""
    from beeverforge.adapters.tracker.parse import parse_ticket_body

    raw = ("## Objective\n\nAn analysis\n\n## Instruction for the next attempt\n\n"
           f"{INSTRUCTION}\n")
    ticket = parse_ticket_body(id="#67", title="analysis", body=raw, repo="acme")
    assert INSTRUCTION in ticket_brief(AgentContext(ticket=ticket))

