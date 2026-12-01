"""#744, proven by breaking it: a host git call made with the platform's own forge credential asks
no configured credential helper.

THE CLAIM. The repo cache (ls-remote, clone, fetch, and the sparse cache's `insteadOf`
environment), the worktree box's four forge fetches and the container box's three run with
`credential.helper=""` appended through `GIT_CONFIG_COUNT/KEY/VALUE`, after any entry already
counted, whenever the URL carries the platform's credential in its userinfo. A helper in the
operator's system or user config (macOS's `osxkeychain`) is then never asked to get, store or
erase the deployment's token. A URL with no credential (a `forge: local` path) keeps its calls
exactly as they were, which `test_git_runs_as_the_repositorys_owner.py` holds.

HOW EACH ROW IS SEEN. The guard installs a recording helper in a temp global config and points the
call at a loopback https forge that answers 401: git rejects the URL's credential and asks every
helper to `erase` it, so a call that clears no helper leaves `erase` in the record; against a forge
that accepts the credential, it leaves `store`. Every row names the one test that drives its call
site, since the shared builder's cuts turn the whole file red.
"""

TEST = "tests/test_744_a_platform_credential_never_asks_the_operators_helper.py"


def _t(name: str) -> str:
    return f"{TEST}::{name}"


ENTRIES = _t("test_a_deployments_own_config_entries_are_kept_beside_the_cleared_helper")
SPARSE = _t("test_a_credentialed_sparse_sync_never_asks_the_operators_helper")
CLONE = _t("test_a_credentialed_clone_through_the_repo_cache_never_asks_the_operators_helper")
FETCH = _t("test_a_credentialed_fetch_through_the_repo_cache_never_asks_the_operators_helper")
HEAD = _t("test_the_remotes_head_asked_with_a_credential_never_asks_the_operators_helper")
STORE = _t("test_a_call_that_authenticates_never_asks_the_operators_helper_to_store_the_token")
WT_BASE = _t("test_the_worktree_boxs_forge_fetch_never_asks_the_operators_helper")
WT_RESUME = _t("test_the_worktree_boxs_resume_fetch_never_asks_the_operators_helper")
WT_REVIEW = _t("test_the_worktree_boxs_review_fetch_never_asks_the_operators_helper")
WT_REBASE = _t("test_the_worktree_boxs_rebase_fetch_never_asks_the_operators_helper")
CT_BASE = _t("test_the_container_boxs_forge_fetch_never_asks_the_operators_helper")
CT_BRANCH = _t("test_the_container_boxs_branch_fetch_never_asks_the_operators_helper")
CT_REBASE = _t("test_the_container_boxs_rebase_fetch_never_asks_the_operators_helper")
#: a `forge: local` path carries no credential, so its calls stay exactly as they were
OWNERS_BASE = ("tests/test_git_runs_as_the_repositorys_owner.py::"
               "test_not_root_every_changed_call_is_what_it_was[the_forges_base]")

BUILDER = "beeverforge/gitcredential.py"
CACHE = "beeverforge/runtime/repo_cache.py"
WORKTREE = "beeverforge/adapters/sandbox/worktree.py"
CONTAINER = "beeverforge/adapters/sandbox/container.py"

