"""A change that LOOSENS the project's own checks never merges without a person, who is told what.

SEEN ON A DEPLOYMENT: a repository's checks failed for its own reason — its development
requirements pinned a linter version that does not exist — and it got its one repair turn. The
change that merged also added a lint rule to the linter's ignore list (`ruff.toml`, `S603`) and
moved the linter back to an older version. The review flagged it, and a review is advisory; the
protected-path floor holds no lint, type, test or gate configuration. Nobody was asked.

THE RULE, held here:
  * what loosens is read from the change's own lines (`policy/loosened.py`), never from its paths:
    an entry added to an ignore/skip/exclude list, a rule taken out of what is selected, a threshold
    moved the lenient way, a check tool moved back or removed, a CI gate step removed or made
    non-blocking, a test told not to run;
  * a change that only edits those files — a dependency added, a rule selected, a bar raised, a CI
    step added — is not held: a path rule would hold it, which is why this is not a floor entry;
  * such a change never merges by itself, whatever the merge policy, and the pull request says
    exactly what was loosened.
"""

from __future__ import annotations

import pytest

from beeverforge.contracts import Manifest, RunResult, ValidationResult
from beeverforge.orchestrator import merge_policy
from beeverforge.policy import loosened

pytest_plugins = ["tests.test_walking_skeleton"]


def _diff(path: str, *lines: str) -> str:
    return "\n".join((f"diff --git a/{path} b/{path}", f"--- a/{path}", f"+++ b/{path}",
                      "@@ -1,5 +1,6 @@", *lines)) + "\n"


THE_CHANGE_THAT_MERGED = _diff(
    "ruff.toml", " [lint]", " select = [\"E\", \"F\", \"S\"]", " ignore = [", "     \"E501\",",
    "+    \"S603\",", " ]") + _diff(
    "requirements-dev.txt", "-ruff==0.99.0", "+ruff==0.6.9", " pytest==8.3.3")


def test_THE_CHANGE_the_rule_ignored_and_the_linter_moved_back_are_both_named():
    said = loosened.said(THE_CHANGE_THAT_MERGED)
    assert said == [
        "`ruff.toml`: `S603` was added to `ignore`, so the check no longer looks at it",
        "`requirements-dev.txt`: the check tool `ruff` was moved back from 0.99.0 to 0.6.9"], said


@pytest.mark.parametrize(("diff", "words"), [
    pytest.param(_diff("pyproject.toml", " [tool.ruff.lint]", "-ignore = [\"E501\"]",
                       "+ignore = [\"E501\", \"B008\"]"), "`B008` was added to `ignore`",
                 id="an entry added on one line"),
    pytest.param(_diff("pyproject.toml", " [tool.ruff.lint.per-file-ignores]",
                       "+\"src/api/*\" = [\"S101\"]"), "added to `per-file-ignores`",
                 id="a per-file ignore"),
    pytest.param(_diff("setup.cfg", " [flake8]", " extend-ignore =", "     E203,", "+    W503,"),
                 "`W503` was added to `extend-ignore`", id="an INI continuation"),
    pytest.param(_diff(".coveragerc", " [run]", " omit =", "     */migrations/*",
                       "+    src/payments/*"), "added to `omit`", id="coverage leaves code out"),
    pytest.param(_diff("ruff.toml", " [lint]", "-select = [\"E\", \"F\", \"S\"]",
                       "+select = [\"E\", \"F\"]"), "`S` was taken out of `select`",
                 id="a rule family no longer selected"),
    pytest.param(_diff("pyproject.toml", " [tool.coverage.report]", "-fail_under = 90",
                       "+fail_under = 75"), "`fail_under` moved from 90 to 75",
                 id="a minimum lowered"),
    pytest.param(_diff("setup.cfg", " [flake8]", "-max-complexity = 10", "+max-complexity = 18"),
                 "`max-complexity` moved from 10 to 18", id="a maximum raised"),
    pytest.param(_diff("mypy.ini", " [mypy]", "-strict = true", "+strict = false"),
                 "`strict` was turned off", id="a strict switch off"),
    pytest.param(_diff("mypy.ini", " [mypy-vendor.*]", "+ignore_errors = True"),
                 "`ignore_errors` was turned on", id="a lenient switch on"),
    pytest.param(_diff(".eslintrc.json", "   \"rules\": {", "+    \"no-eval\": \"off\","),
                 "the rule `no-eval` was set to `off`", id="a rule's severity off"),
    pytest.param(_diff("pytest.ini", " [pytest]", "-addopts = -q", "+addopts = -q "
                       "--ignore=tests/test_payments.py"),
                 "`--ignore=tests/test_payments.py` leaves tests out of the run",
                 id="tests left out of the run"),
    pytest.param(_diff("requirements-dev.txt", "-mypy==1.11.2", " pytest==8.3.3"),
                 "the check tool `mypy` was removed", id="a check tool removed"),
    pytest.param(_diff("package.json", "-    \"eslint\": \"^9.2.0\",", "+    \"eslint\": \"^8.57.0\","),
                 "`eslint` was moved back from 9.2.0 to 8.57.0", id="a JavaScript linter back"),
    pytest.param(_diff(".github/workflows/ci.yml", "       - run: pytest -q",
                       "+        continue-on-error: true"), "a step was made non-blocking",
                 id="a CI step made non-blocking"),
    pytest.param(_diff("azure-pipelines.yml", "   - script: pip install -r requirements.txt",
                       "-  - script: ruff check .", "   - script: pytest"),
                 "the step that ran `ruff` was removed", id="a CI gate step removed"),
    pytest.param(_diff(".gitlab-ci.yml", "-  script: mypy src", "+  script: mypy src || true"),
                 "a step was made non-blocking", id="a CI step told to fail softly"),
    pytest.param(_diff("tests/test_payments.py", " import pytest", "+@pytest.mark.skip",
                       " def test_refund():"), "1 test(s) told not to run",
                 id="a test skipped"),
])
def test_each_way_of_loosening_a_check_is_read_and_said(diff, words):
    said = " | ".join(loosened.said(diff))
    assert words in said, said


