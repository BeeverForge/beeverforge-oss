"""The builder repairs a workspace the repository's own files keep from being prepared.

WHAT HAPPENED. A job whose `setup:` failed parked for a person, whatever failed: a lockfile out of
step with its manifest and a build script with a typo — a commit each, in files the builder changes
every day — waited beside a dead credential, and every card of the project stopped at it.

THE RULE. When what failed is the repository's own content, the builder has ONE turn with the
command and its output. It fixes the repository's files, nothing else; its commit is part of the
change, under the same gates and the same review; the preparation is run again, and the job goes on.
When that turn fails — or changes nothing, or the cause was never the repository's (a credential,
the network, the box) — the card goes to the operators through the notice a park always sent, and
the person who asked for it is not the one addressed. Never a second turn: never a loop.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from beeverforge.adapters.sandbox import WorktreeSandbox
from beeverforge.contracts import (
    AcceptanceCriterion,
    AgentRunResult,
    JobState,
    Manifest,
    Ticket,
)
from beeverforge.orchestrator import setup_failure
from beeverforge.orchestrator.errors import SetupFailed
from tests.test_walking_skeleton import FakeForge, FakeTracker, _git, _runner

pytest_plugins = ["tests.test_walking_skeleton"]

#: A preparation the repository's own lockfile breaks: it passes once the two files agree.
CHECK = "sh scripts/prepare.sh"
OUT_OF_STEP = ("npm error `npm ci` can only install packages when your package.json and "
               "package-lock.json are in sync. Please update your lock file.")


@pytest.fixture
def broken(repo: Path) -> Path:
    """A repository whose lockfile is out of step with its manifest, on its base branch."""
    (repo / "scripts").mkdir()
    (repo / "scripts/prepare.sh").write_text(
        f"cmp -s package.json package-lock.json || {{ echo '{OUT_OF_STEP}'; exit 1; }}\n")
    (repo / "package.json").write_text("v2\n")
    (repo / "package-lock.json").write_text("v1\n")
    _git(["add", "-A"], repo)
    _git(["commit", "-m", "out of step"], repo)
    _git(["push", "origin", "main"], repo)
    return repo


def _ticket() -> Ticket:
    return Ticket(id="#1", title="add feature", objective="add a feature", repo="o/app",
                  author="ana-who-asked",
                  acceptance_criteria=[AcceptanceCriterion(text="feature.py exists")])


class Builder:
    """Writes the feature when it executes, and `mends` (path → text) on a repair pass."""

    def __init__(self, mends: dict | None = None, *, says="npm install brought them in step",
                 **result):
        self.mends, self.says, self.result = mends or {}, says, result
        self.asked: list[str] = []
        self.order: list[str] = []

    def execute(self, *, sandbox, workspace, context):
        self.order.append("execute")
        (workspace.path / "feature.py").write_text("X = 1\n")
        return AgentRunResult(ok=True, summary="the feature", cost_usd=0.01)

    def repair(self, *, sandbox, workspace, context, failure_log):
        self.order.append("repair")
        self.asked.append(failure_log)
        for rel, text in self.mends.items():
            (workspace.path / rel).write_text(text)
        return AgentRunResult(**{"ok": True, "summary": self.says, "cost_usd": 0.02,
                                 **self.result})


def _job(repo, tmp_path, agent, *, setup=(CHECK,), sandbox=None, tracker=None, spent=0,
         **manifest):
    forge = FakeForge()
    tracker = tracker or FakeTracker(_ticket())
    runner = _runner(repo, tracker, Manifest(setup=list(setup), validate={"test": "true"},
                                             **manifest),
                     tmp_path, agent=agent, forge=forge, sandbox=sandbox)
    return runner, runner.run("#1", spent_turns=spent)


# ── 1. one turn, and the job goes on ───────────────────────────────────────────────────────────

def test_a_lockfile_out_of_step_is_mended_by_the_builder_and_the_job_goes_on(broken, tmp_path):
    agent = Builder({"package-lock.json": "v2\n"})

    runner, result = _job(broken, tmp_path, agent)

    assert agent.order == ["repair", "execute"], result.note
    assert result.state is JobState.PR_OPEN and runner.forge.opened is not None
    [asked] = agent.asked
    assert CHECK in asked and "in sync" in asked, "the builder was not shown what failed"
    assert "Do not start on the card" in asked and "change nothing and say so" in asked
    shown = _git_out(["show", "--stat", "--format=", "origin/beeverforge/1~1"], broken)
    assert "package-lock.json" in shown and "feature.py" not in shown, (
        "the fix is a commit of its own, in the same change")
    assert "setup repair" in runner.forge.opened["body"]
    assert result.total_cost_usd == pytest.approx(0.03), "the turn was never charged"
    assert [m.role for m in result.agent_runs][:1] == ["setup_repair"]


def test_the_change_says_what_failed_and_what_the_repair_changed(broken, tmp_path):
    """THE REPAIR IS PART OF THE CHANGE'S RECORD (`RunResult.setup_repair`): the command that
    failed, its exit code, the files the turn changed and its commit — in the pull request's body,
    and from there on the card's record the product owner reads."""
    agent = Builder({"package-lock.json": "v2\n"})

    runner, result = _job(broken, tmp_path, agent)

    repair = result.setup_repair
    assert repair is not None and repair.command == CHECK and repair.exit_code == 1
    assert repair.changed == ["package-lock.json"] and repair.head
    body = runner.forge.opened["body"]
    assert f"`{CHECK}` failed (exit 1)" in body and "changed `package-lock.json`" in body


