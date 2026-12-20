"""#400, proven by breaking it — what a job wrote in a repository never reaches the platform's own
git there: the cache's, the local forge's, and a proposal's.

THE CLAIMS:

  1. **A snapshot has its own git configuration** (`repo_cache._link_or_copy`): only the objects and
     the working files are hardlinks of the master's, and `objects/info`'s metadata is copied. A
     master an earlier version shared is cloned again, once, even when a rewrite broke the link and
     left the planted keys at nlink 1, and what is asked of a served tree is asked with no
     credential.
  2. **The local forge's git holds no credential of the worker's**, its status is not told what
     changed by a program a job named, and the diff a pull request is judged by is written by git.
  3. **A proposal is committed with no hook and no credential, and pushed from a repository of the
     host's own**, from a shallow checkout too.
  4. **The history the onboarding reads** runs any program its configuration names in the
     workload's scrubbed environment.

The guard is `tests/test_what_a_job_writes_in_a_repository_never_reaches_the_platforms_git.py`.
"""

TEST = "tests/test_what_a_job_writes_in_a_repository_never_reaches_the_platforms_git.py"

CACHE = "beeverforge/runtime/repo_cache.py"
LOCAL = "beeverforge/adapters/forge/local.py"
HISTORY = "beeverforge/onboarding/history.py"
PROPOSAL = "beeverforge/onboarding/propose_manifest.py"
PUSH = "beeverforge/adapters/sandbox/host_push.py"


def _t(name: str) -> str:
    return f"{TEST}::{name}"


SHARED = _t("test_a_snapshot_shares_the_objects_and_the_files_and_nothing_else_of_git")
REWRITE = _t("test_a_rewrite_a_job_wrote_in_the_served_checkout_never_reaches_the_masters_fetch")
EARLIER = _t("test_a_master_whose_configuration_an_earlier_version_shared_is_cloned_again_once")
UNMARKED = _t("test_a_master_cloned_before_the_configuration_was_copied_is_cloned_again_once")
OBJECT_INFO = _t("test_a_snapshot_copies_the_object_metadata_beside_the_objects")
SERVED = _t("test_a_program_named_in_the_served_checkout_neither_sees_a_credential_nor_says_it_is_"
            "clean")
FORGE = _t("test_the_local_forge_hands_no_credential_to_what_a_job_planted")
FSMONITOR = _t("test_a_job_planted_fsmonitor_cannot_hide_an_edit_the_local_forge_would_overwrite")
DIFF = _t("test_the_diff_a_pull_request_is_judged_by_is_the_commits_own")
HISTORY_READ = _t("test_the_history_of_a_checkout_runs_a_planted_program_with_no_credential")
PROPOSED = _t("test_a_proposal_reaches_the_forge_and_runs_no_hook_the_proof_left")
CREDENTIAL = _t("test_a_proposals_credential_goes_to_the_forge_whatever_the_proof_rewrote")
REPLACED = _t("test_a_checkout_whose_git_directory_was_replaced_is_not_pushed")
WORKTREE_CONFIG = _t("test_a_snapshot_copies_the_attributes_and_lfs_configuration_beside_its_git")
RESET_FILTER = _t("test_the_masters_reset_runs_a_filter_the_repository_names_with_no_credential")
CLONE_FILTER = _t("test_the_masters_clone_runs_a_filter_the_repository_names_with_no_credential")
CONFIG_ONLY = _t("test_the_caches_credentialed_calls_read_no_user_or_system_git_config")
SPARSE_FILTER = _t(
    "test_the_sparse_masters_checkout_runs_a_filter_the_repository_names_with_no_credential")
SPARSE_PARENT = _t(
    "test_the_sparse_masters_object_prefetch_covers_a_nested_cones_parent_directories")
HEAD_SCRUB = _t("test_the_head_the_cache_reads_is_read_in_the_scrubbed_environment")