@pytest.mark.parametrize("diff", [
    pytest.param(_diff("pyproject.toml", " dependencies = [", "+    \"httpx>=0.27\",", " ]"),
                 id="a dependency added"),
    pytest.param(_diff("requirements-dev.txt", "-ruff==0.6.9", "+ruff==0.7.1"),
                 id="the linter moved forward"),
    pytest.param(_diff("ruff.toml", " [lint]", "-select = [\"E\", \"F\"]",
                       "+select = [\"E\", \"F\", \"S\"]"), id="a rule family selected"),
    pytest.param(_diff("ruff.toml", " [lint]", " ignore = [", "-    \"E501\",", " ]"),
                 id="an ignore taken back"),
    pytest.param(_diff("pyproject.toml", " [tool.coverage.report]", "-fail_under = 75",
                       "+fail_under = 90"), id="a minimum raised"),
    pytest.param(_diff(".github/workflows/ci.yml", "       - run: pytest -q",
                       "+      - run: mypy src"), id="a CI step added"),
    pytest.param(_diff("ruff.toml", "-# old comment", "+# a comment about why S is selected"),
                 id="a comment edited"),
    pytest.param(_diff("src/app.py", "+    ignore = [\"x\"]", "+    strict = False"),
                 id="code that happens to look like configuration"),
    pytest.param(_diff("requirements-dev.txt", "-ruff==0.6.9"
                       ) + _diff("pyproject.toml", " [project.optional-dependencies]",
                                 "+dev = [\"ruff==0.6.9\"]"),
                 id="the linter moved from one dependency file to another"),
])
def test_a_change_that_only_edits_those_files_is_not_held(diff):
    assert loosened.of_diff(diff) == [], loosened.said(diff)


# ── the merge ──────────────────────────────────────────────────────────────────────────────────

def _passed() -> RunResult:
    return RunResult(ticket_id="7", state="validating", validations=[
        ValidationResult(name="test", command="pytest", exit_code=0, passed=True)])


def test_a_diff_whose_empty_lines_lost_their_space_is_read_like_any_other():
    """git writes a space before an unchanged empty line, and some producers of a diff strip it."""
    diff = ("diff --git a/pyproject.toml b/pyproject.toml\n--- a/pyproject.toml\n"
            "+++ b/pyproject.toml\n@@ -1,4 +1,4 @@\n [tool.ruff.lint]\n\n"
            "-ignore = []\n+ignore = [\"E501\"]\n")
    stripped = loosened.said(diff)
    assert stripped and stripped == loosened.said(diff.replace("\n\n", "\n \n"))