def test_a_run_that_needed_no_repair_records_none(repo, tmp_path):
    _runner_, result = _job(repo, tmp_path, Builder(), setup=())
    assert result.state is JobState.PR_OPEN and result.setup_repair is None


def _git_out(args: list[str], cwd: Path) -> str:
    import subprocess

    subprocess.run(["git", "fetch", "-q", "origin"], cwd=cwd, check=True)
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                          text=True).stdout


def test_the_mend_is_held_to_the_same_gates_as_any_change(broken, tmp_path):
    agent = Builder({"package-lock.json": "v2\n", "scripts/extra.sh": "echo bad\n"})

    _runner_, result = _job(broken, tmp_path, agent, repair_max_attempts=0,
                            max_diff_lines=None)
    assert result.state is JobState.PR_OPEN
    from tests.test_walking_skeleton import _runner as build

    gated = build(broken, FakeTracker(_ticket()),
                  Manifest(setup=[CHECK], validate={"test": "test ! -f scripts/extra.sh"},
                           repair_max_attempts=0),
                  tmp_path / "again", agent=agent, forge=FakeForge()).run("#1")
    assert gated.state is JobState.ON_HOLD, "a gate the mend breaks was not asked"


# ── 2. the turn fails: the operators, once ─────────────────────────────────────────────────────

@pytest.mark.parametrize("agent", [
    Builder({"package-lock.json": "v3\n"}),                       # its fix does not fix it
    Builder({}, says="the registry is down, not the repository"),  # it says it is not the repo's
    Builder({"package-lock.json": "v2\n"}, ok=False, summary="turn cap"),  # it never finished
])
def test_a_turn_that_does_not_mend_it_goes_to_the_operators_and_there_is_no_second(
        broken, tmp_path, agent):
    tracker = FakeTracker(_ticket())

    runner, result = _job(broken, tmp_path, agent, tracker=tracker)

    assert agent.order == ["repair"], "one turn, never a loop, and never the card's own pass"
    assert result.state is JobState.FAILED and runner.forge.opened is None
    assert CHECK in result.note and "in sync" in result.note, "the failure itself is still said"
    assert "had one pass to repair it" in result.note
    assert result.operators_only and result.hold_cause == "project"


def test_the_person_who_asked_for_the_card_is_not_the_one_addressed(broken, tmp_path):
    for agent, setup in ((Builder({}), CHECK),
                         (Builder({}), "echo 'npm error code E401'; exit 1")):
        tracker = FakeTracker(_ticket(), assignees=["ana-who-asked"])
        _runner_, result = _job(broken, tmp_path / str(len(setup)), agent, setup=(setup,),
                                tracker=tracker)

        said = " ".join(tracker.comments)
        assert "@ana-who-asked" not in said, said
        assert "nothing is asked of whoever asked for this card" in said.lower()
        assert result.operators_only
        assert "whoever asked" not in result.note, "the note is the failure's identity, not a frame"


