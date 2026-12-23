"""The pass that resolves a conflict has a role of its own, and is told what the other side is for.

WHAT IT GOT BEFORE (#1303). The executor's role, whose rules forbid the `git add` the pass needs and
ask for a new test first, and the names of the files. To keep both intents it had to guess the
base's from the lines. It now leads with `roles/integrator.md`, and is handed the conflicts with
both sides and, for each commit of the base that touched those files, its title and the objective
of the card it came from.
"""
# ruff: noqa: F811 — fixtures imported by name

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.adapters.agent.registry import HARNESSES
from beeverforge.contracts import Ticket
from tests.test_a_conflict_gets_a_builder_pass_before_anybody_is_called import (  # noqa: F401
    NO_POISON,
    THE_BASES,
    Builder,
    _a_git_that_knows_nobody,
    git_bed,
    mends_the_gate,
    resolves,
    the_job,
    world,
)
from tests.test_one_author_writes_the_close_of_a_repair_brief import _Box, _staged_prompt

OBJECTIVE = "Invoices over 100 need a second signature."


class Told(Builder):
    """Records the role each pass was sent in as."""

    def repair(self, *, sandbox, workspace, context, failure_log):
        self.roles = [*getattr(self, "roles", []), context.pass_role]
        return super().repair(sandbox=sandbox, workspace=workspace, context=context,
                              failure_log=failure_log)


@pytest.fixture
def told(tmp_path, world):
    """`told(message, card=)`: a conflict with one commit of the base, and the pass's builder."""
    def run(message, *, card=None, base_files=None, how=resolves, **manifest):
        runner, box, forge, tracker, _ = the_job(
            tmp_path, world, base_files=base_files or {"shared.py": THE_BASES},
            builder=Told([how]), **manifest)
        box.message, mine = message, tracker.get_ticket

        def get_ticket(ref):
            if ref == "#41":
                return mine(ref)
            if isinstance(card, Exception):
                raise card
            return Ticket(id=ref, title="a limit", objective=card or "", repo="acme/app")
        tracker.get_ticket = get_ticket
        result = runner.run("#41")
        assert result.pushed_after_review, result.note
        return runner.agent
    return run


def test_the_pass_is_the_integrators_and_reads_both_sides(told):
    builder = told("#12: A limit on invoices (#57)", card=OBJECTIVE)

    [brief] = builder.briefs
    assert builder.roles == ["integrator"]
    assert "#12: A limit on invoices (#57)" in brief and OBJECTIVE in brief
    assert "ALPHA = 10\n" in brief and "ALPHA = 100\n" in brief and "<<<<<<<" in brief


def test_a_card_the_forge_does_not_own_is_found_by_its_trailer(told):
    [brief] = told("A limit on invoices\n\nCard: PROJ-31", card=OBJECTIVE).briefs
    assert "A limit on invoices" in brief and OBJECTIVE in brief


@pytest.mark.parametrize(("message", "card"), [
    ("#12: A limit on invoices", RuntimeError("the board is away")),
    ("A person's own commit", None),
], ids=["card unread", "no card"])
def test_a_commit_whose_card_is_not_known_is_named_by_its_title(told, message, card):
    [brief] = told(message, card=card).briefs
    assert message in brief and "card's objective" not in brief


def test_a_gate_red_on_the_new_base_is_still_the_executors(told):
    builder = told("the base moves", base_files={"poison.txt": "BAD\n"}, how=mends_the_gate,
                   validate=NO_POISON)
    assert builder.roles == ["executor"]


def test_a_git_that_answers_nothing_leaves_the_pass_the_names():
    from beeverforge.orchestrator import integration
    from beeverforge.orchestrator.merge_conflict import Started

    def broken(**_):
        raise RuntimeError("the box is gone")
    job, ws = SimpleNamespace(sandbox=SimpleNamespace(run=broken)), SimpleNamespace()
    started = Started(True, conflicts={"x": None}, base_sha="b" * 40)
    theirs = integration.what_was_merged(job, ws, "a" * 40, started)
    assert theirs == [] and integration.the_other_side(job, ws, theirs, started, "main") == ""


@pytest.mark.parametrize("kind", sorted(HARNESSES))
@pytest.mark.parametrize("role", ["integrator", "executor"])
def test_every_harness_leads_a_repair_with_the_role_it_is_given(tmp_path, kind, role):
    """The real `repair` of each shipped row, read from the command that reached the box."""
    from beeverforge.adapters.agent.base import AgentContext
    from beeverforge.adapters.sandbox.base import Workspace

    box = _Box(tmp_path / "wt", heals=lambda path: None)
    (tmp_path / "ws").mkdir()
    HARNESSES[kind](role="executor").repair(
        sandbox=box, workspace=Workspace(path=tmp_path / "ws", branch="b", base_branch="main"),
        context=AgentContext(ticket=Ticket(id="#41", title="t", objective="o", repo="acme/app"),
                             pass_role=role),
        failure_log="- shared.py", instruction="resolve it")

    prompt = _staged_prompt(box.harness_commands[0])
    for name in ("integrator", "executor"):
        assert (f"# Role: {name.capitalize()}" in prompt) is (name == role), (kind, prompt[:200])
