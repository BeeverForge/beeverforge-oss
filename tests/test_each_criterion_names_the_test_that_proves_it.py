"""Each criterion proven by a test names its test, and the end checks that test (proof at the source).

WHAT THE END CHECKED. A card whose criteria are proven by tests merged when every gate passed and
its change added or changed SOME test: twelve criteria and one test of one of them read the same as
twelve proven criteria. The reviewer could still find the gap; nothing mechanical did.

THE RULE. The builder's hand-over names, for each criterion whose proof is `test`, the test that
proves it (`{"proven_by": {"1": "tests/test_x.py::test_y"}}`, `contracts/handover.py`). The end
(`review/plan.py::verify`) checks that each named test exists at the head of the change — in the
change or already in the tree — and that a gate that passed runs tests of that kind. A criterion
with no named test, or one that does not exist or that no gate runs, is ONE repair pass, never a
question to a person. A job that began before the rule — whose builder was never asked — keeps the
per-card one.
"""

# ruff: noqa: F811 — `repo` is a fixture, imported by name

from __future__ import annotations

import pytest

from beeverforge.contracts import AgentRunResult, JobState, RunResult
from beeverforge.contracts import handover as h
from beeverforge.contracts.criteria import gates_that_run
from beeverforge.contracts.run import NamedTest, ValidationResult
from beeverforge.orchestrator.merge_policy import plan_of, should_auto_merge
from beeverforge.review import plan as p
from beeverforge.review.evidence import settle
from beeverforge.review.verdict import not_verified
from tests.test_the_plan_is_verified_not_judged import (
    AUTO,
    BEHAVIOUR,
    CONTENT,
    GREEN,
    RED,
    _Answers,
    _card,
    _review,
    _run,
    _Writes,
)
from tests.test_walking_skeleton import repo  # noqa: F401 — a fixture, imported by name

UNKNOWN_ORDER = "tests/test_refunds.py::test_an_unknown_order_is_404"
LISTS = "The refunds list shows every refund"


def _block(names: dict) -> str:
    import json

    return f"Done, every gate is green.\n\n```json\n{json.dumps({'proven_by': names})}\n```"


# ── 1. the hand-over, read ─────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("names, read", [
    ({"1": UNKNOWN_ORDER}, {1: [UNKNOWN_ORDER]}),
    ({"1": ["a/test_a.py", "`b/test_b.py::test_c`"], "criterion 3": "./tests/test_d.py"},
     {1: ["a/test_a.py", "b/test_b.py::test_c"], 3: ["tests/test_d.py"]}),
    ({"2": ""}, {}), ({"2": []}, {}), ({"zero": "x"}, {}), ({"0": "x"}, {}), ({}, {}),
])
def test_the_names_are_read_by_criterion(names, read):
    assert h.parse_proven_by(_block(names)) == read


@pytest.mark.parametrize("text", [
    "", "Done. tests/test_refunds.py proves it.", "```json\n{not json}\n```",
    '```json\n{"proven_by": "tests/test_x.py"}\n```', '```json\n{"question": "a or b?"}\n```'])
def test_a_message_with_no_block_names_nothing_and_never_raises(text):
    assert h.parse_proven_by(text) is None


def test_the_last_block_is_the_one_read_and_what_it_carries_is_bounded():
    two = _block({"1": "tests/old.py"}) + "\n" + _block({"1": ["x" * 900, *map(str, range(50))]})

    [(criterion, names)] = h.parse_proven_by(two).items()

    assert criterion == 1 and "tests/old.py" not in names
    assert len(names) == h.NAMES_PER_CRITERION and max(map(len, names)) <= h.NAME_MAX


def test_the_block_is_the_platforms_and_not_part_of_the_account():
    said = h.without_proven_by("Root cause: rounding.\n\n" + _block({"1": UNKNOWN_ORDER}) + "\n")

    assert said.startswith("Root cause: rounding.") and "Done, every gate is green." in said
    assert "proven_by" not in said and "```" not in said
    other = 'It returns:\n\n```json\n{"total": 3}\n```'
    assert h.without_proven_by(other) == other, "somebody's json is not the platform's block"