def test_the_card_says_so_in_the_projects_language(broken, tmp_path):
    from types import SimpleNamespace

    tracker = FakeTracker(_ticket())
    runner = _runner(broken, tracker, Manifest(setup=["echo 'npm error code E401'; exit 1"],
                                               validate={"test": "true"}),
                     tmp_path, agent=Builder({}), forge=FakeForge())
    runner.project = SimpleNamespace(name="p", language="pt-BR")

    runner._unprepared(_ticket(), "b", "x", cause="credential")  # noqa: SLF001

    assert "nada é pedido a quem pediu este cartão" in " ".join(tracker.comments)


def test_a_pause_in_the_turn_is_a_pause_and_not_a_failure(broken, tmp_path):
    agent = Builder({}, pause_reason="rate_limit", ok=False, resume_handle="its-session")

    _runner_, result = _job(broken, tmp_path, agent)

    assert result.state is JobState.PAUSED and agent.order == ["repair"]
    assert not result.resume_handle, "the card's own pass would continue the mend's session"


# ── 3. not the repository's: no turn is spent ──────────────────────────────────────────────────

def _failed(output: str, code: int = 1, command: str = "npm ci") -> SetupFailed:
    return SetupFailed("x", command=command, exit_code=code, output=output)


@pytest.mark.parametrize("output, code, whose", [
    ("npm error code E401\nnpm error Incorrect or missing password.", 1, "credential"),
    ("error NU1301: Unable to load the service index for source https://pkgs", 1, "network"),
    ("fatal: could not read Username for 'https://github.com'", 128, "credential"),
    ("HTTP 403 Forbidden", 1, "credential"),
    ("npm error code ENOTFOUND\nnpm error network request failed", 1, "network"),
    ("ERROR: Could not resolve host: pypi.org", 6, "network"),
    ("Error: connect ETIMEDOUT 10.0.0.1:443", 1, "network"),
    ("502 Bad Gateway", 22, "network"),
    ("/bin/sh: 1: dotnet: not found", 127, "box"),
    ("No space left on device", 1, "box"),
    ("Cannot connect to the Docker daemon at unix:///var/run/docker.sock", 1, "box"),
    ("", 137, "box"),
    ("BEEVERFORGE_TIMEOUT: killed after 900s (0.2h) — the command exceeded", 124, "box"),
])
def test_a_credential_the_network_and_the_box_are_never_the_builders(output, code, whose):
    assert setup_failure.whose(_failed(output, code)) == whose


@pytest.mark.parametrize("output, code, command", [
    (OUT_OF_STEP, 1, "npm ci"),
    ("ERROR: No matching distribution found for shop-core==9.9.9", 1, "pip install -e ."),
    ("src/Api.cs(12,5): error CS1002: ; expected", 1, "dotnet build"),
    ("/bin/sh: 1: ./scripts/build.sh: Permission denied", 126, "./scripts/build.sh"),
    ("sh: 0: cannot open scripts/prepare.sh: No such file", 2, "sh scripts/prepare.sh"),
    ("/bin/sh: 1: ./scripts/build.sh: not found", 127, "./scripts/build.sh"),
    ("scripts/build.sh: 14: Syntax error: end of file unexpected", 2, "sh scripts/build.sh"),
    ("expected 401 items, found 403", 1, "python tools/check.py"),
    ("", 1, "sh scripts/prepare.sh"),
])
def test_what_the_repositorys_own_files_do_is_the_builders(output, code, command):
    assert setup_failure.whose(_failed(output, code, command)) == setup_failure.REPOSITORY


