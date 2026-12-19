"""#400, proven by breaking it — what a job wrote in a repository never reaches the platform's own
git there: the cache's, the local forge's, and a proposal's.

THE CLAIMS:

  1. **A snapshot has its own git configuration** (`repo_cache._link_or_copy`): only the objects and
     the working files are hardlinks of the master's. A master an earlier version shared is cloned
     again, once, and what is asked of a served tree is asked with no credential.
  2. **The local forge's git holds no credential of the worker's**, and the diff a pull request is
     judged by is written by git.
  3. **A proposal is committed with no hook and no credential, and pushed from a repository of the
     host's own**, from a shallow checkout too.

The guard is `tests/test_what_a_job_writes_in_a_repository_never_reaches_the_platforms_git.py`.
"""

TEST = "tests/test_what_a_job_writes_in_a_repository_never_reaches_the_platforms_git.py"

CACHE = "beeverforge/runtime/repo_cache.py"
LOCAL = "beeverforge/adapters/forge/local.py"
PROPOSAL = "beeverforge/onboarding/propose_manifest.py"
PUSH = "beeverforge/adapters/sandbox/host_push.py"


def _t(name: str) -> str:
    return f"{TEST}::{name}"


SHARED = _t("test_a_snapshot_shares_the_objects_and_the_files_and_nothing_else_of_git")
REWRITE = _t("test_a_rewrite_a_job_wrote_in_the_served_checkout_never_reaches_the_masters_fetch")
EARLIER = _t("test_a_master_whose_configuration_an_earlier_version_shared_is_cloned_again_once")
SERVED = _t("test_a_program_named_in_the_served_checkout_neither_sees_a_credential_nor_says_it_is_"
            "clean")
FORGE = _t("test_the_local_forge_hands_no_credential_to_what_a_job_planted")
DIFF = _t("test_the_diff_a_pull_request_is_judged_by_is_the_commits_own")
PROPOSED = _t("test_a_proposal_reaches_the_forge_and_runs_no_hook_the_proof_left")
CREDENTIAL = _t("test_a_proposals_credential_goes_to_the_forge_whatever_the_proof_rewrote")
REPLACED = _t("test_a_checkout_whose_git_directory_was_replaced_is_not_pushed")

MUTATIONS = [
    # ── 1. the cache ───────────────────────────────────────────────────────────────────────────
    ("the master's configuration is linked into the snapshot again", CACHE,
     "copy_function=_link_or_copy(master))", "copy_function=os.link)", SHARED),
    ("the objects are copied into each snapshot too", CACHE,
     ' and not source.startswith(shared):', ":", SHARED),
    ("a rewrite written in the served checkout is the master's, and nothing looks for it", CACHE,
     "        if source.startswith(f\"{git_dir}{os.sep}\") and not source.startswith(shared):\n"
     "            return shutil.copy2(source, target)\n        return os.link(source, target)\n\n"
     "    return take\n\n\ndef _a_snapshot_holds_its_configuration(master: Path) -> bool:\n",
     "        return os.link(source, target)\n\n    return take\n\n\n"
     "def _a_snapshot_holds_its_configuration(master: Path) -> bool:\n    return False\n",
     REWRITE),
    ("the whole cache keeps a master an earlier version shared", CACHE,
     "                and not _a_snapshot_holds_its_configuration(master)\n"
     "                and self._reset(",
     "                and self._reset(", EARLIER),
    ("the sparse cache keeps a master an earlier version shared", CACHE,
     "                and not _a_snapshot_holds_its_configuration(master)):",
     "                ):", EARLIER),
    ("every master is cloned again at every sync", CACHE,
     ".stat().st_nlink > 1\n    except", ".stat().st_nlink > 0\n    except", EARLIER),
    ("the served tree is asked in the worker's whole environment", CACHE,
     "                   base=_scrubbed_env())", "                   base=None)", SERVED),
    ("the program a job named says whether the served tree is clean", CACHE,
     '"-c", "core.fsmonitor=", "status"', '"status"', SERVED),

    # ── 2. the local forge ─────────────────────────────────────────────────────────────────────
    ("the local forge's git runs in the worker's whole environment", LOCAL,
     '                                  **{"env": _scrubbed_env(), **how})',
     "                                  **how)", FORGE),
    ("the side that receives a push on this machine holds the worker's credentials", PUSH,
     "    env = _scrubbed_env()\n    env.update({", "    env = dict(os.environ)\n    env.update({",
     _t("test_a_push_to_a_repository_on_this_machine_hands_its_hooks_no_credential")),
    ("a program writes the diff a pull request is judged by", LOCAL,
     '_AS_COMMITTED = ("--no-ext-diff", "--no-textconv")', '_AS_COMMITTED = ("--no-textconv",)',
     DIFF),
    ("a textconv writes the diff a pull request is judged by", LOCAL,
     '_AS_COMMITTED = ("--no-ext-diff", "--no-textconv")', '_AS_COMMITTED = ("--no-ext-diff",)',
     DIFF),
    ("a change's identity is taken from what a program wrote", LOCAL,
     '        diff = self._git("diff", *_AS_COMMITTED, ',
     '        diff = self._git("diff", ', DIFF),

    # ── 3. a proposal ──────────────────────────────────────────────────────────────────────────
    ("a proposal is pushed from the checkout again, credential in hand", PROPOSAL,
     "    rc, out = _push(checkout, branch, clone_url)\n",
     '    rc, out = _git(gitpin.pinned(["push", "--force", "-u", "--", clone_url, branch]),\n'
     "                   cwd=checkout)\n", CREDENTIAL),
    ("a proposal runs the hooks the proof left", PROPOSAL,
     "    return _git([*gitpin.HOOKLESS, *args], cwd=checkout, env=_scrubbed_env())",
     "    return _git(args, cwd=checkout, env=_scrubbed_env())", PROPOSED),
    ("a proposal is committed with the worker's whole environment", PROPOSAL,
     "    return _git([*gitpin.HOOKLESS, *args], cwd=checkout, env=_scrubbed_env())",
     "    return _git([*gitpin.HOOKLESS, *args], cwd=checkout)", PROPOSED),
    ("a git directory that was replaced is pushed from", PROPOSAL,
     "    if git_dir.is_symlink() or not git_dir.is_dir():\n        return 1, f",
     "    if False:\n        return 1, f", REPLACED),
    ("a push shows the credential to a helper the deployment set", PUSH,
     "    return env if ambient_env is not None else gitcredential.cleared_for(target, env)",
     "    return env", CREDENTIAL),
    ("a push from a shallow checkout walks its history past its end", PUSH,
     "        _where_its_history_ends(git_dir, own)\n", "", PROPOSED),
]
