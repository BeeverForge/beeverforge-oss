"""No card takes a lane before the platform verified it can be built as written; a card nobody built
by contract is REHEARSED, and its plan is verified, recorded and handed to the builder
(ready-before-the-lane §3 and §5).

THE OWNER'S RULE. "A card must never enter the factory needing something from the product owner or
the Tech Lead. For a card written by hand, the pre-flight must catch the need and never get to
execute and 'discover' that it needs refinement." Readiness ran in the job's pre-flight — after the
job had started, with the project's lane held while it checked.

THE RULE THIS FILE HOLDS, on real parts — a deployment's registry, its local board, its SQLite store,
the card's code repository and the product's documents brought up through the repository cache —
with the model faked at the harness:
  * every start door asks the door before the lane before a job exists, and a card it does not
    verify never takes the lane: the pickup (between the scan and the start), the manual scan, a
    start by name, the ask to queue, the attended run;
  * ONE pre-flight model call carries the sizing, the waits question and the plan;
  * the rehearsal reads what the builder will be handed, all of it — what a person said on the
    card since its last run ended included — and a verdict taken before they spoke is not reused;
  * the platform VERIFIES the plan — a citation that does not exist, a criterion with no plan, a
    check nothing can run is a missing item — and a verified plan reaches the builder as `## Plan`;
  * a card that is not ready is routed by cause: the card's content to the product owner with a
    proposed wording, a capability the factory lacks to the operators with the requester told, a
    true wait to a decision; nothing parks a card, no Needs Action before a job exists;
  * a verdict holds for the card's digest and the commits it was validated against: an unchanged
    card is not rehearsed again, a changed one or moved commits are, and a refusal fixed elsewhere
    lifts by itself when the commits move;
  * a rehearsal that cannot run starts nothing, is tried again, and the operators are told.
Generic examples only.
"""

from __future__ import annotations

import asyncio
import json
import logging
import subprocess
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.contracts import refinement
from beeverforge.runtime import endings, ready
from beeverforge.runtime.temporal.io import PollInput, ReadyInput, ScanInput, StartJobsInput
from tests import the_git_bed

pytestmark = pytest.mark.the_door
git_bed = the_git_bed.git_bed

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "ready_before_the_lane"
DOCS = "acme/invoices-context"
ADMIN = "po-admin-7"
ASKER = "requester-3"
SOURCE = ("\n## Source\n\nExecutes **REQ-0007** in `acme/invoices-context` — "
          "`requirements/0007-show-the-invoice-totals.md`.\n")
ROUNDING = "A total of 10.005 is shown as 10.01."


def step(n: int = 1, **more) -> dict:
    out = {"criterion": n, "reads": ["code:src/invoices/totals.py", "requirement:Rounding"],
           "changes": ["src/invoices/totals.py"], "creates": [f"tests/test_rounding_{n}.py"],
           "check": f"new test: tests/test_rounding_{n}.py"}
    return {**out, **more}


def answer(*steps, missing=(), verdict="fit", waits=(), children=()) -> dict:
    return {"verdict": verdict, "reasons": "one cohesive outcome", "touches": ["src/invoices"],
            "children": list(children), "questions": [], "waits": list(waits),
            "plan": list(steps), "missing": list(missing)}


class _Model:
    """The model the one pre-flight call reaches: every prompt it was given, and its answer."""

    def __init__(self):
        self.prompts: list[str] = []
        self.answer: dict = answer(step())
        #: answers given in order, one per call, before `answer` is given to every later one
        self.queue: list[dict] = []
        self.down = ""

    def ask(self, *, sandbox, workspace, prompt, phase="ask"):
        from beeverforge.contracts import AgentRunResult

        self.prompts.append(prompt)
        if self.down:
            raise RuntimeError(self.down)
        said = self.queue.pop(0) if self.queue else self.answer
        return AgentRunResult(ok=True, summary=f"I read the card.\n\n```json\n"
                                               f"{json.dumps(said)}\n```")


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                          check=True).stdout.strip()


def _commit(repo: Path, path: str, text: str, message: str) -> None:
    (repo / path).parent.mkdir(parents=True, exist_ok=True)
    (repo / path).write_text(text)
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgSign=false",
         "commit", "-qm", message)


@pytest.fixture
def world(git_bed, tmp_path, monkeypatch):
    """A deployment: its registry, its local board, its SQLite store (the card's record and the
    verdicts), the card's code repository and the product's documents served to the cache, the
    model at the harness, the product owner's question and the operators' channel recorded."""
    for name, value in {"BEEVERFORGE_BOARD_DB": "board.db", "BEEVERFORGE_REGISTRY": "reg.yaml",
                        "BEEVERFORGE_LOG_DIR": "logs", "BEEVERFORGE_STATE_DIR": "state",
                        "BEEVERFORGE_METRICS_DB": "metrics.db",
                        "BEEVERFORGE_REPO_CACHE": "cache"}.items():
        monkeypatch.setenv(name, str(tmp_path / value))
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    import beeverforge.credentials as credentials
    import beeverforge.factory as factory
    from beeverforge.adapters.agent import registry as harnesses
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.product.board import forget_board
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime.temporal import activities as acts

    acts._WAITS_SAID.clear()  # a note already said on another test's card #1 is not said again

    code = the_git_bed.a_served_tree(git_bed, FIXTURE / "code", tmp_path / "code-origin")
    docs = the_git_bed.a_served_tree(git_bed, FIXTURE / "context", tmp_path / "docs-origin")
    monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for",
                        lambda project, repo="", *, token=None: str(
                            docs if "context" in str(repo) else code))
    monkeypatch.setattr(credentials, "forge_token", lambda: None)
    monkeypatch.setattr(factory, "github_app_token_from_env", lambda: None)
    registry = ProjectRegistry()
    registry.add(Project(name="acme", repo_path=str(tmp_path / "acme"), language="en", lane=1,
                         tracker=ProviderRef(kind="local", repo="acme", options={}),
                         product=ProductConfig(docs_repo=DOCS, admins=[ADMIN])))
    project = registry.get("acme")
    LocalBoardSetup().create(project=project, owner="", title="acme", token=None)
    forget_board()
    model = _Model()
    monkeypatch.setitem(harnesses.HARNESSES, "claude_code", lambda **kw: model)
    asked: list[tuple] = []
    monkeypatch.setattr(endings, "ask_the_product_owner",
                        lambda project_, tracker_, ticket_, reason, **kw: asked.append(
                            (str(getattr(ticket_, "id", "")), reason, kw)) or "asked")
    told: list[str] = []
    monkeypatch.setattr(factory, "notifier_for_project", lambda row: SimpleNamespace(
        notify=lambda *, message, level="info": told.append(message)))
    yield SimpleNamespace(project=project, model=model, code=code, docs=docs, asked=asked,
                          told=told)
    forget_board()


def _tracker(w):
    from beeverforge.adapters.tracker.registry import build_tracker

    return build_tracker(w.project)


def _board(w):
    from beeverforge.adapters.board import build_board

    return build_board(w.project)


def _column(w, ref: str) -> str:
    from beeverforge.adapters.board.base import stage_key
    from beeverforge.contracts.refs import canonical_ref

    board = _board(w)
    return stage_key(board, (board.columns() or {}).get(canonical_ref(ref), ""))


def queued(w, title: str = "Round invoice totals to two decimals", criteria=(ROUNDING,),
           *, front: str = "", author: str = ASKER) -> str:
    """A card written BY HAND — nothing of the contract declared — queued in TO-DO."""
    body = (front + f"## Objective\n\n{title}.\n\n## Acceptance criteria\n\n"
            + "\n".join(f"- {c}" for c in criteria) + "\n" + SOURCE)
    ref = _tracker(w).create_ticket(title=title, body=body, author=author)
    _board(w).set_column(issue=ref, issue_url="", name="TO-DO")
    return ref.lstrip("#")


#: A module no tree holds, and the criterion of a card that NAMES it: the card's own premise is
#: false — its content, which a person can correct. (A file only a PLAN named is another matter:
#: `test_what_only_the_plan_named_is_the_rehearsals_own_failure_and_never_the_product_owners`.)
NOT_THERE = "src/export/xlsx_writer.py"
NAMES_IT = (f"The export goes through `{NOT_THERE}`.",)


def not_ready(w) -> str:
    """A card queued by hand that names `NOT_THERE`: a plan that changes it is not verified, for
    the card's content."""
    return queued(w, "Export the totals", NAMES_IT)


def door(w, ref: str) -> ready.Ready:
    return ready.before_the_lane(w.project, ref)


def history(w, ref: str):
    from beeverforge.lifecycle import record

    return record.read(record.keyed_sink(), w.project.name, ref)


def comments(w, ref: str) -> list[str]:
    return [c.body for c in _tracker(w).comments(ref) or []]


# ── a verified plan starts the card, and reaches the builder ────────────────────────────────────

def test_a_hand_written_card_whose_plan_holds_starts_and_its_plan_reaches_the_builder(world,
                                                                                    tmp_path):
    from beeverforge.adapters.agent.base import AgentContext
    from beeverforge.adapters.agent.claude_code import ClaudeCodeAdapter
    from tests.a_product_with_its_context import a_runner

    ref = queued(world)

    out = door(world, ref)

    assert out.ok and len(world.model.prompts) == 1
    verdict = ready.latest(world.project, ref)
    assert verdict.ready and verdict.kind == ready.REHEARSED
    assert verdict.code_commit == _git(world.code, "rev-parse", "HEAD")
    ticket = _tracker(world).get_ticket(ref)
    plan = ready.plan_for(world.project, ticket)
    assert "tests/test_rounding_1.py" in plan and "requirement:Rounding" in plan
    assert "verified by the platform" in plan
    runner = a_runner(world.code, ticket, object(), tmp_path, project=world.project)
    assert runner._rehearsed_plan(ticket) == plan
    told = ClaudeCodeAdapter()._executor_prompt(AgentContext(ticket=ticket, plan=plan))
    assert f"## Plan\n{plan}" in told, "the executor follows a plan it is given"


class _Builder:
    """A builder that records the brief it was handed and writes its change."""

    def __init__(self) -> None:
        self.plan = None

    def execute(self, *, sandbox, workspace, context):
        from beeverforge.contracts import AgentRunResult

        self.plan = context.plan
        (workspace.path / "src" / "invoices" / "rounding.py").write_text("PLACES = 2\n")
        return AgentRunResult(ok=True, summary="rounded the totals", cost_usd=0.01)

    def repair(self, *, sandbox, workspace, context, failure_log):
        from beeverforge.contracts import AgentRunResult

        return AgentRunResult(ok=True)


def test_a_real_run_hands_the_builder_the_plan_its_door_verified(world, git_bed, tmp_path,
                                                                 monkeypatch):
    from tests.a_product_with_its_context import a_runner

    monkeypatch.setenv("BEEVERFORGE_WORK_DIR", str(tmp_path / "work"))
    ref = queued(world)
    assert door(world, ref).ok
    ticket = _tracker(world).get_ticket(ref)
    origin = the_git_bed.a_bare_origin(git_bed, FIXTURE / "code", tmp_path / "forge")
    checkout = tmp_path / "checkout"
    subprocess.run(["git", "clone", "-q", str(origin), str(checkout)], check=True,
                   capture_output=True)
    builder = _Builder()

    result = a_runner(checkout, ticket, builder, tmp_path, project=world.project).run(ticket.id)

    assert result.pr_url, result.note
    assert builder.plan == ready.plan_for(world.project, ticket) and "tests/test_rounding_1.py" \
        in builder.plan, "the builder's brief carries the verified plan as its `## Plan`"