def test_a_dead_credential_spends_no_builder_turn(broken, tmp_path):
    agent = Builder({"package-lock.json": "v2\n"})

    _runner_, result = _job(broken, tmp_path, agent,
                            setup=("echo 'npm error code E401'; exit 1",))

    assert agent.order == [] and result.state is JobState.FAILED
    assert "E401" in result.note and "had one pass" not in result.note


def test_a_job_that_spent_its_effort_is_given_no_turn(broken, tmp_path):
    agent = Builder({"package-lock.json": "v2\n"})

    _runner_, result = _job(broken, tmp_path, agent, spent=10_000)

    assert agent.order == [] and result.state is JobState.FAILED


def test_the_turn_counts_against_the_cards_cost_ceiling(broken, tmp_path):
    """$0.02 of mending and $0.01 of work, under a ceiling of $0.025."""
    _runner_, result = _job(broken, tmp_path, Builder({"package-lock.json": "v2\n"}),
                            max_cost_usd=0.025)

    assert result.state is JobState.ON_HOLD, result.note
    assert "0.03" in result.note


# ── 4. what the turn may not do ────────────────────────────────────────────────────────────────

def test_the_builder_is_shown_no_credential_the_preparation_printed(broken, tmp_path, monkeypatch):
    token = "ghp_" + "a1B2" * 9
    agent = Builder({})

    tracker = FakeTracker(_ticket())
    _runner_, result = _job(broken, tmp_path, agent, tracker=tracker,
                            setup=(f"echo 'bad lock {token}'; exit 1",))

    assert "bad lock" in agent.asked[0] and token not in agent.asked[0]
    assert "bad lock" in result.note and token not in result.note + " ".join(tracker.comments)


def test_a_run_that_delivered_only_the_mend_delivered_nothing(broken, tmp_path):
    """The mend is not the card: a builder that then changes nothing has delivered nothing, and no
    pull request of a lockfile is opened under the card's name."""

    class _Idle(Builder):
        def execute(self, *, sandbox, workspace, context):
            self.order.append("execute")
            return AgentRunResult(ok=True, summary="nothing to do")

    runner, result = _job(broken, tmp_path, _Idle({"package-lock.json": "v2\n"}))

    assert runner.forge.opened is None and result.state is JobState.NEEDS_REFINEMENT


def test_the_census_is_taken_after_a_mend_that_touched_no_test_and_never_after_one_that_did(
        broken, tmp_path):
    """The baseline of "did this change delete tests" is the base's. A mend of a lockfile leaves
    the tests as the base has them; one that touched a test would hide what it removed."""
    (broken / "tests").mkdir()
    for name in ("a", "b"):
        (broken / f"tests/test_{name}.py").write_text("def test(): ...\n")
    _git(["add", "-A"], broken)
    _git(["commit", "-m", "tests"], broken)
    _git(["push", "origin", "main"], broken)
    inventory = "ls tests/*.py"

    _r, kept = _job(broken, tmp_path / "one", Builder({"package-lock.json": "v2\n"}),
                    test_inventory=inventory)
    _r, touched = _job(broken, tmp_path / "two", Builder(
        {"package-lock.json": "v2\n", "tests/test_a.py": "# gone\n"}), test_inventory=inventory)

    assert kept.test_census_before == 2
    assert touched.test_census_before is None


# ── 5. the repair of an open pull request prepares a workspace too ─────────────────────────────