# ── 2. which gate runs it ──────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("path, gate, runs", [
    ("tests/test_a.py", "test: pytest -q", True),
    ("tests/test_a.py", "test: dotnet test --nologo", False),
    ("tests/Shop.Tests/RefundTests.cs", "test: bash scripts/db.sh && dotnet test", True),
    ("web/refund.test.ts", "web: npm --prefix web run lint && npm --prefix web test", True),
    ("web/refund.test.ts", "web: npm --prefix web run verify", True),
    ("web/refund.test.ts", "web: npm --prefix web run lint", False),
    ("web/refund.test.ts", "test: pytest -q", False),
    ("refund_test.go", "unit: go test ./...", True),
    ("src/test/java/RefundTest.java", "test: mvn -q verify", True),
    ("tests/anything.xyz", "test: make test", True),
    ("tests/anything.xyz", "e2e: bash scripts/e2e.sh", True),
    ("tests/test_a.py", "lint: ruff check .", False),
])
def test_a_gate_runs_the_tests_its_runner_can(path, gate, runs):
    """By the runner and the kind of file — a gate whose command hides its runner may run any."""
    assert gates_that_run(path, [gate]) == ([gate.partition(":")[0]] if runs else [])


# ── 3. the end, verified ───────────────────────────────────────────────────────────────────────

def _named(criterion: int = 1, test: str = UNKNOWN_ORDER, **kw) -> NamedTest:
    return NamedTest(**{"criterion": criterion, "test": test, "found": True, **kw})


def _verify(named, **kw):
    facts = {"criteria": [BEHAVIOUR], "validations": GREEN, "tests_changed": True, **kw}
    return p.verify(facts.pop("proofs", ["test"]), named=named, **facts)


def test_a_criterion_is_proven_by_the_test_named_for_it_and_the_gate_that_ran_it():
    plan = _verify([_named()])

    assert plan.proven == ((0, f"{UNKNOWN_ORDER} (gate:test)"),) and not plan.holds


def test_a_test_already_in_the_tree_proves_it_though_the_change_adds_none():
    assert not _verify([_named()], tests_changed=False).holds


@pytest.mark.parametrize("named, why", [
    ([], p.NOT_NAMED),
    ([_named(criterion=2)], p.NOT_NAMED),
    ([_named(found=False)], p.NAMED_MISSING),
    ([_named(), _named(test="tests/gone.py", found=False)], p.NAMED_MISSING),
    ([_named(test="web/refund.test.ts")], p.NAMED_NOT_RUN),
    ([_named(collected=False)], p.NAMED_NOT_RUN),
])
def test_a_criterion_without_its_test_is_not_proven_and_is_the_builders_to_repair(named, why):
    plan = _verify(named)

    assert plan.not_proven == ((0, why),) and plan.holds
    assert plan.repairable == (0,)


def test_a_name_nobody_could_look_for_is_not_proven_and_no_pass_is_spent_on_it():
    plan = _verify([_named(found=None)])

    assert plan.not_proven == ((0, p.TESTS_UNREAD),) and plan.holds and plan.repairable == ()


def test_twelve_criteria_and_one_test_is_not_twelve_proven():
    plan = _verify([_named(1)], proofs=["test"] * 12, criteria=[BEHAVIOUR] * 12)

    assert [i for i, _ in plan.proven] == [0] and plan.repairable == tuple(range(1, 12))


def test_a_job_that_began_before_the_rule_keeps_the_per_card_one():
    assert _verify(None).proven == ((0, "gate:test"),)
    assert _verify(None, tests_changed=False).not_proven == ((0, p.NO_TEST),)
    old = RunResult.model_validate({"ticket_id": "#3", "state": "pr_open", "proofs": ["test"],
                                    "criteria": [BEHAVIOUR], "tests_changed": True,
                                    "validations": [v.model_dump() for v in GREEN]})
    assert old.named_tests is None and should_auto_merge(AUTO, old)


def test_red_gates_and_gates_that_run_no_test_are_said_before_any_name():
    lint = [ValidationResult(name="lint", command="ruff check .", exit_code=0, passed=True)]

    assert _verify([_named()], validations=RED).not_proven == ((0, p.GATES_FAILED),)
    assert _verify([_named()], validations=lint).not_proven == ((0, p.NO_TEST_GATE),)


