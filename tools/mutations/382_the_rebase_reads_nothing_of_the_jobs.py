"""#382 (and the rebase half of #400), proven by breaking it — the rebase before a merge reads
nothing a job wrote in its git directory.

Run:  .venv/bin/python tools/mutate.py tools/mutations/382_the_rebase_reads_nothing_of_the_jobs.py

THE CLAIMS, each held by a row:
  1. **Neither box fetches or rebases in the repository the job can write.** The host does both in
     a repository of its own, so no planted hook, program or address is met with the credential.
  2. **The replay reads the host's own configuration alone**, not the worker's user's either, which
     a job on the worktree box can write.
  3. **The container box is frozen for the host's half.**
  4. **The box moves the workspace with hooks and fsmonitor off**, refuses a change that is not
     committed and an untracked file in the way, and does not take a stale index for a change.
  5. **"rebased" means the job's branch is at the replayed commit**, read back as data.
  6. **A helper a deployment set through the environment is not asked** for the forge's credential.
  7. **A shallow clone's boundary is carried over**, and what a partial clone was never sent is
     asked of the forge, with the forge's token in no file.
  8. **A base's name is resolved on the host without opening its commit**, which git would fetch
     through a program the job named.

The guard is real git on both boxes, with real hooks and a real planted configuration, a decoy
repository and a loopback https server as the addresses a job rewrites the forge to.
"""

TEST = "tests/test_a_rebase_before_merge_never_reads_what_the_job_wrote_in_its_git_directory.py"

BOX = "beeverforge/adapters/sandbox/worktree.py"
CONTAINER = "beeverforge/adapters/sandbox/container.py"
FETCH = "beeverforge/adapters/sandbox/host_fetch.py"
PUSH = "beeverforge/adapters/sandbox/host_push.py"
BASE_RED = "beeverforge/orchestrator/base_red.py"


def _t(name: str) -> str:
    return f"{TEST}::{name}"


PLANTED = _t("test_the_rebase_takes_the_forges_base_and_runs_nothing_the_job_planted")
CREDENTIAL = _t("test_the_credential_goes_to_the_forge_whatever_the_job_rewrote")
NO_FILE = _t("test_what_a_partial_clone_misses_is_asked_for_with_the_credential_in_no_file")
FROZEN = _t("test_the_container_is_frozen_for_the_hosts_half_and_no_host_git_starts_in_the_clone")


def _in_place(run: str, where: str, indent: str) -> str:
    """The calls the rebase used to make, in the job's repository."""
    return (f'{indent}rc, out = {run}(gitpin.argv(["-C", str({where}), "fetch", "--", target,\n'
            f'{indent}                           base]))\n'
            f'{indent}if rc != 0:\n'
            f'{indent}    raise RuntimeError(f"fetch failed: {{_redact(out)}}")\n'
            f'{indent}{run}(["git", "-C", str({where}), "rebase", "FETCH_HEAD"])\n'
            f'{indent}status, commit = "in place", ""\n')


WORKTREES_CALL = (
    "            status, commit = rebase_in_the_hosts_own_repository(\n"
    "                git_dir=git_dir, branch=workspace.branch, base=base, target=target, "
    "run=_run,\n"
    "                redact=_redact, ambient_env=ambient_env)\n")
CONTAINERS_CALL = (
    "                status, commit = rebase_in_the_hosts_own_repository(\n"
    "                    git_dir=git_dir, branch=workspace.branch, base=base, target=target, "
    "run=_host,\n"
    "                    redact=_redact, ambient_env=ambient_env)\n")

