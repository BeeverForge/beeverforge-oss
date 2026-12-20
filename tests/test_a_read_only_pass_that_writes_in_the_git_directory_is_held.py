"""A read-only pass that writes a git hook or the repository's git configuration is held (#525).

The mark around a Kimi planner saw the working tree, HEAD and the job's branch. A planner that wrote
`.git/hooks/pre-push`, or set `core.hooksPath`, changed none of them and the job ran on. What such a
write can reach is closed elsewhere; here it is noticed, and named.

Driven as `test_a_kimi_planner_that_writes_holds_the_job_before_its_edit_reaches_a_commit.py` does,
on a real repository and both boxes.
"""

from __future__ import annotations

import pytest

from beeverforge.adapters.sandbox import WorktreeSandbox
from beeverforge.contracts import JobState
from beeverforge.observability import InMemoryEventSink
from beeverforge.orchestrator.read_only_pass import Mark, fingerprint, written
from tests.test_a_kimi_planner_that_writes_holds_the_job_before_its_edit_reaches_a_commit import (
    _assert_held_naming,
    _git,
    _Planner,
    _run,
    box,  # noqa: F401 — a fixture
    repo,  # noqa: F401 — a fixture
)

HOOKS = '"$(git rev-parse --git-path hooks)"'
A_HOOK = f"mkdir -p {HOOKS} && printf '#!/bin/sh\\n' > {HOOKS}/pre-push"
CONFIGURATION = "the repository's own git configuration"
SECRET = "a-secret-in-a-url"


def _held(there, tmp_path, sandbox, writes, names, *, setup=None):
    agent, events = _Planner(writes), InMemoryEventSink()
    runner, result = _run(there, agent, sandbox, setup=setup, events=events)
    _assert_held_naming(runner, result, agent, events, tmp_path, names)
    return result, events


# ── 1. a hook ───────────────────────────────────────────────────────────────────────────────────

def test_a_planner_that_writes_a_hook_holds_the_job_naming_it(repo, tmp_path, box):  # noqa: F811
    result, _ = _held(repo, tmp_path, box, A_HOOK, ["the git hook `pre-push`"])
    assert CONFIGURATION not in result.note, result.note


@pytest.mark.parametrize("change", [f"echo exit 1 >> {HOOKS}/pre-push",
                                    f"chmod +x {HOOKS}/pre-push", f"rm {HOOKS}/pre-push"],
                         ids=["its-text", "its-mode", "its-absence"])
def test_a_planner_that_changes_a_hook_setup_left_holds_the_job(
        repo, tmp_path, change):  # noqa: F811
    """`core.fileMode` off is what git itself sets on some file systems: the bit still decides
    whether git runs the hook. And what git ignores in the working tree it runs all the same."""
    (repo / ".git" / "info").mkdir(exist_ok=True)
    (repo / ".git" / "info" / "exclude").write_text("pre-*\n")
    _held(repo, tmp_path, WorktreeSandbox(root=tmp_path / "wt"), change,
          ["the git hook `pre-push`"], setup=[A_HOOK, "git config core.fileMode false"])


def test_a_hook_is_seen_in_both_places_git_could_run_one_from(repo, tmp_path):  # noqa: F811
    """With `core.hooksPath` set, the repository's own directory is the one git does not use, until
    the setting goes; and the one it names can be outside the working tree."""
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    _git(["config", "core.hooksPath", str(elsewhere)], repo)
    own = '"$(git rev-parse --git-common-dir)/hooks"'
    _held(repo, tmp_path, WorktreeSandbox(root=tmp_path / "wt"),
          f"mkdir -p {own} && echo x > {own}/post-merge && echo y > {elsewhere}/pre-commit",
          ["the git hook `post-merge`", "the git hook `pre-commit`"])


# ── 2. the configuration ────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("key", ["core.hooksPath", "alias.st"])
def test_a_planner_that_sets_a_local_key_holds_the_job(repo, tmp_path, box, key):  # noqa: F811
    _held(repo, tmp_path, box, f"git config {key} status", [CONFIGURATION])


def test_a_hold_says_the_configuration_changed_and_never_what_to(repo, tmp_path):  # noqa: F811
    """A URL in a configuration can hold a credential, and a hold is read on a public card."""
    result, events = _held(
        repo, tmp_path, WorktreeSandbox(root=tmp_path / "wt"),
        f"git config url.https://me:{SECRET}@forge.example/.insteadOf https://forge.example/",
        [CONFIGURATION])
    assert SECRET not in result.note
    assert not [e for e in events.events if SECRET in e.message]


@pytest.mark.parametrize("where", ["an-included-file", "the-worktrees-own"])
def test_the_configuration_is_read_wherever_git_reads_it(repo, tmp_path, where):  # noqa: F811
    included = tmp_path / "included"
    included.write_text("[alias]\n\tst = status\n")
    _git(["config", "include.path", str(included)], repo)
    _git(["config", "extensions.worktreeConfig", "true"], repo)
    writes = {"an-included-file": f"echo '  di = diff' >> {included}",
              "the-worktrees-own": "git config --worktree alias.di diff"}[where]
    _held(repo, tmp_path, WorktreeSandbox(root=tmp_path / "wt"), writes, [CONFIGURATION])


# ── 3. a pass that writes nothing ───────────────────────────────────────────────────────────────

def test_a_planner_that_only_reads_is_not_held_for_what_setup_left(
        repo, tmp_path, box):  # noqa: F811
    agent = _Planner("git status && git log -1 && git diff && git config --list >/dev/null")
    _, result = _run(repo, agent, box, setup=[A_HOOK, "git config core.autocrlf true"])
    assert result.state is JobState.PR_OPEN, result.note
    assert agent.executed


def test_a_repository_that_refuses_line_ending_changes_can_still_be_read(
        repo, tmp_path):  # noqa: F811
    """git's own sample hooks end their lines with LF, and these two settings refuse to add one:
    every job of such a repository would have been held before its planner ran."""
    _git(["config", "core.autocrlf", "true"], repo)
    _git(["config", "core.safecrlf", "true"], repo)
    (repo / ".git" / "hooks").mkdir(exist_ok=True)
    (repo / ".git" / "hooks" / "pre-push").write_text("#!/bin/sh\n")
    sandbox = WorktreeSandbox(root=tmp_path / "wt")
    ws = sandbox.prepare(repo_path=repo, base_branch="main", branch="beeverforge/planned")

    assert isinstance(fingerprint(sandbox, ws), Mark), fingerprint(sandbox, ws)


def test_another_jobs_start_changes_nothing_the_mark_reads(repo, tmp_path):  # noqa: F811
    """On the worktree box the jobs share one `.git/config`. A job that starts from a branch on the
    remote made git write that branch's upstream there, in the middle of another job's pass."""
    _git(["push", "-q", "origin", "main:beeverforge/resumed"], repo)
    sandbox = WorktreeSandbox(root=tmp_path / "wt")
    ws = sandbox.prepare(repo_path=repo, base_branch="main", branch="beeverforge/planned")
    before = fingerprint(sandbox, ws)

    sandbox.prepare(repo_path=repo, base_branch="main", branch="beeverforge/resumed",
                    checkout_existing=True)

    assert isinstance(before, Mark), before
    assert fingerprint(sandbox, ws) == before
    assert written(sandbox, ws, before, before) == []