def test_a_finding_still_wins_over_a_test_that_exists():
    plan = _verify([_named()], review=_review("failed"))

    assert [i for i, _ in plan.not_met] == [0]


def test_the_verdict_a_person_reads_says_the_same():
    def settled(named):
        return settle(_review("passed"), GREEN, proofs=["test"], criteria=[BEHAVIOUR],
                      tests_changed=True, test_gates=["test"], named=named)

    assert settled([_named()]).acceptance[0].executed_by == "test"
    assert settled([]).acceptance[0].executed_by is None
    assert not_verified(settled([_named(found=False)]).model_dump())
    assert settled(None).acceptance[0].executed_by == "test", "before the rule: per card"


# ── 4. through the real run: a repository, its gates, its head ─────────────────────────────────

class _Names(_Writes):
    """A builder that names its tests: `said` on its pass, then one of `repairs_say` per repair."""

    def __init__(self, files: dict, said: dict | None, *, repaired: dict | None = None,
                 repairs_say=()) -> None:
        super().__init__(files, repaired)
        self.said, self.repairs_say, self.contexts = said, list(repairs_say), []

    def execute(self, *, sandbox, workspace, context):
        self.contexts.append(context)
        res = super().execute(sandbox=sandbox, workspace=workspace, context=context)
        return res if self.said is None else res.model_copy(update={"summary": _block(self.said)})

    def repair(self, *, sandbox, workspace, context, failure_log):
        res = super().repair(sandbox=sandbox, workspace=workspace, context=context,
                             failure_log=failure_log)
        said = self.repairs_say.pop(0) if self.repairs_say else None
        return res if said is None else res.model_copy(update={"summary": _block(said)})


CODE = {"refunds.py": "X = 1\n"}
TEST_FILE = {"tests/test_refunds.py": "def test_an_unknown_order_is_404(): ...\n"}


def test_a_card_whose_every_criterion_names_a_test_of_the_change_merges(repo, tmp_path):
    agent = _Names({**CODE, **TEST_FILE}, {"1": UNKNOWN_ORDER, "2": "tests/test_refunds.py"})

    runner, result = _run(repo, tmp_path, _card((BEHAVIOUR, "test"), (LISTS, "test")), agent,
                          _Answers({1: "passed", 2: "passed"}))

    assert runner.forge.merged and agent.repairs == [], result.note
    body = runner.forge.opened["body"]
    assert f"- 1. `test` — proven — {UNKNOWN_ORDER} (gate:test)" in body
    assert "- 2. `test` — proven — tests/test_refunds.py (gate:test)" in body
    assert result.agent_account.strip() == "Done, every gate is green.", (
        "the block reached the pull request as the agent's prose")
    assert agent.contexts[0].name_the_tests, "the builder was never asked to name them"


def test_a_test_that_was_already_in_the_repository_proves_a_criterion(repo, tmp_path):
    from tests.test_walking_skeleton import _git

    (repo / "tests").mkdir()
    (repo / "tests/test_refunds.py").write_text(TEST_FILE["tests/test_refunds.py"])
    _git(["add", "-A"], repo)
    _git(["commit", "-m", "tests"], repo)

    runner, result = _run(repo, tmp_path, _card((BEHAVIOUR, "test")),
                          _Names(CODE, {"1": UNKNOWN_ORDER}), _Answers({1: "passed"}))

    assert runner.forge.merged and result.tests_changed is False


def test_a_criterion_with_no_named_test_is_one_repair_pass_that_says_which(repo, tmp_path):
    agent = _Names({**CODE, **TEST_FILE}, {"1": UNKNOWN_ORDER},
                   repairs_say=[{"2": "tests/test_refunds.py"}])
    reviewer = _Answers({1: "passed", 2: "passed"})

    runner, result = _run(repo, tmp_path, _card((BEHAVIOUR, "test"), (LISTS, "test")), agent,
                          reviewer)

    [asked] = agent.repairs
    assert "criterion 2: no test was named for it" in asked and "criterion 1:" not in asked
    assert "proven_by" in asked, "the pass is not told how to name it"
    assert runner.forge.merged, result.note
    assert len(reviewer.shown) == 1, "the pass changed no code: nothing was read again"