MUTATIONS = [
    # ── 1. the cache ───────────────────────────────────────────────────────────────────────────
    ("the master's configuration is linked into the snapshot again", CACHE,
     "copy_function=_link_or_copy(master))", "copy_function=os.link)", SHARED),
    ("the objects are copied into each snapshot too", CACHE,
     "            if not source.startswith(shared) or source.startswith(object_metadata):\n",
     "            if True:\n", SHARED),
    ("the object metadata beside the objects is linked into the snapshot", CACHE,
     "            if not source.startswith(shared) or source.startswith(object_metadata):\n",
     "            if not source.startswith(shared):\n", OBJECT_INFO),
    ("a rewrite written in the served checkout is the master's, and nothing looks for it", CACHE,
     '    def take(source: str, target: str) -> object:\n        if source.startswith(f"{git_dir}{os.sep}"):\n            if not source.startswith(shared) or source.startswith(object_metadata):\n                return shutil.copy2(source, target)\n        elif Path(source).name in _WORKTREE_CONFIGURATION:\n            return shutil.copy2(source, target)\n        return os.link(source, target)\n\n    return take\n\n\ndef _mark_the_master(master: Path) -> None:\n    """Record that `master` was cloned after #400. A mark that cannot be written costs a reclone at\n    the next sync, said in the log."""\n    try:\n        (master / ".git" / _OWN_CONFIGURATION_MARK).write_text("created after #400\\n")\n    except OSError as exc:\n        log.warning("BEEVERFORGE_CACHE: could not mark %s as holding its own configuration (%s) — "\n                    "it will be cloned again at its next sync", master, _one_reason(exc))\n\n\ndef _a_snapshot_holds_its_configuration(master: Path) -> bool:\n    """Whether `master` may share its configuration with a snapshot: a version before #400 linked\n    it there, so a job may have written it. A master cloned since then carries\n    `_OWN_CONFIGURATION_MARK`; one without the mark is cloned again, once, even where a rewrite\n    since (a `remote set-url` by rename) broke the hardlink and left the job\'s keys behind."""\n    git_dir = master / ".git"\n    if (git_dir / _OWN_CONFIGURATION_MARK).exists():\n        try:\n            shared = (git_dir / "config").stat().st_nlink > 1\n        except OSError:\n            return False\n    else:\n        shared = True\n    if shared:\n        log.info("BEEVERFORGE_CACHE: %s shares its git configuration with a checkout jobs could "\n                 "write, as earlier versions left it, so it is cloned again", master)\n    return shared\n',
     '    def take(source: str, target: str) -> object:\n        return os.link(source, target)\n\n    return take\n\n\ndef _mark_the_master(master: Path) -> None:\n    """Record that `master` was cloned after #400. A mark that cannot be written costs a reclone at\n    the next sync, said in the log."""\n    try:\n        (master / ".git" / _OWN_CONFIGURATION_MARK).write_text("created after #400\\n")\n    except OSError as exc:\n        log.warning("BEEVERFORGE_CACHE: could not mark %s as holding its own configuration (%s) — "\n                    "it will be cloned again at its next sync", master, _one_reason(exc))\n\n\ndef _a_snapshot_holds_its_configuration(master: Path) -> bool:\n    """Whether `master` may share its configuration with a snapshot: a version before #400 linked\n    it there, so a job may have written it. A master cloned since then carries\n    `_OWN_CONFIGURATION_MARK`; one without the mark is cloned again, once, even where a rewrite\n    since (a `remote set-url` by rename) broke the hardlink and left the job\'s keys behind."""\n    return False\n', REWRITE),
    ("a master without the mark of a clone after #400 is taken as one cloned after it", CACHE,
     "    if (git_dir / _OWN_CONFIGURATION_MARK).exists():\n",
     "    if True:\n", UNMARKED),
    ("the whole cache keeps a master an earlier version shared", CACHE,
     "                and not _a_snapshot_holds_its_configuration(master)\n"
     "                and self._reset(",
     "                and self._reset(", EARLIER),
    ("the sparse cache keeps a master an earlier version shared", CACHE,
     "                and not _a_snapshot_holds_its_configuration(master)):",
     "                ):", EARLIER),
    ("every master is cloned again at every sync", CACHE,
     ".stat().st_nlink > 1\n        except", ".stat().st_nlink > 0\n        except", EARLIER),
    ("the served tree is asked in the worker's whole environment", CACHE,
     "                   base=_scrubbed_env())", "                   base=None)", SERVED),
    ("the program a job named says whether the served tree is clean", CACHE,
     '"-c", "core.fsmonitor=", "status"', '"status"', SERVED),
    ("a job's write in place to .gitattributes or .lfsconfig reaches the master", CACHE,
     "        elif Path(source).name in _WORKTREE_CONFIGURATION:\n"
     "            return shutil.copy2(source, target)\n",
     "", WORKTREE_CONFIG),
    ("the master's reset runs a filter the tree names in the worker's whole environment", CACHE,
     "                rc, _ = _git(args, cwd=path, env=env, base=base)\n",
     "                rc, _ = _git(args, cwd=path, env=env, base=None)\n", RESET_FILTER),
    ("the master's clone runs a filter the tree names in the worker's whole environment", CACHE,
     "                    clean = _scrubbed_env()\n"
     "                    rc, out = _git(clone, env=gitcredential.forge_env(clone_url, clean),\n"
     "                                   base=clean)\n",
     "                    clean = _scrubbed_env()\n"
     "                    rc, out = _git(clone, env=gitcredential.forge_env(clone_url, clean),\n"
     "                                   base=None)\n", CLONE_FILTER),
    ("the cache's forge door reads the user's and the system's git configuration", CACHE,
     "        yield _own_configuration_only(scratch)\n",
     "        yield {**os.environ}\n", CONFIG_ONLY),
    ("the sparse master's checkout runs a filter in the worker's whole environment", CACHE,
     "                          timeout=_GIT_TIMEOUT, env={**_scrubbed_env(), **env}, check=False)",
     "                          timeout=_GIT_TIMEOUT, env={**os.environ, **env}, check=False)",
     RESET_FILTER),
    ("the sparse master's checkout is handed the environment that reaches the forge", CACHE,
     "            done = _git_out(args, master, clean, stdin=stdin)\n",
     "            done = _git_out(args, master, auth, stdin=stdin)\n", SPARSE_FILTER),
    ("the sparse master's objects are fetched in the checkout's credential-free environment", CACHE,
     '                master, auth, stdin="".join(f"{oid}\\n" for oid in wanted))\n',
     '                master, clean, stdin="".join(f"{oid}\\n" for oid in wanted))\n',
     SPARSE_FILTER),
    ("the sparse master's object prefetch leaves its repository value before the end-of-options "
     "marker", CACHE,
     '                               "--recurse-submodules=no", "--filter=blob:none", "--stdin",\n'
     '                               "--", "origin"]),\n',
     '                               "--recurse-submodules=no", "--filter=blob:none", "--stdin",\n'
     '                               "origin"]),\n',
     "tests/test_a_value_reaches_git_behind_the_end_of_options_marker.py::"
     "test_every_git_argv_for_a_remote_puts_its_values_behind_the_marker"),
    ("the sparse master's object prefetch forgets the files directly in a nested cone's parent "
     "directory", CACHE,
     '    return any(path.startswith(f"{d}/") or d.startswith(f"{parent}/") for d in cone)\n',
     '    return any(path.startswith(f"{d}/") for d in cone)\n',
     SPARSE_PARENT),
    ("the head the cache reads of a tree is read in the worker's whole environment", CACHE,
     '    rc, out = _git(["rev-parse", "HEAD"], cwd=path, base=_scrubbed_env())\n',
     '    rc, out = _git(["rev-parse", "HEAD"], cwd=path)\n', HEAD_SCRUB),

    ("a propose caller clones its checkout with history, so the proposal reads a partial clone",
     "beeverforge/onboarding/preview_product.py",
     "    checkout, why = clone_for_proposal(clone_url=url)\n",
     "    checkout, why = clone_for_proposal(clone_url=url, history=True)\n",
     TEST + "::test_every_propose_caller_clones_its_checkout_without_history"),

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
    ("the local forge's status trusts a program a job named for what changed", LOCAL,
     '        p = self._git("-c", "core.fsmonitor=", "status", "--porcelain", '
     '"--untracked-files=all",\n                      cwd=where)\n',
     '        p = self._git("status", "--porcelain", "--untracked-files=all", cwd=where)\n',
     FSMONITOR),
    ("the local forge's merge trusts a program a job named for what changed", LOCAL,
     '            p = self._git("-c", "core.fsmonitor=", "merge", "--ff-only", head, cwd=where)\n',
     '            p = self._git("merge", "--ff-only", head, cwd=where)\n', FSMONITOR),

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

    # ── 4. the history the onboarding reads ────────────────────────────────────────────────────
    ("the history runs a program a job named in the worker's whole environment", HISTORY,
     '                **{"env": _scrubbed_env(), **how})\n',
     "                **how)\n", HISTORY_READ),
]