def test_the_platform_verifies_every_part_of_a_plan_against_the_trees():
    """Pure: the verification reads the trees and never the model's word for them."""
    from beeverforge.contracts.ticket import AcceptanceCriterion, Ticket
    from beeverforge.product import contract
    from beeverforge.runtime import rehearsal

    card = Ticket(id="#9", title="t", objective="o", repo="r",
                  acceptance_criteria=[AcceptanceCriterion(text="one")])
    tree = {"src", "src/app.py", "tests"}
    reach = contract.Reach(code=lambda p: p in tree, code_commit="c0ffee", gates=("test: x",))

    def missing(**plan_step) -> list[str]:
        plan = rehearsal.parse({"plan": [{"criterion": 1, "check": "gate:test", **plan_step}]})
        return [m.needed for m in rehearsal.verify(plan, card, reach).missing]

    assert missing(changes=["src/app.py"], creates=["tests/test_app.py"]) == []
    assert missing(creates=["newtop/deep/x.py"]) == [], "a new folder is the card's work"
    assert "outside the repository" in missing(creates=["../escape.py"])[0]
    assert "no run may write" in missing(creates=[".github/workflows/ci.yml"])[0]
    assert missing(creates=["src/pkg/new.py"]) == [], "a new package under a folder that exists"
    beyond = rehearsal.parse({"plan": [{"criterion": 1, "check": "gate:test"},
                                       {"criterion": 2, "check": "gate:test"}]})
    assert any("a criterion 2" in m.needed for m in rehearsal.verify(beyond, card, reach).missing)
    silent = rehearsal.verify(rehearsal.parse({"verdict": "fit"}), card, reach)
    assert [m.kind for m in silent.missing] == [rehearsal.NO_PLAN], "no plan plans nothing"
    assert missing(check="new test: tests/test_app.py::test_rounds (the half-up case)") == [], (
        "what follows the path says where in the file: the file is what is verified")
    assert missing(creates=["docs/x.md"], check="read: code:docs/x.md — the Decision section") == []


def test_a_plan_that_cites_a_file_the_card_names_and_no_tree_holds_is_not_verified(world):
    """The card points at a file nobody filed, and the plan relies on it: a need a person can
    supply. Not verified, routed to the product owner, never started."""
    world.model.answer = answer(step(reads=["code:src/export/xlsx_writer.py"]))
    ref = queued(world, "Export the totals",
                 ("The export goes through `src/export/xlsx_writer.py`.",))

    out = door(world, ref)

    assert not out.ok and "src/export/xlsx_writer.py" in out.said
    verdict = ready.latest(world.project, ref)
    assert not verdict.ready and verdict.cause == refinement.CARD_CONTENT
    assert _column(world, ref) == "backlog", "routed to the product owner, never started"


def test_a_file_only_the_plan_named_and_no_tree_holds_is_the_plans_slip_not_the_cards_need(world):
    """MEASURED: of some 1,100 files a rehearsal cited, one was misspelled — a decision record that
    was there under a shorter name — and the card, which never mentioned it, was refused for it.
    Nobody can supply a file the card never asked for: it is dropped from the plan handed to the
    builder, counted, and the card starts. A file the plan CHANGES is another matter."""
    from beeverforge.contracts.ticket import AcceptanceCriterion, Ticket
    from beeverforge.product import contract
    from beeverforge.runtime import rehearsal

    world.model.answer = answer(step(reads=["code:src/invoices/totals.py",
                                            "code:docs/adr/0012-a-name-it-misspelled.md"]))
    ref = queued(world)

    out = door(world, ref)

    assert out.ok, out.said
    plan = ready.plan_for(world.project, _tracker(world).get_ticket(ref))
    assert "src/invoices/totals.py" in plan and "0012-a-name-it-misspelled" not in plan

    card = Ticket(id="#9", title="t", objective="o", repo="r",
                  acceptance_criteria=[AcceptanceCriterion(text="one")])
    tree = {"src", "src/app.py"}
    reach = contract.Reach(code=lambda p: p in tree, code_commit="c0ffee", gates=("test: x",))
    slipped = rehearsal.verify(rehearsal.parse({"plan": [{
        "criterion": 1, "reads": ["code:src/app.py", "code:src/nope.py"],
        "check": "gate:test"}]}), card, reach)
    assert slipped.ok and slipped.checked["unlocated"] == 1
    assert slipped.steps[0].reads == ("code:src/app.py",)
    an_address = rehearsal.verify(rehearsal.parse({"plan": [{
        "criterion": 1, "reads": ["code:src/app.py", "https://example.org/the-framework/guide"],
        "check": "gate:test"}]}), card, reach)
    assert an_address.ok and an_address.steps[0].reads == ("code:src/app.py",), (
        "what the builder cannot open and only the plan named is dropped, whatever it is")
    changed = rehearsal.verify(rehearsal.parse({"plan": [{
        "criterion": 1, "changes": ["src/nope.py"], "check": "gate:test"}]}), card, reach)
    assert not changed.ok and "src/nope.py" in changed.missing[0].needed
    later = rehearsal.verify(rehearsal.parse({"plan": [
        {"criterion": 1, "creates": ["src/new.py"], "changes": ["src/new.py"],
         "check": "gate:test"}]}), card, reach)
    assert later.ok, "a file one step creates is there for the steps that change it"


def test_a_check_nothing_can_run_and_a_change_to_a_file_that_is_not_there_are_missing(world):
    world.model.answer = answer(step(check="the reviewer will look at it",
                                     changes=["src/invoices/rounding.py"]))
    ref = queued(world)

    out = door(world, ref)

    assert not out.ok
    assert "src/invoices/rounding.py" in out.said and "the reviewer will look at it" in out.said


def test_what_only_the_plan_named_is_the_rehearsals_own_failure_and_never_the_product_owners(
        world):
    """BLAME FOLLOWS THE NAME. A plan that changes a file the card never mentions, words its check
    in free words or leaves a criterion unplanned has failed BY ITSELF: nobody can supply what the
    card never asked for, and a product owner sent "criterion 2 needs a plan" is asked to rewrite a
    card that was never the problem. It is the factory's: the card is not verified and does not
    start, the operators are told, the requester is told it is not the card — and nobody is asked
    to refine anything. The same path on a card that NAMES it is the card's content."""
    from beeverforge.product import contract
    from beeverforge.runtime import rehearsal

    world.model.answer = answer(step(1, check="the reviewer will look at it",
                                     changes=["src/invoices/rounding.py"]))
    ref = queued(world, criteria=(ROUNDING, "A total of 10.004 is shown as 10.00."))

    out = door(world, ref)

    assert not out.ok, "a plan that does not hold verifies nothing: the card does not start"
    verdict = ready.latest(world.project, ref)
    assert verdict.cause == refinement.PLATFORM_CAPABILITY
    assert {m["kind"] for m in verdict.missing} == {
        rehearsal.UNVERIFIED, contract.CHECK_NOT_EXECUTABLE, rehearsal.NO_PLAN}
    assert {m["who"] for m in verdict.missing} == {contract.OPERATORS}
    assert world.asked == [], "the product owner is asked nothing about a plan"
    assert endings.awaiting_refinement(history(world, ref)) is None, "and it is no refinement"
    assert any("src/invoices/rounding.py" in told for told in world.told), "the operators' to know"
    assert any("not a problem with the card" in said for said in comments(world, ref))

    # …AND BESIDE SOMETHING THE CARD DOES NEED, A PERSON READS ONLY THAT
    world.model.answer = answer(
        step(1, changes=["src/invoices/rounding.py"]),
        missing=[{"criterion": 2, "needed": "the rounding table the finance team uses",
                  "looked": ["documents/"], "who": "requester", "kind": "content"}])
    both = queued(world, "Round the taxes", ("Taxes are rounded.", "As the finance table says."))

    said = door(world, both).said

    assert "the rounding table the finance team uses" in said
    assert "src/invoices/rounding.py" not in said, "the plan's own failure is not the person's"
    assert ready.latest(world.project, both).cause == refinement.CARD_CONTENT

    # …AND THE SAME PATH, NAMED BY THE CARD, IS THE CARD'S
    world.model.answer = _refused_answer()
    named = not_ready(world)
    assert not door(world, named).ok
    assert ready.latest(world.project, named).cause == refinement.CARD_CONTENT
    [item] = ready.latest(world.project, named).missing
    assert item["who"] == contract.TECH_LEAD and NOT_THERE in item["proposed"]


def test_a_criterion_with_no_plan_is_missing_and_the_card_never_touches_the_lane(world):
    from beeverforge.runtime.temporal import activities as acts

    world.model.answer = answer(step(1))
    ref = queued(world, criteria=(ROUNDING, "A total of 10.004 is shown as 10.00."))
    ok = queued(world, "Show the totals per customer", ("The totals are grouped by customer.",))

    from temporalio.testing import ActivityEnvironment

    started = asyncio.run(ActivityEnvironment().run(
        acts.ready_to_start, ReadyInput(project="acme", issues=[ref, ok])))

    assert started == [ok], "the poller starts only what its door verified"
    [item] = [m for m in ready.latest(world.project, ref).missing if m["kind"] == "no_plan"]
    assert item["criterion"] == 2


# ── measured, and corrected: what a plan is held for, and what it is not ───────────────────────

def test_a_label_inside_what_the_builder_is_handed_whole_is_never_missing(world):
    """MEASURED: 55 labels — a section of the requirement worded with a note of where in it, a
    section the requirement names otherwise, a passage of the card quoted without its markup, a
    `requirement:` on a card that executes none — refused 17 delivered cards whose every FILE was
    there. A label points inside something the builder is handed whole: counted, never held."""
    world.model.answer = answer(step(reads=[
        "code:src/invoices/totals.py", "requirement:Rounding (half away from zero, lines 3-4)",
        "requirement:Acceptance criteria", "body:A total of 10.005 is shown as **10.01**"]))
    ref = queued(world)

    out = door(world, ref)

    assert out.ok, out.said
    by_hand = queued(world, "Group the totals", ("The totals are grouped.",))
    _tracker(world).update_body(by_hand, "## Objective\n\nGroup the totals.\n\n"
                                         "## Acceptance criteria\n\n- The totals are grouped.\n")
    world.model.answer = answer(step(reads=["code:src/invoices/totals.py",
                                            "requirement:Acceptance criteria"]))
    assert door(world, by_hand).ok, (
        "a card that executes no requirement, and a plan that says one — in words the card itself "
        "carries: still a label, never the card's need")


def test_a_plan_that_read_the_requirement_where_it_is_lent_at_the_pin_is_verified(world):
    """The rehearsal opened the requirement where the lending put it — beside the tree, at the
    pin — and cited that path. It is the requirement the builder is handed: a label, never a file
    the product's documents are missing."""
    from beeverforge.runtime import product_material

    world.model.answer = answer(step(reads=[
        "code:src/invoices/totals.py",
        f"context:{product_material.AT_THE_PIN}/requirements/0007-show-the-invoice-totals.md"]))

    out = door(world, queued(world))

    assert out.ok, out.said


def test_a_file_cited_under_the_wrong_tree_is_a_file_the_builder_has(world):
    world.model.answer = answer(step(reads=["context:docs/README.md",
                                            "code:documents/footer-wording.md"]))
    assert door(world, queued(world)).ok, "the scheme says where to look first, never where alone"