def test_a_named_test_that_does_not_exist_is_one_repair_pass_that_writes_it(repo, tmp_path):
    agent = _Names(CODE, {"1": UNKNOWN_ORDER}, repaired=TEST_FILE)
    reviewer = _Answers({1: "passed"})

    runner, _result = _run(repo, tmp_path, _card((BEHAVIOUR, "test")), agent, reviewer)

    [asked] = agent.repairs
    assert f"criterion 1: `{UNKNOWN_ORDER}`" in asked and "is not a test" in asked
    assert runner.forge.merged and len(reviewer.shown) == 2, "a changed head is read again"


@pytest.mark.parametrize("name", [
    "tests/test_refunds.py::test_nobody_wrote_this", "tests", "tests/parts", "refunds.py",
    "/etc/passwd", "../outside/test_x.py", "tests/test_refunds.py; touch pwned"])
def test_a_name_that_is_no_test_of_the_repository_proves_nothing(repo, tmp_path, name):
    agent = _Names({**CODE, **TEST_FILE, "tests/parts/test_a.py": "def test(): ...\n"},
                   {"1": name})

    runner, result = _run(repo, tmp_path, _card((BEHAVIOUR, "test")), agent,
                          _Answers({1: "passed"}))

    assert len(agent.repairs) == 1 and not runner.forge.merged
    assert [n.found for n in result.named_tests] == [False]
    assert not list(tmp_path.rglob("pwned"))


@pytest.mark.parametrize("name, asked", [
    ("../other/tests/test_x.py", False), ("/srv/tests/test_x.py::test_y", False),
    ("~/tests/test_x.py", False), ("", False), ("a/../tests/test_x.py", False),
    ("docs/notes.md", False), ("tests/test_x.py", True), ("src/refunds.rs::tests::unknown", True)])
def test_a_name_outside_the_repository_is_never_looked_for(name, asked):
    assert h.may_be_a_test(name) is asked


def test_still_unnamed_after_its_pass_it_holds_and_the_operators_are_told(repo, tmp_path):
    agent = _Names({**CODE, **TEST_FILE}, None)

    runner, result = _run(repo, tmp_path, _card((BEHAVIOUR, "test")), agent,
                          _Answers({1: "passed"}))

    assert len(agent.repairs) == 1, "one pass, never a loop"
    assert not runner.forge.merged and result.state is JobState.PR_OPEN
    assert "NOT PROVEN — the builder named no test that proves it" in runner.forge.opened["body"]
    assert "the people who run the factory have been told" in " ".join(runner.tracker.comments)


def test_the_test_the_card_itself_names_needs_no_second_naming(repo, tmp_path):
    card = _card((BEHAVIOUR, "new test: tests/test_refunds.py"))
    agent = _Names({**CODE, **TEST_FILE}, None)

    runner, _result = _run(repo, tmp_path, card, agent, _Answers({1: "passed"}))

    assert runner.forge.merged and agent.repairs == []


def test_a_job_begun_before_the_rule_is_asked_for_no_name(repo, tmp_path):
    from beeverforge.contracts import Manifest
    from tests.test_walking_skeleton import FakeTracker, _runner

    ticket = _card((BEHAVIOUR, "test"), (LISTS, "test"))
    agent = _Names({**CODE, **TEST_FILE}, None)
    runner = _runner(repo, FakeTracker(ticket),
                     Manifest(merge_policy="auto", validate={"test": "true"}), tmp_path,
                     reviewer=_Answers({1: "passed", 2: "passed"}), agent=agent)

    result = runner.run(ticket.id, names_tests=False)

    assert runner.forge.merged and agent.repairs == [] and result.named_tests is None
    assert not agent.contexts[0].name_the_tests