def test_a_ci_repair_whose_workspace_the_change_broke_mends_it_first(repo, tmp_path):
    """The pull request's own branch put the lockfile out of step: the pass sent to make its check
    pass could not even start."""
    (repo / "scripts").mkdir()
    (repo / "scripts/prepare.sh").write_text(
        f"cmp -s package.json package-lock.json || {{ echo '{OUT_OF_STEP}'; exit 1; }}\n")
    for name in ("package.json", "package-lock.json"):
        (repo / name).write_text("v1\n")
    _git(["add", "-A"], repo)
    _git(["commit", "-m", "in step"], repo)
    _git(["push", "origin", "main"], repo)
    _git(["checkout", "-q", "-b", "beeverforge/1"], repo)
    (repo / "package.json").write_text("v2\n")
    _git(["commit", "-qam", "out of step"], repo)
    _git(["push", "origin", "beeverforge/1"], repo)
    _git(["checkout", "-q", "main"], repo)
    _git(["branch", "-D", "beeverforge/1"], repo)
    agent = Builder({"package-lock.json": "v2\n"})
    forge = FakeForge()
    forge.open_pr(head="beeverforge/1", base="main", title="t", body="b")
    runner = _runner(repo, FakeTracker(_ticket()),
                     Manifest(setup=[CHECK], validate={"test": "true"}), tmp_path, agent=agent,
                     forge=forge, sandbox=WorktreeSandbox(root=tmp_path / "wt"))

    result = runner.repair_ci("#1", "npm ci failed", "https://forge/pr/1")

    assert len(agent.asked) == 2, "the mend, then the repair it was sent for"
    assert "could not be prepared" in agent.asked[0] and "npm ci failed" in agent.asked[1]
    assert result.state is JobState.PR_OPEN, result.note


class _Recording(WorktreeSandbox):
    """The real box, recording each push of the job's branch before it makes it."""

    def __init__(self, root) -> None:
        super().__init__(root=root)
        self.published: list[str] = []

    def publish_branch(self, *, workspace, remote_url=None) -> None:
        self.published.append(workspace.branch)
        super().publish_branch(workspace=workspace, remote_url=remote_url)


@pytest.mark.parametrize(("paused", "state", "starts"), [
    ({"pause_reason": "rate_limit", "retry_at": "2026-12-20T01:00:00Z"},
     JobState.PAUSED, "rate limited"),
    ({"pause_reason": "auth"}, JobState.ON_HOLD, "agent auth failed"),
], ids=["the limit", "a credential"])
def test_a_pause_in_the_mend_of_an_open_pull_request_pushes_nothing(
        repo, tmp_path, paused, state, starts):
    """The mend is a pass over an open pull request too: an unfinished one pushes nothing."""
    (repo / "scripts").mkdir()
    (repo / "scripts/prepare.sh").write_text(
        f"cmp -s package.json package-lock.json || {{ echo '{OUT_OF_STEP}'; exit 1; }}\n")
    for name in ("package.json", "package-lock.json"):
        (repo / name).write_text("v1\n")
    _git(["add", "-A"], repo)
    _git(["commit", "-m", "in step"], repo)
    _git(["push", "origin", "main"], repo)
    _git(["checkout", "-q", "-b", "beeverforge/1"], repo)
    (repo / "package.json").write_text("v2\n")
    _git(["commit", "-qam", "out of step"], repo)
    _git(["push", "origin", "beeverforge/1"], repo)
    _git(["checkout", "-q", "main"], repo)
    _git(["branch", "-D", "beeverforge/1"], repo)
    agent = Builder({"package-lock.json": "v2\n"}, **paused)
    forge = FakeForge()
    forge.open_pr(head="beeverforge/1", base="main", title="t", body="b")
    tracker = FakeTracker(_ticket())
    box = _Recording(tmp_path / "wt")
    runner = _runner(repo, tracker, Manifest(setup=[CHECK], validate={"test": "true"}),
                     tmp_path, agent=agent, forge=forge, sandbox=box)

    result = runner.repair_ci("#1", "npm ci failed", "https://forge/pr/1")

    assert result.state is state and result.note.startswith(starts), result.note
    assert box.published == [], "an unfinished mend pushed to the pull request's branch"
    assert not result.resume_handle, "nothing was pushed, so there is no branch to resume from"
    assert any("Nothing was pushed: the pass did not finish" in c for c in tracker.comments), (
        tracker.comments)


# ── 6. the workflow addresses nobody for it ────────────────────────────────────────────────────

def test_a_park_that_is_the_operators_names_no_creator():
    from beeverforge.contracts import RunResult
    from beeverforge.runtime.temporal.workflow import _who_is_named

    parked = RunResult(ticket_id="#1", state=JobState.FAILED)
    assert _who_is_named(parked, "ana") == " @ana"
    assert _who_is_named(parked.model_copy(update={"operators_only": True}), "ana") == ""
    assert _who_is_named(parked, "") == ""