def test_a_test_under_a_folder_the_card_creates_and_a_new_top_folder_are_the_cards_work(world):
    world.model.answer = answer(step(
        changes=[], creates=["src/invoices/wizard/steps.py", "e2e/rounding.spec.ts",
                             "src/invoices/wizard/steps.test.py"],
        check="new test: src/invoices/wizard/steps.test.py"))
    assert door(world, queued(world)).ok


def test_a_criterion_about_a_document_is_proven_by_reading_and_asks_no_person(world):
    """MEASURED: all 34 criteria a rehearsal marked `manual-verify` were properties of a document
    or of the change itself; the door read each as "needs a person" and refused 12 delivered
    cards. `read:` is the word for them, and it holds nobody."""
    world.model.answer = answer(
        step(1, changes=[], creates=["docs/decisions/0001-rounding.md"],
             check="read: docs/decisions/0001-rounding.md"),
        step(2, changes=[], creates=[], check="read: the change"))
    ref = queued(world, criteria=("A decision record says totals are rounded half up.",
                                  "No test is removed."))

    out = door(world, ref)

    assert out.ok, out.said
    plan = ready.plan_for(world.project, _tracker(world).get_ticket(ref))
    assert "proven by: read: docs/decisions/0001-rounding.md" in plan
    assert "proven by: read: the change" in plan

    world.model.answer = answer(step(check="read: docs/nobody-writes-this.md"))
    refused = door(world, queued(world, "Round the taxes", ("Taxes are rounded.",)))
    assert not refused.ok and "docs/nobody-writes-this.md" in refused.said


def test_a_criterion_only_a_person_can_verify_asks_that_person_in_its_own_words(world):
    """A plan that says `manual-verify` on a card nobody accepted verifying by hand: the card is
    held for that acceptance — said as what it is, to the person who asked for the work, never as
    "names nothing this project can run". With the acceptance on the card, it starts."""
    from beeverforge.product import contract, readiness

    world.model.answer = answer(step(check="manual-verify"))
    ref = queued(world, "Print the invoice", ("The printed invoice fits one page.",))

    out = door(world, ref)

    assert not out.ok and "can only be verified by a person" in out.said
    assert "names nothing this project can run" not in out.said
    [item] = ready.latest(world.project, ref).missing
    assert item["kind"] == readiness.MANUAL_UNACCEPTED and item["who"] == contract.REQUESTER
    assert _column(world, ref) == "backlog"

    accepted = queued(world, "Print the receipt", ("The printed receipt fits one page.",),
                      front='---\nmanual_verify_accepted_by: "requester-3"\n---\n')
    assert door(world, accepted).ok


def test_what_the_rehearsal_notices_below_the_bar_rides_with_the_plan_as_a_note(world):
    """MEASURED: five delivered cards were refused for a true observation — a part of a criterion
    another card builds, a field the card has to add first. The builder delivered every one. Such
    an observation is a `notes` line of the step: handed to the builder, holding nothing."""
    left = "The link from the customer list is left to the card that builds that list."
    world.model.answer = answer(step(notes=left))
    ref = queued(world)

    out = door(world, ref)

    assert out.ok
    assert f"note: {left}" in ready.plan_for(world.project, _tracker(world).get_ticket(ref))


def test_the_criteria_are_numbered_for_the_rehearsal_as_the_platform_counts_them(world):
    """MEASURED: a criterion with three sub-bullets was one criterion to the rehearsal and four to
    the parser; "criterion 5" meant different things on each side, and the card was refused for
    three criteria "nobody planned". The brief numbers them as the platform counts them."""
    nested = ("The list fields offer exactly these values:\n"
              "  - Kind: new, renewal.\n  - Region: north, south.")
    world.model.answer = answer(step(1), step(2), step(3), step(4))
    ref = queued(world, criteria=(ROUNDING, nested))
    counted = len(_tracker(world).get_ticket(ref).acceptance_criteria)
    assert counted == 4, "the parser reads an indented bullet as a criterion of its own"

    out = door(world, ref)

    [prompt] = world.model.prompts
    assert "Acceptance criteria (numbered as the platform counts them)" in prompt
    for n, text in ((1, ROUNDING), (2, "The list fields offer exactly these values:"),
                    (3, "Kind: new, renewal."), (4, "Region: north, south.")):
        assert f"{n}. {text}" in prompt
    assert out.ok, out.said

    # …BY EVERY HARNESS THAT WORDS ITS OWN BRIEF: the one builder the native harnesses render
    # numbers them for the rehearsal too, and for no other pass
    from beeverforge.adapters.agent.base import AgentContext, ticket_brief

    card = _tracker(world).get_ticket(ref)
    numbered = ticket_brief(AgentContext(ticket=card, number_the_criteria=True))
    assert "### Acceptance criteria (numbered as the platform counts them)" in numbered
    assert f"1. {ROUNDING}" in numbered and "4. Region: north, south." in numbered
    as_the_card_lists_them = ticket_brief(AgentContext(ticket=card))
    assert "numbered as the platform counts them" not in as_the_card_lists_them
    assert f"1. {ROUNDING}" not in as_the_card_lists_them


def test_what_a_pattern_suspects_of_a_hand_written_card_is_put_to_the_rehearsal(world):
    """A screen word with no browser gate, a phrase that reads like a pointer to material: at a
    start door each sends the card to the rehearsal, and neither refuses it before a model is
    asked. The rehearsal, with the trees open, answers — and a need it names is a refusal."""
    layout = queued(world, "Close the totals dialog",
                    ("The totals dialog shows a Close button.",))
    assert door(world, layout).ok and len(world.model.prompts) == 1

    world.model.answer = answer(missing=[{
        "criterion": 1, "needed": "the attached spreadsheet of rates, which no tree holds",
        "looked": ["documents/", "src/"], "who": "requester", "kind": "content"}])
    pointer = queued(world, "Apply the rates", ("Each line uses the attached spreadsheet.",))
    out = door(world, pointer)
    assert len(world.model.prompts) == 2 and not out.ok
    assert "the attached spreadsheet of rates" in out.said


# ── a criterion's kind is the card's: decided before it runs, taken as given by the door ───────

RECORD = "`docs/decisions/0001-rounding.md` says totals are rounded half up, and why."


def test_a_criterion_that_is_a_reading_is_taken_as_given_whatever_check_the_plan_words():
    """A CRITERION DECLARED A READING — by its writer, or by the start check for a document card —
    IS PROVEN BY READING WHAT THE CARD DELIVERS. The plan's own check for it is not asked to be
    executable, is never "a person must verify" and never missing: the same class as `read:`. The
    kinds are read through the one rule (`readiness.kinds_of`, `contracts/criteria.py`), and the
    plan handed to the builder says the card's kind, not a check it would have to invent."""
    from beeverforge.contracts import criteria
    from beeverforge.contracts.ticket import AcceptanceCriterion, Ticket
    from beeverforge.product import contract, readiness
    from beeverforge.runtime import rehearsal

    tree = {"src", "src/app.py", "docs"}
    reach = contract.Reach(code=lambda p: p in tree, code_commit="c0ffee", gates=("test: x",))

    def verified(card, *checks):
        plan = rehearsal.parse({"plan": [
            {"criterion": n, "creates": ["docs/decisions/0001-rounding.md"], "check": check}
            for n, check in enumerate(checks, start=1)]})
        return rehearsal.verify(plan, card, reach)

    declared = Ticket(id="#9", title="Round the totals", objective="o", repo="r",
                      acceptance_criteria=[
                          AcceptanceCriterion(text="The record says why.", verified_by="reading"),
                          AcceptanceCriterion(text="A total of 10.005 is 10.01.",
                                              verified_by="check")])
    for worded in ("manual-verify", "the architect reads it", "", "new test: tests/test_adr.py"):
        got = verified(declared, worded, "new test: tests/test_rounding.py")
        assert got.ok, (worded, [m.needed for m in got.missing])
        assert got.steps[0].check == "reading", "the plan handed on says the card's kind"
        assert got.steps[1].check == "new test: tests/test_rounding.py"
        assert got.checked["readings"] == 1 and got.checked["checks"] == 1
    held = verified(declared, "reading", "manual-verify")
    assert [m.kind for m in held.missing] == [readiness.MANUAL_UNACCEPTED], (
        "a criterion that is a CHECK is held to the old rule: a person must accept verifying it")

    # …AND FOR A KIND NOBODY DECLARED, the rule the start check writes by: on a card that delivers
    # a document, what says nothing about behaviour is a reading; on a card that delivers code,
    # every undeclared criterion is a check
    a_document = Ticket(id="#10", title="Record the rounding decision", objective="o", repo="r",
                        acceptance_criteria=[AcceptanceCriterion(text=RECORD)])
    assert readiness.kinds_of(a_document, reach.docs_folders) == [criteria.READING]
    assert verified(a_document, "manual-verify").ok
    code_card = Ticket(id="#11", title="Round the totals", objective="o", repo="r",
                       acceptance_criteria=[AcceptanceCriterion(text="A total is rounded.")])
    assert readiness.kinds_of(code_card, reach.docs_folders) == [criteria.CHECK]
    assert not verified(code_card, "manual-verify").ok


def test_the_door_reads_the_card_after_the_start_check_wrote_on_it(world):
    """THE ORDER. The start check writes on a card that runs: what it delivers, what it waits for,
    each criterion's kind — through the card's door, so the card reads differently afterwards. The
    door verifies the plan against the card AS ITS RUN WILL READ IT and records its verdict for
    that text: a verdict for the text before the writes is one the job's own pre-flight would
    refuse as "changed since its door"."""
    world.model.answer = answer(step(changes=[], creates=["docs/decisions/0001-rounding.md"],
                                     check="manual-verify"))
    ref = queued(world, "Record the rounding decision", (RECORD,))

    out = door(world, ref)

    card = _tracker(world).get_ticket(ref)
    assert [c.verified_by for c in card.acceptance_criteria] == ["reading"], (
        "the start check decided the kind and wrote it on the card")
    assert out.ok, out.said
    verdict = ready.latest(world.project, ref)
    assert verdict.ready and verdict.digest == endings.digest(card), (
        "the verdict is for the card as it reads after the writes")
    assert ready.in_the_job("acme", ref).verdict == "fit", "its job finds the card it was told of"
    assert "proven by: reading" in ready.plan_for(world.project, card)
    assert door(world, ref).ok and len(world.model.prompts) == 1, "and it is not judged twice"


def test_the_verdict_digest_is_taken_after_the_sizer_paths_are_written_on_the_card(world):
    """THE AREAS WRITE IS BEFORE THE DIGEST. `_record_the_areas` writes the sizer's paths into
    the card's front matter, which is part of `endings.digest`; the verdict keeps those paths and
    is recorded for the card as it reads after that write, or the hold would never match them
    (review Q1 of #1304)."""
    from beeverforge import areas

    world.model.answer = answer(step())
    ref = queued(world)
    before = endings.digest(_tracker(world).get_ticket(ref))

    assert door(world, ref).ok

    written = _tracker(world).get_ticket(ref)
    assert areas.record_of(written.raw) == (["src"], "sizer")
    verdict = ready.latest(world.project, ref)
    assert verdict.touches == ("src/invoices",)
    assert verdict.digest == endings.digest(written)
    assert verdict.digest != before