def test_the_names_a_gate_repair_gives_are_the_ones_the_end_reads(repo, tmp_path):
    """A pass that moves a test names it again: the newest name of a criterion wins, and the
    criteria it does not name keep theirs."""
    from beeverforge.contracts import Manifest
    from tests.test_walking_skeleton import FakeTracker, _runner

    ticket = _card((BEHAVIOUR, "test"), (LISTS, "test"))
    agent = _Names({**CODE, "tests/test_old.py": "def test_list(): ...\n"},
                   {"1": "tests/test_moved.py", "2": "tests/test_old.py"},
                   repaired=TEST_FILE, repairs_say=[{"1": UNKNOWN_ORDER}])
    runner = _runner(repo, FakeTracker(ticket),
                     Manifest(merge_policy="auto",
                              validate={"test": "test -f tests/test_refunds.py"}), tmp_path,
                     reviewer=_Answers({1: "passed", 2: "passed"}), agent=agent)

    result = runner.run(ticket.id)

    assert runner.forge.merged and len(agent.repairs) == 1, result.note
    assert [(n.criterion, n.test) for n in result.named_tests] == [
        (1, UNKNOWN_ORDER), (2, "tests/test_old.py")]


def test_a_test_the_projects_inventory_does_not_list_was_not_run(repo, tmp_path):
    """A project that declares how its tests are enumerated says which ones its gates collect."""
    agent = _Names({**CODE, **TEST_FILE, "tests/skipped/test_x.py": "def test_y(): ...\n"},
                   {"1": "tests/skipped/test_x.py::test_y"})

    runner, result = _run(repo, tmp_path, _card((BEHAVIOUR, "test")), agent,
                          _Answers({1: "passed"}), test_inventory="ls tests/*.py; echo tests/a.py")

    assert not runner.forge.merged and [n.collected for n in result.named_tests] == [False]
    assert "no gate that passed runs the test named for it" in runner.forge.opened["body"]


def test_a_workspace_that_cannot_be_asked_proves_nothing_and_spends_no_pass(repo, tmp_path):
    from beeverforge.adapters.sandbox import WorktreeSandbox
    from beeverforge.contracts import Manifest
    from tests.test_walking_skeleton import FakeTracker, _runner

    class _NoLook(WorktreeSandbox):
        def run(self, *, workspace, command, timeout, **kw):
            if h.LOOKED in command:
                return 137, "killed"
            return super().run(workspace=workspace, command=command, timeout=timeout, **kw)

    ticket = _card((BEHAVIOUR, "test"))
    agent = _Names({**CODE, **TEST_FILE}, {"1": UNKNOWN_ORDER})
    runner = _runner(repo, FakeTracker(ticket),
                     Manifest(merge_policy="auto", validate={"test": "true"}), tmp_path,
                     reviewer=_Answers({1: "passed"}), agent=agent,
                     sandbox=_NoLook(root=tmp_path / "wt"))

    result = runner.run(ticket.id)

    assert [n.found for n in result.named_tests] == [None] and agent.repairs == []
    assert not runner.forge.merged
    assert "could not be read" in runner.forge.opened["body"]


# ── 5. a head read again ───────────────────────────────────────────────────────────────────────

def test_a_new_head_is_asked_for_the_tests_the_first_decision_named(repo, tmp_path):
    """A head pushed while a person holds the merge is decided on again: the tests named for the
    first head are looked for at this one, and one that is gone no longer proves anything."""
    from beeverforge.contracts import Manifest
    from tests.test_walking_skeleton import FakeTracker, _git, _runner

    ticket = _card((BEHAVIOUR, "test"))
    runner = _runner(repo, FakeTracker(ticket),
                     Manifest(merge_policy="human", validate={"test": "true"}), tmp_path,
                     reviewer=_Answers({1: "passed"}),
                     agent=_Names({**CODE, **TEST_FILE}, {"1": UNKNOWN_ORDER}))
    first = runner.run(ticket.id)
    inputs = first.decision_inputs()
    runner.manifest = Manifest(merge_policy="auto", validate={"test": "true"})

    again = runner.review_pr(ticket.id, "https://forge/pr/1", decided_from=inputs)
    assert again.auto_merge and [n.found for n in again.named_tests] == [True]

    tree = tmp_path / "pusher"
    _git(["clone", str(tmp_path / "origin.git"), str(tree)], tmp_path)
    _git(["checkout", first.branch], tree)
    for key, value in (("user.email", "t@t.dev"), ("user.name", "t")):
        _git(["config", key, value], tree)
    _git(["rm", "-q", "tests/test_refunds.py"], tree)
    _git(["commit", "-m", "drop the test"], tree)
    _git(["push", "origin", first.branch], tree)

    gone = runner.review_pr(ticket.id, "https://forge/pr/1", decided_from=inputs)
    assert not gone.auto_merge and [n.found for n in gone.named_tests] == [False]

    before = {k: v for k, v in inputs.items() if k != "named_tests"}
    old = runner.review_pr(ticket.id, "https://forge/pr/1", decided_from=before)
    assert old.named_tests is None, "a decision from before the rule is asked for no names"