MUTATIONS = [
    # ── the builder ────────────────────────────────────────────────────────────────────────────
    ("the builder appends no helper entry, so every configured helper is asked again", BUILDER,
     '    return appended(env, "credential.helper", "")',
     "    return {}", ENTRIES),

    ("the builder writes index 0, overwriting the deployment's own first entry", BUILDER,
     '            f"GIT_CONFIG_KEY_{n}": key,\n'
     '            f"GIT_CONFIG_VALUE_{n}": value}',
     '            f"GIT_CONFIG_KEY_0": key,\n'
     '            f"GIT_CONFIG_VALUE_0": value}', ENTRIES),

    # ── the repo cache ─────────────────────────────────────────────────────────────────────────
    ("the sparse cache's environment clears no helper, lazy fetches included", CACHE,
     "        env.update(gitcredential.helper_cleared({**os.environ, **env}))\n", "", SPARSE),

    ("the sparse cache counts over the process environment alone, so the helper entry overwrites "
     "its own `insteadOf`", CACHE,
     "        env.update(gitcredential.helper_cleared({**os.environ, **env}))\n",
     "        env.update(gitcredential.helper_cleared(os.environ))\n", ENTRIES),

    ("the cache's clone asks the operator's helper", CACHE,
     '                                              "--", clone_url, str(master)]),\n'
     "                               env=_no_helper(clone_url))",
     '                                              "--", clone_url, str(master)]))', CLONE),

    ("the cache's fetch asks the operator's helper", CACHE,
     "            steps = ((fetch, _no_helper(clone_url)),",
     "            steps = ((fetch, None),", FETCH),

    ("the cache's remote probe asks the operator's helper", CACHE,
     '                                          "HEAD"]), env=_no_helper(clone_url))',
     '                                          "HEAD"]))', HEAD),

    ("the cache's remote probe asks the operator's helper to store the token it authenticated "
     "with", CACHE,
     '                                          "HEAD"]), env=_no_helper(clone_url))',
     '                                          "HEAD"]))', STORE),

    ("the cache reads a URL carrying a credential as one carrying none", CACHE,
     "    if gitcredential.carries_credential(clone_url):\n"
     "        return gitcredential.helper_cleared(os.environ)",
     "    if False:\n"
     "        return gitcredential.helper_cleared(os.environ)", FETCH),

    ("no URL is read as carrying a credential", BUILDER,
     '    return bool(USERINFO_URL.search(url or ""))', "    return False", WT_BASE),

    ("every URL is read as carrying a credential, so a `forge: local` path loses the person's "
     "own configuration", BUILDER,
     '    return bool(USERINFO_URL.search(url or ""))', "    return True", OWNERS_BASE),

    # ── the worktree box ───────────────────────────────────────────────────────────────────────
    ("the boxes' forge environment clears no helper", BUILDER,
     "    return {**os.environ, **helper_cleared(os.environ)}",
     "    return None", WT_BASE),

    ("the worktree box reads the forge's base asking the operator's helper", WORKTREE,
     '                                    f"refs/heads/{base_branch}"]), timeout=180,\n'
     "                       env=gitcredential.forge_env(remote_url))",
     '                                    f"refs/heads/{base_branch}"]), timeout=180)', WT_BASE),

    ("the worktree box's resume fetch asks the operator's helper", WORKTREE,
     '                                        f"+{branch}:refs/remotes/origin/{branch}"]), '
     "timeout=180,\n"
     "                           env=gitcredential.forge_env(remote_url))",
     '                                        f"+{branch}:refs/remotes/origin/{branch}"]), '
     "timeout=180)", WT_RESUME),

    ("the worktree box's review fetch asks the operator's helper", WORKTREE,
     "                                timeout=180, env=gitcredential.forge_env(remote_url))",
     "                                timeout=180)", WT_REVIEW),

    ("the worktree box's rebase fetch asks the operator's helper", WORKTREE,
     '        rc, out = _run(gitpin.argv(["-C", wp, "fetch", "--", target, base]), timeout=180,\n'
     "                       env=gitcredential.forge_env(remote_url))",
     '        rc, out = _run(gitpin.argv(["-C", wp, "fetch", "--", target, base]), timeout=180)',
     WT_REBASE),

    # ── the container box ──────────────────────────────────────────────────────────────────────
    ("the container box's forge door drops the environment it built", CONTAINER,
     "    return _host(cmd) if env is None else _host(cmd, env=env)",
     "    return _host(cmd)", CT_BASE),

    ("the container box reads the forge's base asking the operator's helper", CONTAINER,
     '                                               remote_url, f"refs/heads/{base_branch}"]),\n'
     "                                  remote_url)",
     '                                               remote_url, f"refs/heads/{base_branch}"]),\n'
     "                                  None)", CT_BASE),

    ("the container box's branch fetch asks the operator's helper", CONTAINER,
     '                  f"fetching the existing branch {branch!r}", served, remote_url=remote_url)',
     '                  f"fetching the existing branch {branch!r}", served)', CT_BRANCH),

    ("a checked step of the container box forgets the forge it reaches", CONTAINER,
     "    rc, out = _from_the_forge(args, remote_url)",
     "    rc, out = _from_the_forge(args, None)", CT_BRANCH),

    ("the container box's rebase fetch asks the operator's helper", CONTAINER,
     '            rc, out = _from_the_forge(gitpin.argv(["-C", hc, "fetch", *served, "--", target, '
     "base]),\n"
     "                                      remote_url)",
     '            rc, out = _from_the_forge(gitpin.argv(["-C", hc, "fetch", *served, "--", target, '
     "base]),\n"
     "                                      None)", CT_REBASE),
]