def test_a_verdict_is_recorded_with_what_the_run_is_handed_after_the_start_checks_writes(world):
    """What a person said on the card is read again after the start check wrote on it, through the
    function the run reads it through — and the verdict is recorded with THAT. Whatever that
    function answers once the card carries the platform's own writes, the door and the run read
    one answer, and the next door finds its verdict: it does not pay for a second rehearsal of a
    card nobody touched."""
    world.model.answer = answer(step(changes=[], creates=["docs/decisions/0001-rounding.md"],
                                     check="manual-verify"))
    ref = queued(world, "Record the rounding decision", (RECORD,))
    _tracker(world).say(f"#{ref}", "Use the half-up rule the finance team wrote down.",
                        author=ASKER)

    assert door(world, ref).ok and len(world.model.prompts) == 1

    handed_now = endings.instruction_for(world.project, ref, tracker=_tracker(world))
    assert ready.latest(world.project, ref).instruction == ready.spoken(handed_now)
    assert door(world, ref).ok and len(world.model.prompts) == 1, "the same card: not judged again"


def test_the_rehearsal_is_told_where_a_card_that_delivers_documents_writes_them(world):
    """A CARD THAT DELIVERS DOCUMENTS INTO THE PRODUCT'S CONTEXT REPOSITORY is told where its
    builder writes them (the outbox of its workspace). The start check says what the card delivers
    BEFORE the rehearsal is paid for, and the rehearsal is handed the builder's own section: a
    plan that put the record in the code repository would be handed to a builder whose brief says
    to change nothing there."""
    from beeverforge.product.delivery import OUTBOX

    _commit(world.docs, "design-records/0001-totals.md", "# 1. Totals\n\nAccepted.\n",
            "the product keeps its design records in its documents")
    record = f"{OUTBOX}/design-records/0002-rounding.md"
    world.model.answer = answer(step(changes=[], creates=[record], check="manual-verify"))
    ref = queued(world, "Write the design record for the rounding of totals",
                 ("The record says totals are rounded half up, and why.",))

    out = door(world, ref)

    card = _tracker(world).get_ticket(ref)
    assert card.delivers == "documents", "said on the card by the start check, before it starts"
    [prompt] = world.model.prompts
    assert "This card delivers documents into the product's context repository" in prompt
    assert f"{OUTBOX}/design-records/" in prompt
    assert out.ok, out.said
    assert [c.verified_by for c in card.acceptance_criteria] == ["reading"]
    assert ready.latest(world.project, ref).digest == endings.digest(card)
    assert ready.in_the_job("acme", ref).verdict == "fit"


def test_a_card_born_ready_that_delivers_documents_is_verified_as_it_reads_after_the_write(world):
    """A card whose contract is complete starts with no model asked — and what it delivers is
    still said on it first. Its verdict is for the card with that written."""
    _commit(world.docs, "design-records/0001-totals.md", "# 1. Totals\n\nAccepted.\n",
            "the product keeps its design records in its documents")
    front = ('---\ndepends_on: []\ndepends_on_decided_by: "tech-lead"\n'
             'proves_with: ["reading"]\nneeds: [[]]\n---\n')
    ref = queued(world, "Write the design record for the rounding of totals",
                 ("The record says totals are rounded half up, and why.",), front=front)

    out = door(world, ref)

    card = _tracker(world).get_ticket(ref)
    assert out.ok and out.kind == ready.CONTRACT and world.model.prompts == [], "born ready"
    assert card.delivers == "documents"
    assert ready.latest(world.project, ref).digest == endings.digest(card)
    assert ready.in_the_job("acme", ref).verdict == "fit"


def test_a_card_somebody_changed_while_it_was_checked_keeps_the_verdict_of_the_text_judged(
        world, monkeypatch):
    """The platform's own writes leave every criterion's text as it was. A card whose criteria
    read differently after them was changed by a person while the rehearsal ran: the plan was
    made for the text that was judged, and the verdict is recorded for THAT text — the job then
    finds a card that changed since its door and ends without a pass, and the next door judges
    the new text. Verified against the new text, the card would be held for "a criterion nobody
    planned", by a verdict that sticks."""
    from beeverforge.product import criterion_kinds

    def somebody_edits_meanwhile(project, card, *, tracker, folders=None, manifest=None):
        body = tracker.get_ticket(card).raw
        tracker.update_body(card, body.replace("## Source", "- And taxes are rounded too.\n\n"
                                                             "## Source"))
        return []

    monkeypatch.setattr(criterion_kinds, "written_on_the_card", somebody_edits_meanwhile)
    ref = queued(world)

    out = door(world, ref)

    assert out.ok, "the text that was judged is verified"
    card = _tracker(world).get_ticket(ref)
    assert len(card.acceptance_criteria) == 2, "the card reads differently now"
    assert ready.latest(world.project, ref).digest != endings.digest(card)
    assert ready.in_the_job("acme", ref).verdict == "unverified", "its job ends without a pass"


# ── the builder's reach has one more part: what a person said since the card last ended ────────

SAID = "Round half up, to two decimals, exactly as `src/invoices/totals.py` already rounds taxes."


def test_what_a_person_said_since_the_cards_last_ending_reaches_the_rehearsal_as_the_builder(
        world, monkeypatch):
    """THE BUILDER IS HANDED WHAT LIFTED THE CARD'S HOLD — what a person said on the card since its
    last run ended without delivering, in its brief. A rehearsal that is not handed the same calls
    missing what the builder will read: the door would be stricter than the builder on exactly the
    card a person has just answered. So the door reads it through the one function the run reads
    it through, the rehearsal's brief carries it, and A VERDICT TAKEN BEFORE THE PERSON SPOKE IS
    NOT REUSED — what the run is handed changed, though the card's text and the trees did not."""
    from beeverforge.runtime import endings as the_endings

    asked_of: list[str] = []
    read = the_endings.instruction_for
    monkeypatch.setattr(the_endings, "instruction_for",
                        lambda project, card, *, tracker: asked_of.append(str(card)) or read(
                            project, card, tracker=tracker))
    world.model.answer = answer(missing=[{
        "criterion": 1, "needed": "which way a half is rounded, which no tree says",
        "looked": ["requirements/", "src/invoices"], "who": "requester", "kind": "content"}])
    ref = queued(world)

    assert not door(world, ref).ok and len(world.model.prompts) == 1
    assert "Said on this card" not in world.model.prompts[0].partition("# Ticket")[2], (
        "nobody said anything")
    assert not door(world, ref).ok and len(world.model.prompts) == 1, (
        "the same text, the same trees, nothing said: the verdict stands and no model is asked")

    # A PERSON ANSWERS ON THE CARD, and it is queued again: its text and the trees did not move
    _tracker(world).say(ref, SAID, author=ASKER)
    _board(world).set_column(issue=f"#{ref}", issue_url="", name="TO-DO")
    world.model.answer = answer(step())

    out = door(world, ref)

    assert len(world.model.prompts) == 2, "rehearsed again: what its run is handed changed"
    again = world.model.prompts[1]
    assert "Said on this card since its last run, by people who may instruct it" in again and SAID in again
    assert ASKER in again, "who said it, as the builder's brief says it"
    assert out.ok, out.said
    assert ref in " ".join(asked_of), "read through the function the builder's run reads it through"
    assert [c["body"] for c in read(world.project, ref, tracker=_tracker(world))] == [SAID]

    # …AND A VERDICT TAKEN WITH WHAT WAS SAID HOLDS WHILE NOTHING MORE IS SAID
    assert door(world, ref).ok and len(world.model.prompts) == 2, "not rehearsed a third time"
    verdict = ready.latest(world.project, ref)
    assert verdict.instruction == ready.spoken(read(world.project, ref, tracker=_tracker(world)))
    assert verdict.instruction and ready.spoken([]) == ""


def test_a_card_still_not_ready_after_a_person_spoke_is_not_rehearsed_at_every_door(world):
    """What was said did not supply what the card lacks: the card is refused again, and the next
    door reads that refusal and asks no model — until somebody says something more. (The refusal
    is itself an ending: what was said before it is not handed to the next run, nor to its
    rehearsal — the two read one answer.)"""
    need = {"criterion": 1, "needed": "which way a half is rounded, which no tree says",
            "looked": ["requirements/"], "who": "requester", "kind": "content"}
    world.model.answer = answer(missing=[need])
    ref = queued(world)
    assert not door(world, ref).ok

    _tracker(world).say(ref, "Please start this one today.", author=ASKER)
    assert not door(world, ref).ok and len(world.model.prompts) == 2
    assert not door(world, ref).ok and len(world.model.prompts) == 2, "said, read, still not ready"

    _tracker(world).say(ref, SAID, author=ASKER)
    world.model.answer = answer(step())
    assert door(world, ref).ok and len(world.model.prompts) == 3
    assert SAID in world.model.prompts[2]
    assert "Please start this one today." in world.model.prompts[1]


def test_a_verdict_holds_for_what_was_said_as_for_the_text_and_the_trees():
    """Pure: the verdict's own rule. A verdict recorded before this was a field (no instruction)
    holds for a card nobody spoke on, as it did."""
    taken = ready.Verdict(card="#1", digest="d", ready=False, code_commit="c", context_commit="x",
                          instruction=ready.spoken([{"author": "ana", "created_at": "t1",
                                                     "body": "do it this way"}]))
    assert taken.valid_for("d", "c", "x", taken.instruction)
    assert not taken.valid_for("d", "c", "x", ""), "taken with an instruction nobody gives now"
    assert not taken.valid_for("d", "c", "x", ready.spoken([{"author": "ana", "created_at": "t2",
                                                              "body": "and also that"}]))
    older = ready.Verdict.from_extra({"card": "#1", "digest": "d", "ready": True,
                                      "code_commit": "c", "context_commit": "x"})
    assert older.instruction == "" and older.valid_for("d", "c", "x") and older.valid_for(
        "d", "c", "x", "")
    assert ready.Verdict.from_extra(taken.as_extra()).instruction == taken.instruction
    assert ready.spoken([{"author": "ana", "created_at": "t1", "body": "a"}]) != ready.spoken(
        [{"author": "ana", "created_at": "t1", "body": "b"}])


def test_every_harness_that_words_the_rehearsals_brief_carries_what_was_said(world):
    """The one brief the native harnesses render carries the section for the rehearsal as for the
    builder, beside the numbered criteria; and the role is told which comments are in reach."""
    from beeverforge.adapters.agent.base import AgentContext, CardComment, ticket_brief
    from beeverforge.adapters.agent.roles import role_prompt

    card = _tracker(world).get_ticket(queued(world))
    brief = ticket_brief(AgentContext(
        ticket=card, number_the_criteria=True,
        said_since=[CardComment(author=ASKER, at="2026-01-05T10:00:00+00:00", text=SAID,
                                standing="requester")]))
    assert "### Acceptance criteria (numbered as the platform counts them)" in brief
    assert "Said on this card since its last run, by people who may instruct it" in brief and SAID in brief

    role = " ".join(role_prompt("sizer").split())
    assert "Said on this card since its last run, by people who may instruct it" in role, (
        "the role names the one part of the thread that is in the builder's reach")
    assert "No other comment of the card is in the builder's reach" in role


# ── one call: the sizing, the waits question and the plan ───────────────────────────────────────

def test_one_model_call_carries_the_sizing_the_waits_question_and_the_plan(world):
    other = queued(world, "Store the customer of each invoice", ("Each invoice keeps its "
                                                                  "customer.",))
    _board(world).set_column(issue=f"#{other}", issue_url="", name="Backlog")
    world.model.answer = answer(step(), waits=[{"card": f"#{other}", "waits": False,
                                                "because": f"see #{other} for the customer"}])
    ref = queued(world, criteria=(f"{ROUNDING} (see #{other} for the customer)",))

    out = door(world, ref)

    assert out.ok
    [prompt] = world.model.prompts
    assert "Cards this card names" in prompt and f"#{other}" in prompt
    assert '"plan"' in prompt and '"verdict"' in prompt and "INVEST" in prompt
    ticket = _tracker(world).get_ticket(ref)
    assert ticket.waits_decided is not None and ticket.depends_on == []
    assert ready.latest(world.project, ref).digest == endings.digest(ticket), (
        "the verdict is for the text the decision was written into")