@pytest.mark.parametrize("policy", ["auto", "human"])
def test_a_change_that_loosens_never_merges_by_itself_whatever_the_policy(policy):
    manifest = Manifest(merge_policy=policy, review_mode="advisory")
    clean = _passed()
    loose = clean.model_copy(update={"checks_loosened": loosened.said(THE_CHANGE_THAT_MERGED)})
    assert merge_policy.should_auto_merge(manifest, loose) is False
    assert merge_policy.should_auto_merge(manifest, clean) is (policy == "auto")


def test_the_merge_decided_again_after_a_re_review_still_reads_it():
    """A re-review asks the merge again with what the first decision read (K8): the loosening is
    one of those inputs, or a fresh reading would merge it."""
    loose = _passed().model_copy(update={"checks_loosened": ["`ruff.toml`: x"]})
    assert loose.decision_inputs()["checks_loosened"] == ["`ruff.toml`: x"]


def test_the_hold_is_declared_where_the_pull_request_must_say_it():
    assert merge_policy.HOLDS_THE_MERGE["checks_loosened"] == "checks_loosened"


def test_the_paragraph_says_each_check_and_who_decides():
    said = loosened.reason(loosened.said(THE_CHANGE_THAT_MERGED))
    assert said.startswith("**This change loosens the project's own checks**")
    assert "whatever the merge policy says" in said
    assert "- `ruff.toml`: `S603` was added to `ignore`" in said
    assert "- `requirements-dev.txt`: the check tool `ruff` was moved back" in said
    assert loosened.reason([]) == ""


# ── the repair is part of the change's record ──────────────────────────────────────────────────

def test_a_workspace_repair_is_said_in_the_pull_request_and_on_the_cards_record(tmp_path):
    """WHAT FAILED, WHAT WAS CHANGED, WHICH PULL REQUEST: the repair that loosened the checks was
    a line in a job's journal, and the product owner, asked what had happened, could not say."""
    from types import SimpleNamespace

    from beeverforge.contracts import JobState
    from beeverforge.contracts.run import HandedBack, SetupRepair
    from beeverforge.lifecycle import handed_back
    from beeverforge.lifecycle.story import story

    repair = SetupRepair(command="pip install -r requirements-dev.txt", exit_code=1,
                         changed=["requirements-dev.txt", "ruff.toml"], head="0123456789abcdef")
    pr = "https://forge.example/acme/podbeam/pull/7"
    result = _passed().model_copy(update={
        "setup_repair": repair, "pr_url": pr,
        "handed_back": [HandedBack(state=JobState.PR_OPEN, reason="")]})

    said = repair.said(pr_url=pr)
    assert said == ("The card's workspace could not be prepared: `pip install -r "
                    "requirements-dev.txt` failed (exit 1) before any work began. The builder's "
                    "one repair pass changed `requirements-dev.txt`, `ruff.toml` (commit "
                    "`0123456789ab`), and those changes are part of " + pr + ".")
    facts = handed_back.the_repair(result)["setup_repair"]
    assert facts["command"] == "pip install -r requirements-dev.txt"
    assert facts["changed"] == ["requirements-dev.txt", "ruff.toml"]
    assert facts["pr_url"] == pr and facts["said"] == said
    assert handed_back.the_repair(_passed()) == {}

    rows = [SimpleNamespace(seq=1, ts="2026-01-05T10:00:00Z", event="pr_opened", by="the box",
                            to_state="waiting_on_a_person", why="",
                            facts={"pr_url": pr, "setup_repair": facts})]
    told = story(SimpleNamespace(rows=rows), card="7")
    assert "`pip install -r requirements-dev.txt` failed (exit 1)" in told.pull_request.said
    assert told.pull_request.link == pr


def test_the_pull_requests_body_says_the_repair():
    from beeverforge.contracts.run import SetupRepair
    from tests.test_a_gate_that_holds_says_so_where_the_person_decides import _body

    body = _body({"setup_repair": SetupRepair(command="npm ci", exit_code=1,
                                              changed=["package-lock.json"], head="abc")}, {})
    assert "`npm ci` failed (exit 1)" in body and "`package-lock.json`" in body
    assert "part of this pull request" in body


# ── a push to a merge already armed ────────────────────────────────────────────────────────────

