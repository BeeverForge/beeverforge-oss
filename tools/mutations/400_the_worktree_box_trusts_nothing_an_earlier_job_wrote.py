"""#400, proven by breaking it — the worktree box starts a job with no credential in reach of
what an earlier job wrote in the repository.

THE CLAIMS:

  1. **Every fetch runs in a repository of the host's own** (`host_fetch.bring_a_branch_in`): the
     branch a resume or a review starts from, and the forge's base a new job is cut from. An
     earlier job's `insteadOf` gets nothing, and no helper is asked for the forge's credential.
  2. **Its objects go into the job's repository, and nothing of that repository is lost**: one
     pack of what it lacks, and no maintenance over borrowed objects. A shallow and a partial
     clone still start a job.
  3. **Every other git call of the box runs in the workload's environment**, with `box.env`'s
     names, so a program the configuration names never sees the worker's credentials.

The guard is `tests/test_the_worktree_box_trusts_nothing_an_earlier_job_wrote_in_the_repository.py`,
real git with real planted hooks and configuration, and two loopback https servers.
"""

TEST = "tests/test_the_worktree_box_trusts_nothing_an_earlier_job_wrote_in_the_repository.py"

BOX = "beeverforge/adapters/sandbox/worktree.py"
FETCH = "beeverforge/adapters/sandbox/host_fetch.py"


def _t(name: str) -> str:
    return f"{TEST}::{name}"


PLANTED = _t("test_a_job_starts_from_the_forge_and_no_planted_program_sees_a_credential")
CREDENTIAL = _t("test_the_credential_goes_to_the_forge_whatever_an_earlier_job_rewrote")
HELPER = _t("test_a_helper_the_deployment_set_is_not_asked_for_the_forges_credential")
DECLARED = _t("test_a_name_box_env_declares_reaches_the_filter_that_writes_the_files")
KEPT = _t("test_only_what_the_repository_lacks_is_sent_and_its_own_objects_stay")
SHORT = _t("test_a_clone_made_short_still_starts_a_job_from_the_forge")
ORIGIN = _t("test_with_no_forge_url_the_branch_comes_from_the_origin_the_repository_names")

MUTATIONS = [
    # ── 1. the fetch ───────────────────────────────────────────────────────────────────────────
    ("the fetch runs in the job's repository again, reading what an earlier job wrote", FETCH,
     '                "-C", str(own), "fetch", "-q"',
     '                "-C", str(git_dir), "fetch", "-q"',
     CREDENTIAL),
    ("a helper the deployment set is asked for the forge's credential", FETCH,
     "               else gitcredential.cleared_for(target, _own_configuration_only(scratch)))",
     "               else _own_configuration_only(scratch))", HELPER),
    ("the person's own door is sent to a remote named `origin` in a repository that has none", BOX,
     '            branch, git_dir=self._git_dir, target=remote_url or self._origin or "origin",',
     '            branch, git_dir=self._git_dir, target=remote_url or "origin",', ORIGIN),
    ("a resume starts from the branch's tip but leaves no `origin/<branch>` saying so", BOX,
     '        rc, out = _run(["git", "-C", str(repo_path), "update-ref",\n'
     '                        f"refs/remotes/origin/{branch}", commit])',
     '        rc, out = 0, ""', PLANTED),

    # ── 2. the objects ─────────────────────────────────────────────────────────────────────────
    ("a fetch starts maintenance over the job's objects with the host's four refs", FETCH,
     '"-c", "gc.auto=0", "-c", "maintenance.auto=false",', "", KEPT),
    ("the repository is told nothing it holds, so the whole history is sent each time", BOX,
     "            have=[_tip(repo_path, ref) for ref in (",
     "            have=[] and [_tip(repo_path, ref) for ref in (",
     KEPT),
    ("a shallow clone's history is walked past its end", FETCH,
     "        _where_its_history_ends(git_dir, own)\n        _where_its_missing",
     "        _where_its_missing",
     SHORT),
    ("a partial clone's missing version is asked of nobody", FETCH,
     "        _where_its_missing_objects_are(git_dir, own, target, run=run, redact=redact, "
     "env=env)\n        known",
     "        known", SHORT),

    # ── 3. every other call ────────────────────────────────────────────────────────────────────
    ("a git call given no environment runs in the worker's whole one", BOX,
     "    base = _scrubbed_env() if env is None else env\n",
     "    base = os.environ if env is None else env\n",
     _t("test_a_git_call_given_no_environment_has_no_credential")),
    ("the box's add runs in the worker's whole environment", BOX,
     '    env = {k: v for k, v in _scrubbed_env(keep).items() if k != "LANGUAGE"}',
     '    env = {k: v for k, v in os.environ.items() if k != "LANGUAGE"}', PLANTED),
    ("the box's add loses the names `box.env` declares", BOX,
     # RE-PINNED 2026-12-19 (#454): back at the method's own indent
     "        rc, out = _run([\"git\", \"-C\", str(repo_path), *add],\n"
     "                       env=_in_gits_own_words(self.extra_env))",
     "        rc, out = _run([\"git\", \"-C\", str(repo_path), *add],\n"
     "                       env=_in_gits_own_words())", DECLARED),
    ("the reset onto the forge's base loses the names `box.env` declares", BOX,
     '            rc, out = _run(["git", "-C", wp, "reset", "--hard", "--quiet", base],\n'
     "                           env=_scrubbed_env(self.extra_env))",
     '            rc, out = _run(["git", "-C", wp, "reset", "--hard", "--quiet", base])', DECLARED),
]