def test_the_rehearsal_sees_the_builders_reach_and_nothing_else_of_the_cards_thread(world):
    """What the builder will have — the product's documents lent read only, the requirement's
    text, and what PEOPLE said on the card since it last ran, which its run is handed as its
    instruction (a card that never ran is handed all of it) — and nothing it will not: what the
    platform itself wrote in the thread is not in its reach."""
    ref = queued(world)
    _tracker(world).say(f"#{ref}", "The rounding was agreed on a call: use the bankers' rule.",
                        author=ASKER)
    _tracker(world).comment(f"#{ref}", "the factory noted the lane was busy at noon")

    door(world, ref)

    [prompt] = world.model.prompts
    assert "The product's documents" in prompt and "READ ONLY" in prompt
    assert "A total is rounded to two decimals" in prompt, "the requirement's text travels"
    handed = endings.instruction_for(world.project, ref, tracker=_tracker(world))
    assert [c["body"] for c in handed] == [
        "The rounding was agreed on a call: use the bankers' rule."], "what its run is handed"
    assert "bankers' rule" in prompt, "what the builder is handed, the rehearsal is"
    assert "the lane was busy at noon" not in prompt, "the platform's own words are not"


def test_a_rehearsal_is_lent_the_documents_and_is_not_recorded_as_a_run_that_was(world):
    """WHAT EACH RUN WAS LENT, AND WHEN, is kept for the product owner role to answer from ("that
    run started before the document was filed"). A rehearsal reads the same documents and is no
    run: a card the door refused had no run at all, and its record must not say one was lent
    anything."""
    from beeverforge.runtime import product_material

    lent: list[bool] = []
    real = product_material.lend
    world.model.answer = answer(missing=[{
        "criterion": 1, "needed": "which way a half is rounded, which no tree says",
        "looked": ["requirements/"], "who": "requester", "kind": "content"}])
    ref = queued(world)
    import pytest as _pytest

    with _pytest.MonkeyPatch.context() as patch:
        patch.setattr(product_material, "lend", lambda project, ticket, **kw: lent.append(
            True) or real(project, ticket, **kw))
        assert not door(world, ref).ok

    assert lent == [True], "the rehearsal was lent the product's documents"
    assert product_material.last_lent(world.project, ref) is None, "and no run was"
    material = real(world.project, _tracker(world).get_ticket(ref))
    product_material.give_back(material)
    assert product_material.last_lent(world.project, ref)["commit"] == material.commit, (
        "a run's own lending is recorded, as before")


def test_the_one_call_has_a_small_fixed_budget_never_the_executors():
    from beeverforge.adapters.agent.claude_code import REHEARSAL_MAX_TURNS, ClaudeCodeAdapter

    adapter = ClaudeCodeAdapter(max_turns=200)

    def turns(phase: str) -> str:
        said = adapter._cli("p", harness="/usr/bin/claude", tools=["Read"], model=None,
                            phase=phase)
        return said.split("--max-turns", 1)[1].split()[0]

    assert turns("size") == str(REHEARSAL_MAX_TURNS) and REHEARSAL_MAX_TURNS < 200
    assert turns("execute") == "200", "the executor keeps its own"


# ── an unchanged card is not rehearsed again; a changed one, or moved commits, are ──────────────

def test_an_unchanged_card_with_a_valid_verdict_is_not_rehearsed_again(world):
    ref = queued(world)

    assert door(world, ref).ok and door(world, ref).ok
    assert len(world.model.prompts) == 1


def test_a_card_whose_text_changed_is_rehearsed_again(world):
    ref = queued(world)
    door(world, ref)
    ticket = _tracker(world).get_ticket(ref)
    _tracker(world).update_body(f"#{ref}", ticket.raw.replace("10.01", "10.01 exactly"))

    door(world, ref)

    assert len(world.model.prompts) == 2


def test_a_card_whose_validated_commits_moved_is_rehearsed_again(world):
    ref = queued(world)
    door(world, ref)
    _commit(world.code, "src/invoices/currency.py", "CODE = 'EUR'\n", "a currency")

    door(world, ref)

    assert len(world.model.prompts) == 2
    assert ready.latest(world.project, ref).code_commit == _git(world.code, "rev-parse", "HEAD")


def test_a_card_born_ready_starts_with_no_model_call(world):
    front = ('---\ndepends_on: []\ndepends_on_decided_by: "tech-lead"\n'
             'proves_with: ["new test: tests/test_per_customer.py"]\n'
             'needs: [["requirement:Rules", "code:src/invoices/totals.py"]]\n---\n')
    ref = queued(world, "Show the totals per customer", ("The totals are grouped by customer.",),
                 front=front)

    out = door(world, ref)

    assert out.ok and world.model.prompts == []
    assert ready.latest(world.project, ref).kind == ready.CONTRACT


def test_a_refusal_fixed_elsewhere_lifts_by_itself_when_the_validated_commits_move(world):
    """The card names a gate the project lacks (`gate:e2e`): refused, back in the backlog awaiting
    refinement, held unchanged. A person adds the gate to the manifest — the card's text never
    changed, nobody comments, nobody forces — and it starts."""
    layout = "The two panels are aligned side by side on the screen."
    ref = queued(world, "Align the totals panels", (layout,),
                 front='---\nproves_with: ["gate:e2e"]\n---\n')
    assert not door(world, ref).ok and world.model.prompts == [], "the contract refused it"
    _board(world).set_column(issue=f"#{ref}", issue_url="", name="TO-DO")
    ticket = _tracker(world).get_ticket(ref)
    assert endings.held_for(world.project, ticket, tracker=_tracker(world)) is not None

    _commit(world.code, ".beeverforge/project.yaml",
            (FIXTURE / "code" / ".beeverforge" / "project.yaml").read_text()
            + "  e2e: npx playwright test\n", "a browser gate")

    assert endings.held_for(world.project, ticket, tracker=_tracker(world)) is None
    assert door(world, ref).ok


# ── routed by cause: three causes, three owners, nothing parked ────────────────────────────────

def test_the_cards_content_goes_to_the_product_owner_with_a_proposed_wording(world):
    world.model.answer = answer(missing=[{
        "criterion": 1, "needed": "the rounding table the finance team uses",
        "looked": ["requirements/", "documents/", "src/invoices"], "who": "requester",
        "kind": "content",
        "proposed": "A total is rounded as `context:documents/rounding-table.md` says."}])
    ref = queued(world)

    assert not door(world, ref).ok

    assert _column(world, ref) == "backlog"
    assert endings.awaiting_refinement(history(world, ref)) is not None
    [(card, reason, how)] = world.asked
    assert card == f"#{ref}" and "the rounding table the finance team uses" in reason
    assert "context:documents/rounding-table.md" in how["proposed"], "a proposed wording"
    assert how["found_by"] == endings.START_CHECK
    assert world.told == [], "the operators own nothing here"


def test_the_proposed_wording_seeds_the_conversation_and_a_plain_yes_writes_it(monkeypatch):
    """The product owner's needs-action conversation carries the proposed correction as its last
    line; a plain yes gives THAT wording as the answer written on the card through its door — and
    an answer in the person's own words is theirs."""
    from beeverforge.product import action_sessions, shared
    from beeverforge.runtime.temporal import asks

    proposal = "Each line is taxed at the rate `context:documents/rates.md` gives its region."
    said: list[str] = []
    kept: dict = {}

    def ensure(product, key, *, name, by, about, at=""):
        kept.update(about)
        return SimpleNamespace(key=key, about=about), False

    monkeypatch.setattr(shared, "ensure_action", ensure)
    monkeypatch.setattr(action_sessions, "find", lambda *a, **k: None)
    monkeypatch.setattr(action_sessions, "_record",
                        lambda project, thread, role, text, **kw: said.append(text))
    project = SimpleNamespace(name="acme", language="en", product=None)
    ticket = SimpleNamespace(id="#21", title="Apply the regional tax rates", raw="")

    action_sessions.open_session(project, ticket=ticket, to_person=["Which rates?"],
                                 group="gate", requester="ana", proposed=proposal)

    assert kept["proposed"] == proposal and proposal in said[-1] and "Say yes" in said[-1]

    item = SimpleNamespace(key="t1", about={**kept, "settled_at": ""})
    written: list[str] = []
    monkeypatch.setattr(action_sessions, "session_of", lambda project, thread: item)
    monkeypatch.setattr(asks, "apply_the_answer_on_the_card",
                        lambda project, tracker, card, **kw: written.append(kw["answer"])
                        or asks.Applied(recorded=True))
    monkeypatch.setattr(action_sessions, "_settle", lambda *a, **k: True)
    module = SimpleNamespace(_tracker=lambda: None)

    assert action_sessions.give_answer(project, module, {"thread": "t1", "text": "Yes."},
                                       by="ana").ok
    action_sessions.give_answer(project, module, {"thread": "t1", "text": "sim"}, by="ana")
    action_sessions.give_answer(project, module, {"thread": "t1",
                                                  "text": "No: use the rates of 2025."}, by="ana")
    assert written == [proposal, proposal, "No: use the rates of 2025."]


def test_a_capability_the_factory_lacks_goes_to_the_operators_and_the_requester_is_told(world):
    world.model.answer = answer(missing=[{
        "criterion": 1, "needed": "a spreadsheet engine in the box to render the sheet",
        "looked": ["the box's tools"], "who": "operators", "kind": "capability"}])
    ref = queued(world)

    assert not door(world, ref).ok

    assert _column(world, ref) == "backlog", "it holds no queue"
    assert endings.awaiting_refinement(history(world, ref)) is None, "never the PO's to refine"
    assert world.asked == []
    [operators] = world.told
    assert f"#{ref}" in operators and "spreadsheet engine" in operators
    [said] = [c for c in comments(world, ref) if "cannot do this card yet" in c]
    assert "not a problem with the card" in said and "spreadsheet engine" in said
    assert ready.latest(world.project, ref).cause == refinement.PLATFORM_CAPABILITY


def test_a_true_wait_becomes_a_decision_of_what_the_card_waits_for(world):
    other = queued(world, "Store the customer of each invoice", ("Each invoice keeps its "
                                                                  "customer.",))
    _board(world).set_column(issue=f"#{other}", issue_url="", name="Backlog")
    world.model.answer = answer(missing=[{
        "criterion": 1, "needed": "the customer of each invoice, which that card stores",
        "looked": ["src/invoices"], "who": "tech-lead", "kind": "wait", "card": f"#{other}"}])
    ref = queued(world)

    assert not door(world, ref).ok

    ticket = _tracker(world).get_ticket(ref)
    assert ticket.depends_on == [f"#{other}"] and ticket.waits_decided.by == "tech-lead"
    assert _column(world, ref) == "todo", "it waits in its queue, held by its prerequisite"
    assert world.asked == [] and world.told == []