class _LooseningRepairAgent:
    """A CI repair that makes the pipeline green the cheapest way: the failing rule ignored."""

    def execute(self, *, sandbox, workspace, context):
        from beeverforge.contracts import AgentRunResult

        return AgentRunResult(ok=True)

    def repair(self, *, sandbox, workspace, context, failure_log):
        from beeverforge.contracts import AgentRunResult

        (workspace.path / "ruff.toml").write_text("[lint]\nselect = [\"E\", \"S\"]\n"
                                                  "ignore = [\"E501\", \"S603\"]\n")
        return AgentRunResult(ok=True, summary="the lint failure is gone", cost_usd=0.02,
                              actions=["Edit: ruff.toml"])


def test_a_ci_repair_that_loosens_a_check_disarms_the_armed_merge_and_holds(repo, tmp_path):
    from beeverforge.contracts import JobState
    from tests.test_walking_skeleton import FakeForge, FakeTracker, _git, _runner, _sizing_ticket_id

    (repo / "ruff.toml").write_text("[lint]\nselect = [\"E\", \"S\"]\nignore = [\"E501\"]\n")
    _git(["add", "-A"], repo)
    _git(["commit", "-m", "lint config"], repo)
    _git(["push", "origin", "main"], repo)
    _git(["checkout", "-b", "beeverforge/8"], repo)
    (repo / "app.py").write_text("x = 1\n")
    _git(["add", "-A"], repo)
    _git(["commit", "-m", "wip"], repo)
    _git(["push", "-u", "origin", "beeverforge/8"], repo)
    _git(["checkout", "main"], repo)
    _git(["branch", "-D", "beeverforge/8"], repo)
    forge = FakeForge()
    runner = _runner(repo, FakeTracker(_sizing_ticket_id("#8")),
                     Manifest(validate={"test": "true"}), tmp_path,
                     agent=_LooseningRepairAgent(), forge=forge)

    result = runner.repair_ci("#8", "CI failed: ruff S603", pr_url="https://forge/pr/1")

    assert result.state is JobState.ON_HOLD, result.note
    assert forge.auto_merge_disabled is True
    assert "`S603` was added to `ignore`" in (result.note or "")
    assert result.checks_loosened, "the hold does not carry what was loosened"


class _LooseningBuilder:
    """A builder whose change, beside the feature, puts a lint rule on the ignore list."""

    def execute(self, *, sandbox, workspace, context):
        from beeverforge.contracts import AgentRunResult

        (workspace.path / "feature.py").write_text("X = 1\n")
        (workspace.path / "ruff.toml").write_text("[lint]\nselect = [\"E\", \"S\"]\n"
                                                  "ignore = [\"E501\", \"S603\"]\n")
        return AgentRunResult(ok=True, summary="the feature", cost_usd=0.01)

    def repair(self, *, sandbox, workspace, context, failure_log):
        from beeverforge.contracts import AgentRunResult

        return AgentRunResult(ok=True)


def test_a_run_whose_change_loosens_a_check_opens_its_pull_request_for_a_person(repo, tmp_path):
    from beeverforge.contracts import AcceptanceCriterion, JobState, Ticket
    from tests.test_walking_skeleton import FakeForge, FakeTracker, _git, _runner

    (repo / "ruff.toml").write_text("[lint]\nselect = [\"E\", \"S\"]\nignore = [\"E501\"]\n")
    _git(["add", "-A"], repo)
    _git(["commit", "-m", "lint config"], repo)
    _git(["push", "origin", "main"], repo)
    forge = FakeForge()
    ticket = Ticket(id="#1", title="add feature", objective="add a feature", repo="o/app",
                    acceptance_criteria=[AcceptanceCriterion(text="feature.py exists")])
    runner = _runner(repo, FakeTracker(ticket),
                     Manifest(validate={"test": "true"}, merge_policy="auto",
                              review_mode="advisory"),
                     tmp_path, agent=_LooseningBuilder(), forge=forge)

    result = runner.run("#1")

    assert result.state is JobState.PR_OPEN, result.note
    assert result.checks_loosened == [
        "`ruff.toml`: `S603` was added to `ignore`, so the check no longer looks at it"]
    assert not forge.merged and forge.merge_calls == 0, "it merged with nobody asked"
    assert "`S603` was added to `ignore`" in forge.opened["body"]