MUTATIONS = [
    # ── 1. never in the job's repository ───────────────────────────────────────────────────────
    ("the worktree box fetches in the job's worktree again, credential in hand", BOX,
     WORKTREES_CALL, _in_place("_run", "workspace.path", " " * 12), CREDENTIAL),
    ("the worktree box rebases in the job's worktree again", BOX,
     WORKTREES_CALL, _in_place("_run", "workspace.path", " " * 12), PLANTED),
    ("the container box fetches in the mounted clone again, credential in hand", CONTAINER,
     CONTAINERS_CALL, _in_place("_host", "self._host_clone", " " * 16), CREDENTIAL),
    ("the container box rebases in the mounted clone again, hooks and all", CONTAINER,
     CONTAINERS_CALL, _in_place("_host", "self._host_clone", " " * 16), PLANTED),
    ("the fetch asks the job's repository what it holds, by a git run there", FETCH,
     '"-c", "core.alternateRefsCommand=true", ', "", FROZEN),
    ("with no forge URL the origin is the one the job's configuration names", BOX,
     "            target, git_dir, ambient_env = self._push_from(workspace, remote_url)\n"
     "            status,",
     "            target, git_dir, ambient_env = self._push_from(workspace, remote_url)\n"
     "            target = remote_url or _origin_of(workspace.path)\n"
     "            status,",
     _t("test_with_no_forge_url_the_base_is_read_from_the_origin_the_job_started_with")),

    # ── 2. the host's own configuration ────────────────────────────────────────────────────────
    ("the replay reads the worker's user's configuration", FETCH,
     "_as_the_bot(_own_configuration_only(scratch))",
     "_as_the_bot({**_own_configuration_only(scratch), **__import__('os').environ})",
     PLANTED),

    # ── 3. the freeze ──────────────────────────────────────────────────────────────────────────
    ("the container runs while the host reads the job's commits", CONTAINER,
     "            with self._frozen(workspace.branch) as git_dir:\n                status,",
     "            git_dir = self._host_clone / \".git\"\n            if True:\n"
     "                status,", FROZEN),
    ("a box that cannot be frozen is said to have failed a push", CONTAINER,
     "        with said_of_the_rebase():\n", "        if True:\n",
     _t("test_a_box_that_cannot_be_frozen_is_not_rebased")),

    # ── 4. the box's half ──────────────────────────────────────────────────────────────────────
    ("the box moves the workspace with the job's hooks on", FETCH,
     '    git = "git -c core.hooksPath=/dev/null -c core.fsmonitor="',
     '    git = "git -c core.fsmonitor="', PLANTED),
    ("the box moves the workspace through the job's fsmonitor", FETCH,
     '    git = "git -c core.hooksPath=/dev/null -c core.fsmonitor="',
     '    git = "git -c core.hooksPath=/dev/null"', PLANTED),
    ("a file only touched is taken for a change", FETCH,
     "{changed} --quiet HEAD --", "{git} diff-index --quiet HEAD --",
     _t("test_a_file_only_touched_since_the_commit_is_not_a_change")),
    ("a change that is not committed is carried over a rebase", FETCH,
     "{changed} --quiet HEAD --", "true",
     _t("test_a_change_that_is_not_committed_refuses_the_rebase_by_name")),
    # `--no-ext-diff` has no row: git 2.43 asks no program for `--quiet`, so the cut would survive
    # there. Cut by hand on git 2.50.1 (2026-12-19), both cases of that test fail on both boxes.
    ("an untracked file is overwritten by the base's", FETCH,
     "reset -q --keep", "reset -q --hard",
     _t("test_a_file_git_does_not_track_is_never_overwritten")),

    # ── 5. what "rebased" means ────────────────────────────────────────────────────────────────
    ("a box that says it moved the workspace is believed", FETCH,
     "    if at != commit:", "    if False:",
     _t("test_a_box_that_says_it_moved_the_workspace_and_did_not_is_not_believed")),
    ("a workspace off its branch is moved, and refused only then", FETCH,
     'command=(f"[ \\"$({git} symbolic-ref -q HEAD)\\" = {ref} ] || {{ "',
     'command=(f"true || {{ "',
     _t("test_a_workspace_off_its_branch_is_refused_and_never_called_rebased")),
    ("commits the job's repository never received are called rebased", FETCH,
     "        if rc != 0:\n            raise RuntimeError(\n"
     "                f\"rebase failed: could not write",
     "        if False:\n            raise RuntimeError(\n"
     "                f\"rebase failed: could not write",
     _t("test_objects_the_host_cannot_write_refuse_the_rebase_by_name")),
    ("a branch already on the base is replayed all the same", FETCH,
     '            return "up_to_date", ""', "            pass",
     _t("test_a_branch_already_on_the_base_is_left_alone")),

    # ── 6. the credential ──────────────────────────────────────────────────────────────────────
    ("a helper the deployment set is asked for the forge's credential", FETCH,
     "dict(env) if ambient_env is not None else gitcredential.cleared_for(target, env)",
     "dict(env)",
     _t("test_a_helper_the_deployment_set_is_not_asked_for_the_forges_credential")),

    # ── 7. a clone made short ──────────────────────────────────────────────────────────────────
    # in `host_push` since #400: the push needs it too
    ("a shallow clone's history is walked past its end", PUSH,
     "        _where_its_history_ends(git_dir, own)\n", "",
     _t("test_a_shallow_clone_is_rebased_and_one_that_lost_its_boundary_says_so")),
    ("a partial clone's missing version is asked of nobody", FETCH,
     '        for key, value in (("url", target), ("promisor", "true")):',
     "        for key, value in ():",
     _t("test_a_partial_clone_is_rebased_over_a_version_it_never_received")),
    ("the replay is not told where to ask for what a partial clone misses", FETCH,
     "mine = _reaching(target, _as_the_bot(_own_configuration_only(scratch)), git_dir=git_dir,\n"
     "                         ambient_env=ambient_env)",
     "mine = _as_the_bot(_own_configuration_only(scratch))",
     _t("test_a_partial_clone_is_rebased_over_a_version_it_never_received")),
    ("the forge's token is written to the host's repository for a partial clone", FETCH,
     "        rc, _ = git(own, \"merge-base\", \"--is-ancestor\", _BASE, commit)\n",
     "        git(own, \"config\", \"remote.forge.url\", target)\n"
     "        rc, _ = git(own, \"merge-base\", \"--is-ancestor\", _BASE, commit)\n", NO_FILE),
    ("the replay's own asking shows the token to a helper the deployment set", FETCH,
     "mine = _reaching(target, _as_the_bot(_own_configuration_only(scratch)), git_dir=git_dir,\n"
     "                         ambient_env=ambient_env)",
     "mine = _reaching(target, _as_the_bot(_own_configuration_only(scratch)), git_dir=git_dir,\n"
     "                         ambient_env=env)", NO_FILE),

    # ── 8. a name resolved after the job ───────────────────────────────────────────────────────
    ("the host opens the commit a base's name stands for, in the job's checkout", BASE_RED,
     '["git", "rev-parse", "--verify", "--quiet", name]',
     '["git", "rev-parse", "--verify", "--quiet", name + "^{commit}"]',
     "tests/test_box_prove_remembers_which_tests_are_red_on_base.py"
     "::test_resolving_a_branch_after_a_job_runs_no_program_the_job_named"),
]