def test_the_card_that_needs_the_page_waits_for_the_page_card_and_then_starts_by_itself(
        world, monkeypatch):
    """A requirement broken into an API card, a page card and a third card that needs the page."""
    from beeverforge import box_prove
    from beeverforge.lifecycle import CardEvent, transition
    from beeverforge.runtime.temporal import activities as acts

    class Engine:
        async def list_workflows(self, query):
            for running in ():
                yield running

    async def free():
        return 5

    def scan() -> list[str]:
        return asyncio.run(acts.scan_todo(ScanInput(
            project="acme", board_owner="", board_number="",
            pickup_status=_board(world).pickup_column())))

    monkeypatch.setattr(acts, "engine_client", lambda: Engine())
    monkeypatch.setattr(acts, "_floor_free", free)
    monkeypatch.setattr(box_prove, "gate_reason", lambda *a, **k: None)
    api = queued(world, "Serve the invoice totals", ("The API answers the total.",))
    page = queued(world, "Show the invoice page", ("The page lists the invoices.",))
    for other in (api, page):
        _board(world).set_column(issue=f"#{other}", issue_url="", name="Backlog")
    world.model.answer = answer(missing=[{
        "criterion": 1, "needed": "the invoice page, which that card builds",
        "looked": ["src/invoices"], "who": "tech-lead", "kind": "wait", "card": f"#{page}"}])
    ref = queued(world, "Show the total on the invoice page")

    # the pickup, as the poller runs it: the scan, then each card's door before a job exists
    assert scan() == [ref] and not door(world, ref).ok
    assert _tracker(world).get_ticket(ref).depends_on == [f"#{page}"]
    assert any(f"#{page}" in said for said in comments(world, ref)), "the reason names the card"

    world.model.answer = answer(step())
    assert scan() == [], "not before the page card is delivered"

    moved = transition(world.project, page, CardEvent.DELIVERED, by="the workflow", facts={
        "note": "done", "deploy": {"status": "success", "run_sha": "a" * 40,
                                   "merge_sha": "b" * 40}},
        tracker=_tracker(world), board=_board(world))
    assert not moved.refused, moved.refused
    assert scan() == [ref] and door(world, ref).ok


def test_no_card_is_put_in_needs_action_before_a_job_exists(world):
    """A card the rehearsal cannot size is the card's content: the product owner takes it, and the
    card waits in the backlog — never in the column of the parked jobs."""
    world.model.answer = {**answer(), "verdict": "unclear",
                          "questions": ["Which currency does the total use?"]}
    ref = queued(world)

    out = door(world, ref)

    assert not out.ok and _column(world, ref) == "backlog"
    assert "Which currency does the total use?" in world.asked[0][1]
    assert not [r for r in history(world, ref).rows if r.event in ("parked", "question_asked")]


def test_a_split_at_the_door_takes_no_lane(world, monkeypatch):
    from beeverforge.runtime.temporal import activities as acts

    split: list = []
    monkeypatch.setattr(acts, "_do_split", lambda inp: split.append(inp) or "split into two")
    world.model.answer = answer(step(), verdict="split", children=[
        {"title": "a", "objective": "o", "criteria": ["c"]},
        {"title": "b", "objective": "o2", "criteria": ["c2"]}])
    ref = queued(world)

    out = door(world, ref)

    assert not out.ok and out.split and [s.issue for s in split] == [ref]


def test_a_card_closed_while_it_was_judged_too_large_is_not_split(world, monkeypatch):
    from beeverforge.runtime.temporal import activities as acts

    split: list = []
    monkeypatch.setattr(acts, "_do_split", lambda inp: split.append(inp) or "split into two")
    ref = queued(world)
    monkeypatch.setattr(acts, "_do_preflight", lambda inp: _tracker(world).close_ticket(
        f"#{ref}", "Not wanted any more.", delivered=False) or acts.PreflightVerdict(
            verdict="split", children=[{"title": "a"}, {"title": "b"}]))

    out = door(world, ref)

    assert not out.ok and not out.split and "is closed" in out.said and split == []


def test_a_card_an_admin_started_as_it_is_is_not_refused_again_by_the_next_door(world):
    """FORCED IS FORCED: the admin was answered "started as it is", and the start then runs in
    another process that asks the door again. That door refused the same text again when a
    person had commented since the refusal (the forced verdict carried no word of it) or when
    the first door had not been able to run (it carried no commits) — after the answer said it
    had started. The same text is let by; a changed text is judged again."""
    world.model.answer = answer(step(changes=[NOT_THERE]))
    ref = not_ready(world)
    assert not door(world, ref).ok
    _tracker(world).say(f"#{ref}", "Start it anyway: the module arrives with this card.",
                        author=ASKER)
    asked = len(world.model.prompts)

    ready.force(world.project, ref, by="po-admin-7",
                digest=endings.digest(_tracker(world).get_ticket(ref)))

    assert door(world, ref).ok and len(world.model.prompts) == asked, "let by, and not asked again"
    assert ready.in_the_job("acme", ref).verdict == "fit"

    never_judged = queued(world, "Round the tax line to two decimals")
    world.model.down = "the model is not answering"
    assert door(world, never_judged).could_not_run
    ready.force(world.project, never_judged, by="po-admin-7",
                digest=endings.digest(_tracker(world).get_ticket(never_judged)))
    assert door(world, never_judged).ok, "forced over a door that could not run"

    world.model.down = ""
    asked = len(world.model.prompts)
    body = _tracker(world).get_ticket(ref).raw
    _tracker(world).update_body(ref, body + "\n- And the footer is rounded too.\n")
    assert not door(world, ref).ok and len(world.model.prompts) == asked + 1, (
        "a changed text is another card: judged again")


def _from_the_command_line(w, monkeypatch, *argv):
    """`python -m beeverforge.runtime.temporal.starter <argv>` — its real `main`, against an
    engine that records what was started. Returns `(started workflow ids, the exit sentence)`."""
    import sys

    from beeverforge.contracts.run import JobState, RunResult
    from beeverforge.runtime.temporal import starter

    started: list[str] = []

    class _Engine:
        def list_workflows(self, query):
            async def nothing_running():
                return
                yield  # an async generator with nothing in it

            return nothing_running()

        async def start_workflow(self, run, params, *, id, task_queue, **_kw):  # noqa: A002
            started.append(id)

            async def result():
                return RunResult(ticket_id=params.issue, state=JobState.PR_OPEN)

            return SimpleNamespace(result_run_id="run-1", result=result)

    async def connect():
        return _Engine()

    monkeypatch.setattr(starter, "connect_at_birth", connect)
    # this engine lists nothing, so the place of a card started a moment ago is not kept either
    monkeypatch.setattr("beeverforge.runtime.lane_places.GIVEN_FOR", 0.0)
    monkeypatch.setattr(starter, "resolve_box_image", lambda project, sandbox: "")
    monkeypatch.setattr(sys, "argv", ["starter", w.project.name, *argv, "--sandbox", "worktree"])
    try:
        asyncio.run(starter.main())
    except SystemExit as exc:
        return started, str(exc)
    return started, ""


def test_a_start_from_the_command_line_asks_the_door_and_force_starts_it_as_it_is(
        world, monkeypatch, capsys):
    """THE FOURTH START DOOR: a shell on the host. A card the door does not verify is not started
    and the shell is told why and how to force it; `--force` starts it as it is, recorded as
    forced; a verified card starts."""
    world.model.answer = answer(step(changes=[NOT_THERE]))
    ref = not_ready(world)

    started, said = _from_the_command_line(world, monkeypatch, ref)
    assert started == [] and NOT_THERE in said and "Pass --force to start it as it is." in said

    started, said = _from_the_command_line(world, monkeypatch, ref, "--force")
    assert started == [f"beeverforge-acme-{ref}"] and said == ""
    forced = ready.latest(world.project, ref)
    assert forced.kind == ready.FORCED and forced.by == "the command line" and forced.over

    world.model.answer = answer(step())
    verified = queued(world)
    started, said = _from_the_command_line(world, monkeypatch, verified)
    assert started == [f"beeverforge-acme-{verified}"] and said == ""
    assert ready.latest(world.project, verified).kind == ready.REHEARSED


def test_a_card_split_from_the_command_line_is_not_started_even_when_forced(world, monkeypatch):
    """A card split at the door has nothing left to start: `--force` does not start the parent."""
    world.model.answer = answer(step(), verdict="split", children=TWO_CARDS)
    ref = queued(world)

    started, said = _from_the_command_line(world, monkeypatch, ref, "--force")

    assert started == [] and f"#{ref} is not started" in said and "--force" not in said


TWO_CARDS = [{"title": "Round the totals", "objective": "Totals are rounded.",
              "criteria": ["Totals are rounded to two places."]},
             {"title": "Round the tax line", "objective": "The tax line is rounded.",
              "criteria": ["The tax line is rounded to two places."]}]


def test_a_card_too_large_is_split_at_the_door_by_the_real_split(world):
    """THE SPLIT ITSELF, not a stand-in: the children are filed, the parent is closed as split,
    and nothing takes the lane."""
    world.model.answer = answer(step(), verdict="split", children=TWO_CARDS)
    ref = queued(world)

    out = door(world, ref)

    assert not out.ok and out.split and not out.could_not_run, out
    children = [t for t in _tracker(world).list_tickets() if f"split of #{ref}" in t.title]
    assert len(children) == 2, [t.title for t in _tracker(world).list_tickets()]
    assert [r.event for r in history(world, ref).rows][-1] == "closed"


def test_a_split_refused_at_the_door_holds_the_parent_for_refinement_with_the_reason(world):
    """A PROPOSED SPLIT THE DOOR MAY NOT CARRY OUT (#1198): no child is filed, and the parent is
    held as the card's content — back in the backlog awaiting refinement with the refusal's
    sentence, its product owner asked, and the operators told nothing: it is not a split that
    failed. Before, every door logged SPLIT_AT_THE_DOOR_FAILED and retried it; only after TRIES
    doors were the operators told "split failed" and the card went to be split by hand."""
    world.model.answer = answer(step(), verdict="split", children=[
        {"title": "part 1", "objective": "o",
         "criteria": ["The report is recorded in the PR description."]},
        {"title": "part 2", "objective": "o", "criteria": ["the export works"]}])
    ref = queued(world, "Export the list", ("The export lists every row.",))

    out = door(world, ref)

    assert not out.ok and not out.split and not out.could_not_run, out
    assert "recorded in the PR or card" in out.said
    assert "write the condition as a test CI runs" in out.said
    assert [t for t in _tracker(world).list_tickets() if "auto-split of" in t.title] == []
    assert _tracker(world).get_ticket(ref).state == "open"
    assert _column(world, ref) == "backlog", "the parent is held as the card's content"
    [(card, reason, _how)] = world.asked
    assert card == f"#{ref}" and "recorded in the PR or card" in reason
    assert world.told == [], "not a split that failed: nothing for the operators"


def test_the_card_held_for_a_criterion_no_pass_can_produce_is_put_to_its_product_owner(world):
    """Step 2b's refusal is the card's content, as every start-check refusal is: its product owner
    is asked, and no agent pass is spent. Before, the hold passed `ask=False` and nobody was
    asked."""
    criterion = "The report is recorded in the PR description."
    ref = queued(world, "Export the list", (criterion,))

    out = door(world, ref)

    assert not out.ok and not out.could_not_run, out
    assert "criterion 1 asks for a result recorded in the PR or card" in out.said
    assert f'It reads: "{criterion}"' in out.said
    assert world.model.prompts == [], "no agent pass before the card is held"
    assert _column(world, ref) == "backlog"
    [(card, reason, how)] = world.asked
    assert card == f"#{ref}" and "recorded in the PR or card" in reason
    assert how["found_by"] == endings.START_CHECK