def test_a_pass_at_the_gate_hands_back_the_names_it_moved(repo, tmp_path):
    from beeverforge.contracts import Manifest
    from tests.test_walking_skeleton import FakeTracker, _runner

    ticket = _card((BEHAVIOUR, "test"))
    agent = _Names({**CODE, **TEST_FILE}, {"1": UNKNOWN_ORDER},
                   repaired={"tests/test_moved.py": "def test(): ...\n"},
                   repairs_say=[{"1": "tests/test_moved.py"}, None])
    runner = _runner(repo, FakeTracker(ticket),
                     Manifest(merge_policy="human", validate={"test": "true"}), tmp_path,
                     reviewer=_Answers({1: "passed"}), agent=agent)
    runner.run(ticket.id)

    moved = runner.repair_ci(ticket.id, "move the test", "https://forge/pr/1", human=True)
    silent = runner.repair_ci(ticket.id, "and reword it", "https://forge/pr/1", human=True)

    assert [(n.criterion, n.test) for n in moved.named_tests] == [(1, "tests/test_moved.py")]
    assert silent.named_tests is None, "a pass that moved none says nothing about names"


# ── 6. the way there ───────────────────────────────────────────────────────────────────────────

def test_the_brief_and_the_role_ask_for_the_names():
    from beeverforge.adapters.agent.base import AgentContext, ticket_brief
    from beeverforge.adapters.agent.roles import role_prompt

    card = _card((BEHAVIOUR, "test"), (CONTENT, "reading"), (LISTS, "test"))
    asked = ticket_brief(AgentContext(ticket=card, name_the_tests=True))

    assert "the block that names the test that proves each of criteria 1 and 3" in asked
    assert '{"proven_by": ' in asked
    assert "proven_by" not in ticket_brief(AgentContext(ticket=card))
    only_read = _card((CONTENT, "reading"))
    assert "proven_by" not in ticket_brief(AgentContext(ticket=only_read, name_the_tests=True))
    assert '"proven_by"' in role_prompt("executor")


def test_a_job_started_before_the_rule_asks_for_no_names_on_either_box():
    from beeverforge.runtime import boxed_job
    from beeverforge.runtime.temporal import activities
    from beeverforge.runtime.temporal.io import RunJobInput

    base = {"BEEVERFORGE_PROJECT": "p", "BEEVERFORGE_ISSUE": "67", "BEEVERFORGE_REPO": "acme/x"}
    assert RunJobInput(project="p", issue="67").names_tests is False, (
        "a job's recorded input has no such field: it began before the rule")
    assert boxed_job.config_from_env(base).names_tests is False
    for names in (True, False):
        env = activities._the_names_env(names)  # noqa: SLF001
        assert boxed_job.config_from_env({**base, **env}).names_tests is names


def test_what_the_builder_says_after_the_run_is_never_read_as_a_name():
    """The names come from the builder's own final message — a file the agent printed while it read
    the repository is a string inside a tool's event, never its hand-over."""
    from beeverforge.adapters.agent.base import tests_named_in

    res = AgentRunResult(ok=True, summary="Done.", raw_output=(
        '{"type":"user","content":"```json\\n{\\"proven_by\\": {\\"1\\": \\"x\\"}}\\n```"}'))
    assert tests_named_in(res) is None
    assert tests_named_in(AgentRunResult(ok=True, summary=_block({"1": "t.py"}))) == {1: ["t.py"]}


def test_the_plan_of_a_result_is_read_with_its_names():
    result = RunResult(ticket_id="#3", state=JobState.PR_OPEN, validations=GREEN, proofs=["test"],
                       criteria=[BEHAVIOUR], tests_changed=True, named_tests=[])

    assert plan_of(result).not_proven == ((0, p.NOT_NAMED),)
    assert not should_auto_merge(AUTO, result)