def test_a_split_that_fails_is_tried_again_and_then_is_the_product_owners_to_split_by_hand(
        world, monkeypatch):
    """The card is too large and the split cannot be made (the forge refuses the children). It
    was tried again at every door for ever, each door asking the model and commenting "too
    large", and nobody was told. A FEW DOORS, THEN A PERSON: the operators are told, the card goes
    to its product owner to be split by hand, and the same text is not judged again."""
    from beeverforge.adapters.tracker.local import LocalTracker

    def refuses(self, **kw):
        raise RuntimeError("the forge refused the new card")

    world.model.answer = answer(step(), verdict="split", children=TWO_CARDS)
    ref = queued(world)
    monkeypatch.setattr(LocalTracker, "create_ticket", refuses)

    answers = [door(world, ref) for _ in range(ready.TRIES)]

    assert not any(a.ok or a.split for a in answers)
    assert all(a.could_not_run for a in answers[:-1]) and not answers[-1].could_not_run
    assert "the forge refused the new card" in answers[0].could_not_run
    assert _column(world, ref) == "backlog" and len(world.asked) == 1, "its product owner's"
    assert "Round the totals" in world.asked[0][1] and "Round the tax line" in world.asked[0][1]
    [operators] = world.told
    assert f"#{ref}" in operators and "split" in operators
    asked = len(world.model.prompts)
    assert asked == ready.TRIES

    assert not door(world, ref).ok
    assert len(world.model.prompts) == asked, "the same text is not judged again"


# ── a rehearsal that cannot run: no start, tried again, the operators told ──────────────────────

def test_a_check_that_cannot_run_holds_two_doors_and_the_third_starts_the_card(world, caplog):
    world.model.down = "the model is not answering"
    ref = queued(world)

    with caplog.at_level(logging.WARNING, logger="beeverforge.ready"):
        held = [door(world, ref) for _ in range(ready.TRIES - 1)]
        assert not any(a.ok for a in held) and all(a.could_not_run for a in held)
        assert ready.latest(world.project, ref) is None and not comments(world, ref)[1:]
        started = door(world, ref)

    assert started.ok and started.kind == ready.NOT_REHEARSED and started.could_not_run
    assert len(world.model.prompts) == ready.TRIES, "each door tried again"
    assert ready.latest(world.project, ref).kind == ready.NOT_REHEARSED
    assert ready.in_the_job("acme", ref).verdict == "fit"
    [note] = [c for c in comments(world, ref) if "starts without its check" in c]
    assert started.could_not_run[:60] in note
    [operators] = world.told
    assert f"#{ref}" in operators and f"{ready.TRIES} times" in operators
    said = [r for r in caplog.records if r.getMessage().startswith(ready.COULD_NOT_RUN)]
    assert len(said) == ready.TRIES, "each door says it, by name"


def test_a_door_that_ran_in_between_counts_the_failed_checks_from_one_again(world):
    ref = queued(world)
    world.model.down = "the model is not answering"
    assert not any(door(world, ref).ok for _ in range(ready.TRIES - 1))
    world.model.down = ""
    assert door(world, ref).ok

    world.model.down = "the model is not answering"
    body = _tracker(world).get_ticket(ref).raw
    _tracker(world).update_body(ref, body + "\n- And the footer is rounded too.\n")

    assert not any(door(world, ref).ok for _ in range(ready.TRIES - 1)) and not world.told


def test_a_wait_that_cannot_be_read_still_starts_nothing(world, monkeypatch):
    from beeverforge.runtime import circles

    monkeypatch.setattr(circles, "of_a_card", lambda *a, **kw: (None, "the board did not answer"))
    ref = queued(world)

    answers = [door(world, ref) for _ in range(ready.TRIES + 1)]

    assert not any(a.ok for a in answers) and ready.latest(world.project, ref) is None
    [operators] = world.told
    assert "not started until it can" in operators


def test_a_check_and_a_wait_that_fail_in_turns_still_reach_the_operators(world, monkeypatch):
    from beeverforge.runtime import circles

    unread = {"now": True}
    monkeypatch.setattr(circles, "of_a_card", lambda *a, **kw: (
        None, "the board did not answer" if unread["now"] else ""))
    world.model.down = "the model is not answering"
    ref = queued(world)

    for n in range(2 * ready.TRIES):
        unread["now"] = n % 2 == 0
        assert not door(world, ref).ok, "never three failed checks in a row"

    [operators] = world.told
    assert f"#{ref}" in operators and "not started until it can" in operators


def test_a_card_held_in_a_circle_in_between_needs_three_failed_checks_again(world, monkeypatch):
    from beeverforge.runtime import circles

    circle = {"now": ()}
    monkeypatch.setattr(circles, "of_a_card", lambda *a, **kw: (circle["now"], ""))
    world.model.down = "the model is not answering"
    ref = queued(world)
    assert not any(door(world, ref).ok for _ in range(ready.TRIES - 1))
    circle["now"] = (ref, "77", ref)
    assert door(world, ref).circle

    circle["now"] = ()
    assert not any(door(world, ref).ok for _ in range(ready.TRIES - 1))
    assert door(world, ref).ok


# ── the job reads its verdict and asks no model ─────────────────────────────────────────────────

def test_the_jobs_pre_flight_reads_the_verdict_and_a_card_changed_since_is_not_verified(world):
    ref = queued(world)
    door(world, ref)

    assert ready.in_the_job("acme", ref).verdict == "fit"
    ticket = _tracker(world).get_ticket(ref)
    _tracker(world).update_body(f"#{ref}", ticket.raw + "\nOne more line.\n")

    late = ready.in_the_job("acme", ref)
    assert late.verdict == "unverified" and "not verified before it took the lane" in late.reasons
    assert len(world.model.prompts) == 1, "the job asked no model"


# ── every door asks it ──────────────────────────────────────────────────────────────────────────

@pytest.fixture
def engine(monkeypatch):
    from tests.test_the_action_layer import _AsyncReturns, _FakeTemporalClient

    client = _FakeTemporalClient(running=[])
    monkeypatch.setattr("beeverforge.runtime.temporal.view.connect",
                        lambda: _AsyncReturns(client))
    monkeypatch.setattr("beeverforge.factory.resolve_box_image",
                        lambda *_a, **_kw: "beeverforge-python")
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "container")
    monkeypatch.setenv("BEEVERFORGE_MAX_CONCURRENT_JOBS", "3")
    return client


def _refused_answer() -> dict:
    return answer(step(changes=[NOT_THERE]))


def test_the_manual_scan_starts_a_verified_card_and_not_the_one_before_it(world, engine):
    from beeverforge import actions

    world.model.queue = [_refused_answer(), answer(step())]
    first = not_ready(world)
    second = queued(world, "Show the totals per customer", ("The totals are grouped by "
                                                            "customer.",))

    out = asyncio.run(actions.perform("scan", by=actions.SYSTEM, project="acme"))

    assert out.ok, out.message
    assert [wf for wf, _ in engine.launched] == [f"beeverforge-acme-{second}"]
    assert out.data["not_ready"] == [first] and _column(world, first) == "backlog"
    assert "not verified before the lane" in out.message


def test_a_start_by_name_of_a_card_not_verified_is_refused_and_an_admins_force_is_recorded(
        world, engine, caplog):
    from beeverforge import actions

    world.model.answer = _refused_answer()
    ref = not_ready(world)
    _board(world).set_column(issue=f"#{ref}", issue_url="", name="TO-DO")

    refused = asyncio.run(actions.perform("start", by=actions.SYSTEM, project="acme",
                                          issue=ref, durable=True, sandbox="container"))
    assert refused.code == actions.CONFLICT and engine.launched == []
    assert "src/export/xlsx_writer.py" in refused.message

    _board(world).set_column(issue=f"#{ref}", issue_url="", name="TO-DO")
    admin = actions.Actor(id="cli", via="cli", admin=True)
    with caplog.at_level(logging.WARNING, logger="beeverforge.ready"):
        forced = asyncio.run(actions.perform("start", by=admin, project="acme", issue=ref,
                                             durable=True, sandbox="container", force="yes"))

    assert forced.ok and [wf for wf, _ in engine.launched] == [f"beeverforge-acme-{ref}"]
    assert forced.data["forced_not_ready"] is True
    assert ready.FORCED_NOT_READY in caplog.text
    verdict = ready.latest(world.project, ref)
    assert verdict.kind == ready.FORCED and verdict.over["digest"] == verdict.digest
    assert ready.in_the_job("acme", ref).verdict == "fit", "its job proceeds"


def test_the_ask_to_queue_asks_the_same_door(world):
    from beeverforge.actions.catalog import _LiveWorld

    world.model.answer = _refused_answer()
    ref = not_ready(world)
    live = _LiveWorld(world.project, _tracker(world), _board(world),
                      SimpleNamespace(id="ana", via="panel"))

    refused = live.verdict(_tracker(world).get_ticket(ref))

    assert refused is not None and "src/export/xlsx_writer.py" in refused.reason
    world.model.answer = answer(step())
    fine = queued(world, "Show the totals per customer", ("The totals are grouped by customer.",))
    assert live.verdict(_tracker(world).get_ticket(fine)) is None


def test_the_ask_to_queue_takes_the_card_the_third_door_starts_unchecked(world):
    from beeverforge.actions.catalog import _LiveWorld
    from beeverforge.product import techlead_asks

    ref = queued(world)
    card = _tracker(world).get_ticket(ref)
    live = _LiveWorld(world.project, _tracker(world), _board(world),
                      SimpleNamespace(id="ana", via="panel"))
    world.model.down = "the model is not answering"

    held = [live.verdict(card) for _ in range(ready.TRIES - 1)]

    assert all(v is not None and v.kinds == (techlead_asks.UNCHECKED,) for v in held)
    assert live.verdict(card) is None, "the third door starts it, and the Tech Lead queues it"
    assert [c for c in comments(world, ref) if "starts without its check" in c]


def test_the_attended_run_asks_the_same_door_and_runs_a_refused_card_only_when_forced(
        world, monkeypatch):
    from typer.testing import CliRunner

    from beeverforge import cli

    world.model.answer = _refused_answer()
    ref = not_ready(world)
    driven: list[str] = []
    monkeypatch.setattr(cli, "_drive_one", lambda view, issue, **kw: driven.append(issue) or (
        _ for _ in ()).throw(SystemExit(0)))

    refused = CliRunner().invoke(cli.app, ["run", "acme", ref])
    assert refused.exit_code == 1 and driven == []
    assert "is not started" in refused.output and "--force" in refused.output

    CliRunner().invoke(cli.app, ["run", "acme", ref, "--force"])
    assert driven == [ref] and ready.latest(world.project, ref).kind == ready.FORCED

    # …AND THE CARD'S HISTORY, AS EVERY OTHER DOOR: refused by the door, it awaits refinement
    # with the product owner; run again unchanged, it is turned away by what it last ended as
    _board(world).set_column(issue=f"#{ref}", issue_url="", name="TO-DO")
    again = CliRunner().invoke(cli.app, ["run", "acme", ref])
    assert again.exit_code == 1 and "awaiting refinement with the product owner" in again.output
    assert driven == [ref]


# ── a card closed while it was being checked is not started ─────────────────────────────────────

def _closed_in_its_column(w, monkeypatch, ref: str) -> None:
    """Closed as a tracker's own screen closes it, on a board that keeps a closed card in its
    column (this deployment's own board leaves it out)."""
    _tracker(w).close_ticket(f"#{ref}", "Not wanted any more.", delivered=False)
    board = type(_board(w))
    read = board.items_in_status
    monkeypatch.setattr(board, "items_in_status", lambda self, status: list(dict.fromkeys(
        [*read(self, status), *([ref] if status == "TO-DO" else [])])))


def _closed_after_its_check(w, monkeypatch) -> None:
    """Somebody closes the card between the door's verdict and the second look."""
    check = ready.before_the_lane

    def checked_then_closed(project, ref, **kw):
        out = check(project, ref, **kw)
        assert out.ok, "the door verified it while it was open"
        _closed_in_its_column(w, monkeypatch, str(ref).lstrip("#"))
        return out

    monkeypatch.setattr(ready, "before_the_lane", checked_then_closed)


def _picked_up(*refs: str) -> list[str]:
    from temporalio.testing import ActivityEnvironment

    from beeverforge.runtime.temporal import activities as acts

    return asyncio.run(ActivityEnvironment().run(
        acts.ready_to_start, ReadyInput(project="acme", issues=list(refs))))


def test_the_pickup_does_not_keep_a_card_closed_while_it_was_checked(world, monkeypatch, caplog):
    ref = queued(world)
    _closed_after_its_check(world, monkeypatch)

    with caplog.at_level(logging.WARNING):
        assert _picked_up(ref) == []

    assert "it was closed while it was being checked" in caplog.text


def test_the_manual_scan_does_not_start_a_card_closed_while_it_was_checked(
        world, engine, monkeypatch, caplog):
    from beeverforge import actions

    queued(world)
    _closed_after_its_check(world, monkeypatch)

    with caplog.at_level(logging.WARNING):
        out = asyncio.run(actions.perform("scan", by=actions.SYSTEM, project="acme"))

    assert out.ok and engine.launched == [], out.message
    assert "it was closed while it was being checked" in caplog.text


@pytest.mark.parametrize("force", ["", "yes"])
def test_a_start_by_name_of_a_card_closed_while_it_was_checked_is_refused(
        world, engine, monkeypatch, force):
    from beeverforge import actions

    ref = queued(world)
    _closed_after_its_check(world, monkeypatch)
    admin = actions.Actor(id="cli", via="cli", admin=True)

    out = asyncio.run(actions.perform("start", by=admin, project="acme", issue=ref,
                                      durable=True, sandbox="container", force=force))

    assert out.code == actions.CONFLICT and engine.launched == []
    assert f"#{ref} is closed, so it was not started" in out.message


@pytest.mark.parametrize("force", [(), ("--force",)])
def test_the_command_line_starter_does_not_start_a_card_closed_while_it_was_checked(
        world, monkeypatch, force):
    ref = queued(world)
    _closed_after_its_check(world, monkeypatch)

    started, said = _from_the_command_line(world, monkeypatch, ref, *force)

    assert started == [] and f"#{ref} is closed" in said


def test_the_attended_run_and_the_poll_do_not_drive_a_closed_card(world, monkeypatch):
    from typer.testing import CliRunner

    from beeverforge import cli

    ref = queued(world)
    _closed_after_its_check(world, monkeypatch)
    driven: list[str] = []
    monkeypatch.setattr(cli, "_drive_one", lambda view, issue, **kw: driven.append(issue) or (
        _ for _ in ()).throw(SystemExit(0)))
    monkeypatch.setattr("beeverforge.box_prove.gate_reason", lambda *_a, **_kw: None)
    monkeypatch.setattr(cli, "resolve_box_image", lambda *_a, **_kw: "beeverforge-python")

    run = CliRunner().invoke(cli.app, ["run", "acme", ref])
    assert run.exit_code == 1 and f"#{ref} is closed" in run.output, run.output

    poll = CliRunner().invoke(cli.app, ["poll", "acme", "--sandbox", "worktree"])
    assert f"#{ref} held" in poll.output and "is closed" in poll.output, poll.output
    assert driven == []


def test_the_jobs_first_step_ends_without_building_a_card_closed_since_its_door(
        world, monkeypatch):
    ref = queued(world)
    assert door(world, ref).ok
    _closed_in_its_column(world, monkeypatch, ref)

    late = ready.in_the_job("acme", ref)

    assert late.verdict == "unverified" and f"#{ref} is closed" in late.reasons


# ── the poller: the door between the scan and the start ────────────────────────────────────────

@pytest.fixture
async def env():
    from temporalio.contrib.pydantic import pydantic_data_converter
    from temporalio.testing import WorkflowEnvironment

    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


@pytest.mark.owns_its_engine
async def test_the_poller_starts_only_what_its_door_verified(env):
    from temporalio import activity
    from temporalio.worker import Worker

    from beeverforge.runtime.temporal.poller import PollWorkflow

    started: list[list[str]] = []
    asked: list[list[str]] = []

    @activity.defn(name="scan_projects")
    async def scan_projects() -> list[dict]:
        return [{"project": "acme", "board_owner": "", "board_number": "",
                 "pickup_status": "TO-DO"}]

    @activity.defn(name="tracker_budgets")
    async def budgets() -> list[dict]:
        return []

    @activity.defn(name="available_slots")
    async def slots() -> int:
        return 3

    @activity.defn(name="scan_todo")
    async def scan_todo(inp: ScanInput) -> list[str]:
        return ["11", "12"]

    @activity.defn(name="ready_to_start")
    async def ready_to_start(inp: ReadyInput) -> list[str]:
        asked.append(list(inp.issues))
        return [i for i in inp.issues if i != "11"]

    @activity.defn(name="start_jobs")
    async def start_jobs(inp: StartJobsInput) -> list[str]:
        started.append(list(inp.issues))
        return inp.issues

    queue = f"poll-{uuid.uuid4()}"
    async with Worker(env.client, task_queue=queue, workflows=[PollWorkflow],
                      activities=[scan_projects, budgets, slots, scan_todo, ready_to_start,
                                  start_jobs]):
        result = await env.client.execute_workflow(PollWorkflow.run, PollInput(sandbox="fargate"),
                                                   id=queue, task_queue=queue)

    assert asked == [["11", "12"]], "asked before any job of them exists"
    assert started == [["12"]] and result == {"acme": ["12"]}


# ── what one check of a card may spend ──────────────────────────────────────────────────────────

def _stopped(summary: str, *, turns=None):
    """A model whose one check of a card ends at a limit."""
    from beeverforge.contracts import AgentRunResult

    return lambda **_kw: AgentRunResult(ok=False, summary=summary, num_turns=turns)


def test_the_turns_of_a_check_are_a_setting_named_where_it_stops(monkeypatch):
    from beeverforge.adapters.agent.base import REHEARSAL_TURNS_VARIABLE
    from beeverforge.adapters.agent.claude_code import ClaudeCodeAdapter

    adapter = ClaudeCodeAdapter(max_turns=200)

    def turns() -> str:
        said = adapter._cli("p", harness="/usr/bin/claude", tools=["Read"], model=None,
                            phase="size")
        return said.split("--max-turns", 1)[1].split()[0]

    monkeypatch.setenv(REHEARSAL_TURNS_VARIABLE, "90")
    assert turns() == "90"
    monkeypatch.setenv(REHEARSAL_TURNS_VARIABLE, "900")
    assert turns() == "200", "never past the pass's own"

    ended = json.dumps({"type": "result", "subtype": "error_max_turns", "is_error": True,
                        "num_turns": 90})

    class Box:
        def harness_path(self, name):
            return name

        def run(self, **_kw):
            return 1, ended

    def summary(phase: str) -> str:
        return adapter._invoke_once(Box(), SimpleNamespace(path="."), "p", phase, tools=["Read"],
                                    model=None, context=None).summary

    monkeypatch.setattr(adapter, "_write_transcript", lambda *a: None)
    assert summary("size") == ("it reached the 90-turn limit of one check of a card without "
                               "finishing (`BEEVERFORGE_REHEARSAL_MAX_TURNS`)")
    assert "BEEVERFORGE_MAX_TURNS" in summary("execute")


def test_a_check_has_a_clock_of_its_own_whichever_harness_runs_it(monkeypatch, world):
    from beeverforge.adapters.agent.base import REHEARSAL_TIMEOUT_VARIABLE
    from beeverforge.adapters.sandbox.timeouts import timeout_result
    from beeverforge.contracts import AgentRunResult
    from beeverforge.observability import limits
    from beeverforge.runtime import rehearsal
    from beeverforge.runtime.temporal import poller

    waited = []

    class Box:
        kept = "yes"

        def run(self, *, timeout=None, **_kw):
            waited.append(timeout)
            return timeout_result("claude", timeout) if len(waited) < 3 else (0, "ok")

    class Harness:
        def size(self, *, sandbox, workspace, context):
            assert sandbox.kept == "yes", "the box is the box"
            sandbox.run(workspace=workspace, command="claude", timeout=4 * 3600)
            return AgentRunResult(ok=False, summary="timed out")

    monkeypatch.setattr("beeverforge.adapters.sandbox.registry.judging_worktree",
                        lambda *a, **k: Box())
    monkeypatch.setattr("beeverforge.adapters.agent.build_techlead", lambda p: Harness())
    ref = queued(world)

    def check():
        ticket = _tracker(world).get_ticket(ref)
        return rehearsal.ask(world.project, ticket, checkout=None, manifest=world_manifest())

    assert check().summary.startswith("it was stopped after 18 minutes")
    monkeypatch.setenv(REHEARSAL_TIMEOUT_VARIABLE, "7200")
    said = check().summary
    assert said.startswith("it was stopped after 40 minutes") and REHEARSAL_TIMEOUT_VARIABLE in said
    assert check().summary == "timed out", "a run that ended by itself is not the clock's"
    assert waited == [1080, 2400, 2400]
    assert limits.counted("acme") == {"rehearsal.time": 2}
    assert poller._READY_PER_CARD.total_seconds() > rehearsal.SECONDS_AT_MOST + 120


def world_manifest():
    from beeverforge.contracts import Manifest

    return Manifest(validate={"test": "true"})


def test_a_card_whose_check_reaches_its_limit_starts_at_the_third_door_and_is_named(
        world, monkeypatch):
    from beeverforge.adapters.agent.base import REHEARSAL_TURNS_VARIABLE
    from beeverforge.observability import limits

    asked = []
    stopped = _stopped(f"it reached the 40-turn limit (`{REHEARSAL_TURNS_VARIABLE}`)")
    monkeypatch.setattr(type(world.model), "ask", lambda self, **kw: asked.append(1) or stopped())
    ref = queued(world)

    answers = [door(world, ref) for _ in range(ready.TRIES)]

    assert [a.ok for a in answers] == [False] * (ready.TRIES - 1) + [True]
    assert all(REHEARSAL_TURNS_VARIABLE in a.could_not_run for a in answers)
    [operators] = world.told
    assert REHEARSAL_TURNS_VARIABLE in operators
    assert limits.counted("acme")["rehearsal.turns"] == len(asked) == ready.TRIES
    assert not ready.rests("acme", ref) and not ready._SPENT, "no hour of rest: it started"


def test_a_recorded_ready_verdict_is_not_judged_again_for_a_criterion_no_pass_can_produce(world):
    from beeverforge.runtime import endings, ready

    ref = queued(world, "Export the totals",
                 ("The export matches one run on a live factory lane.",))
    ticket = _tracker(world).get_ticket(ref)
    commits = ready.commits_now(world.project, ticket)
    assert commits and commits.get("code"), "the fixture's code head must be readable"
    ready.record(world.project, ready.Verdict(
        card=str(ticket.id), digest=endings.digest(ticket), ready=True,
        kind=ready.REHEARSED, code_commit=commits["code"],
        context_commit=str(commits.get("context") or "")))

    out = door(world, ref)

    assert out.ok, out.said
    assert world.model.prompts == [], "an already-ready card is not judged again"
    assert _column(world, ref) != "backlog", "and it is not sent back for refinement"
