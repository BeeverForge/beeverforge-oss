"""#744, proven by breaking it: a host git call made with the platform's own forge credential asks
no configured credential helper.

THE CLAIM. Every host git call the platform makes with its own forge credential runs with
`credential.helper=""` appended through `GIT_CONFIG_COUNT/KEY/VALUE`, after any entry already
counted, whenever the URL it reaches carries the platform's credential in its userinfo: the repo
cache (ls-remote, clone, fetch, and the sparse cache's `insteadOf` environment), the worktree box's
four forge fetches and the container box's three, and the fourteen other modules that clone, probe,
fetch or push with a forge token (the product role's writes, the knowledge pipeline, the
onboarding, the tech-lead's checkouts, the boxed job, the preview and the context declaration).
A helper in the operator's system or user config (macOS's `osxkeychain`) is then never asked to
get, store or erase the deployment's token. A URL with no credential (a `forge: local` path)
keeps its calls exactly as they were, which `test_git_runs_as_the_repositorys_owner.py` holds.

HOW EACH ROW IS SEEN. The guard installs a recording helper in a temp global config and points the
call at a loopback https forge that answers 401: git rejects the URL's credential and asks every
helper to `erase` it, so a call that clears no helper leaves `erase` in the record; against a forge
that accepts the credential (`git http-backend` behind Basic auth), it leaves `store`. Every row
names the one test that drives its call site, since the shared builder's cuts turn whole files red.
Capabilities and imports run through the product role's runner, and the context onboarding and
the reachability probe through the manifest proposal's: a cut of a runner is one row, and the
other modules' tests turn red with it.
"""

TEST = "tests/test_744_a_platform_credential_never_asks_the_operators_helper.py"
EVERY = "tests/test_744_every_credentialed_host_call_clears_the_helper.py"


def _t(name: str) -> str:
    return f"{TEST}::{name}"


def _e(name: str) -> str:
    return f"{EVERY}::{name}"


ENTRIES = _t("test_a_deployments_own_config_entries_are_kept_beside_the_cleared_helper")
SPARSE = _t("test_a_credentialed_sparse_sync_never_asks_the_operators_helper")
CLONE = _t("test_a_credentialed_clone_through_the_repo_cache_never_asks_the_operators_helper")
FETCH = _t("test_a_credentialed_fetch_through_the_repo_cache_never_asks_the_operators_helper")
HEAD = _t("test_the_remotes_head_asked_with_a_credential_never_asks_the_operators_helper")
STORED = _t("test_a_call_that_authenticates_never_asks_the_operators_helper_to_store_the_token")
WT_BASE = _t("test_the_worktree_boxs_forge_fetch_never_asks_the_operators_helper")
WT_RESUME = _t("test_the_worktree_boxs_resume_fetch_never_asks_the_operators_helper")
WT_REVIEW = _t("test_the_worktree_boxs_review_fetch_never_asks_the_operators_helper")
WT_REBASE = _t("test_the_worktree_boxs_rebase_fetch_never_asks_the_operators_helper")
CT_BASE = _t("test_the_container_boxs_forge_fetch_never_asks_the_operators_helper")
CT_BRANCH = _t("test_the_container_boxs_branch_fetch_never_asks_the_operators_helper")
CT_REBASE = _t("test_the_container_boxs_rebase_fetch_never_asks_the_operators_helper")
MODULE_ENV = _e("test_a_modules_own_environment_is_kept_beside_the_cleared_helper")
AUTHORING = _e("test_the_product_roles_direct_write_never_asks_the_operators_helper")
CAPABILITY = _e("test_a_capabilitys_confirmation_never_asks_the_operators_helper")
IMPORT = _e("test_an_imports_clone_never_asks_the_operators_helper")
REACHABILITY = _e("test_the_context_reachability_probe_never_asks_the_operators_helper")
CONTEXT_ONBOARDING = _e("test_the_context_onboardings_clone_never_asks_the_operators_helper")
SEED = _e("test_seeding_a_context_repository_never_asks_the_operators_helper")
LISTING = _e("test_listing_a_source_in_the_context_never_asks_the_operators_helper")
LISTING_PUSHED = _e("test_listing_a_source_in_a_context_that_takes_the_credential_never_asks_the_"
                    "helper")
KNOWLEDGE_FETCH = _e("test_the_knowledge_pipelines_fetch_never_asks_the_operators_helper")
KNOWLEDGE_PUBLISH = _e("test_the_knowledge_pipelines_publish_never_asks_the_operators_helper")
PROPOSAL = _e("test_a_manifests_proposal_never_asks_the_operators_helper")
CONVERSATION = _e("test_the_tech_leads_conversation_checkout_never_asks_the_operators_helper")
DIAGNOSIS = _e("test_the_tech_leads_diagnosis_checkout_never_asks_the_operators_helper")
BOXED = _e("test_the_boxed_jobs_clone_never_asks_the_operators_helper")
PROBE = _e("test_the_previews_head_probe_never_asks_the_operators_helper")
PREVIEW = _e("test_the_previews_checkout_never_asks_the_operators_helper")
DECLARATION = _e("test_the_declaration_steps_clone_never_asks_the_operators_helper")
#: a `forge: local` path carries no credential, so its calls stay exactly as they were
OWNERS_BASE = ("tests/test_git_runs_as_the_repositorys_owner.py::"
               "test_not_root_every_changed_call_is_what_it_was[the_forges_base]")

BUILDER = "beeverforge/gitcredential.py"
CACHE = "beeverforge/runtime/repo_cache.py"
WORKTREE = "beeverforge/adapters/sandbox/worktree.py"
CONTAINER = "beeverforge/adapters/sandbox/container.py"
AUTHORING_FILE = "beeverforge/product/authoring.py"
PRODUCT_ONBOARD_FILE = "beeverforge/product/onboard.py"
BEFORE_CODE_FILE = "beeverforge/product/before_code.py"
PIPELINE_FILE = "beeverforge/knowledge/pipeline.py"
PROPOSE_FILE = "beeverforge/onboarding/propose_manifest.py"
CONVERSATION_FILE = "beeverforge/techlead/conversation.py"
DIAGNOSIS_FILE = "beeverforge/techlead/diagnosis.py"
BOXED_FILE = "beeverforge/runtime/boxed_job.py"
DEMAND_FILE = "beeverforge/preview/demand.py"
COMPOSE_FILE = "beeverforge/adapters/preview/compose.py"
CATALOG_FILE = "beeverforge/actions/catalog.py"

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
     "                               env=gitcredential.forge_env(clone_url))",
     '                                              "--", clone_url, str(master)]))', CLONE),

    ("the cache's fetch asks the operator's helper", CACHE,
     "            steps = ((fetch, gitcredential.forge_env(clone_url)),",
     "            steps = ((fetch, None),", FETCH),

    ("the cache's remote probe asks the operator's helper", CACHE,
     '                                          "HEAD"]), env=gitcredential.forge_env(clone_url))',
     '                                          "HEAD"]))', HEAD),

    ("the cache's remote probe asks the operator's helper to store the token that worked", CACHE,
     '                                          "HEAD"]), env=gitcredential.forge_env(clone_url))',
     '                                          "HEAD"]))', STORED),

    ("no URL is read as carrying a credential", BUILDER,
     '    return bool(USERINFO_URL.search(url or ""))', "    return False", WT_BASE),

    ("every URL is read as carrying a credential, so a `forge: local` path loses the person's "
     "own configuration", BUILDER,
     '    return bool(USERINFO_URL.search(url or ""))', "    return True", OWNERS_BASE),

    # ── the worktree box ───────────────────────────────────────────────────────────────────────
    ("the boxes' forge environment clears no helper", BUILDER,
     "    return {**base, **helper_cleared(base)}",
     "    return None", WT_BASE),

    ("a module's own environment is handed back with every helper still in it", BUILDER,
     "    return forge_env(remote_url, env) or dict(env)", "    return dict(env)", PROBE),

    ("the builder reads the process environment over the one a module hands it", BUILDER,
     "    base = os.environ if env is None else env",
     "    base = os.environ", MODULE_ENV),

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

    # ── a runner reads the forge off the command line it runs ──────────────────────────────────
    ("no command line is read as reaching a forge with a credential", BUILDER,
     "    return next((arg for arg in argv if carries_credential(arg)), None)",
     "    return None", AUTHORING),

    # ── the product role's writes: authoring, capabilities and importing share its runner ─────
    ("the product role's git runner asks the operator's helper", AUTHORING_FILE,
     "                       env=gitcredential.forge_env(gitcredential.reached(args)))",
     "                       env=None)", AUTHORING),

    ("a capability's confirmation clones and pushes asking the operator's helper",
     AUTHORING_FILE,
     "                       env=gitcredential.forge_env(gitcredential.reached(args)))",
     "                       env=None)", CAPABILITY),

    ("an import's clone asks the operator's helper", AUTHORING_FILE,
     "                       env=gitcredential.forge_env(gitcredential.reached(args)))",
     "                       env=None)", IMPORT),

    # ── the onboarding: the manifest proposal, the context onboarding and the reachability probe
    # share the proposal's runner ──────────────────────────────────────────────────────────────
    ("a manifest proposal's git runner asks the operator's helper", PROPOSE_FILE,
     "                           env=gitcredential.forge_env(gitcredential.reached(args)))",
     "                           env=None)", PROPOSAL),

    ("the context's reachability probe asks the operator's helper", PROPOSE_FILE,
     "                           env=gitcredential.forge_env(gitcredential.reached(args)))",
     "                           env=None)", REACHABILITY),

    ("the context onboarding's clone asks the operator's helper", PROPOSE_FILE,
     "                           env=gitcredential.forge_env(gitcredential.reached(args)))",
     "                           env=None)", CONTEXT_ONBOARDING),

    # ── product/onboard.py and product/before_code.py ─────────────────────────────────────────
    ("seeding a context repository clones and pushes asking the operator's helper",
     PRODUCT_ONBOARD_FILE,
     "    env = gitcredential.forge_env(where)", "    env = None", SEED),

    ("listing a source in the context clones and pushes asking the operator's helper",
     BEFORE_CODE_FILE,
     "    env = gitcredential.forge_env(url)", "    env = None", LISTING),

    ("listing a source in a context that takes the credential stores the token in the operator's "
     "helper", BEFORE_CODE_FILE,
     "    env = gitcredential.forge_env(url)", "    env = None", LISTING_PUSHED),

    # ── the knowledge pipeline ─────────────────────────────────────────────────────────────────
    ("the knowledge pipeline's git runner asks the operator's helper", PIPELINE_FILE,
     "    env = gitcredential.cleared_for(gitcredential.reached((forge, *args)), env)\n", "",
     KNOWLEDGE_FETCH),

    ("the knowledge pipeline's runner ignores the forge a push to `origin` names", PIPELINE_FILE,
     "gitcredential.reached((forge, *args))", "gitcredential.reached(args)", KNOWLEDGE_PUBLISH),

    ("the knowledge pipeline's publish pushes to `origin` asking the operator's helper",
     PIPELINE_FILE,
     "                           cwd=pub, forge=remote_url)", "                           cwd=pub)",
     KNOWLEDGE_PUBLISH),

    # ── the tech-lead, the boxed job ───────────────────────────────────────────────────────────
    # RE-PINNED 2026-12-02 (#733): both checkouts clone through `diagnosis._clone`, which names
    # the side that serves a person's repository, so both rows cut that one call
    ("the tech-lead's conversation checkout asks the operator's helper", DIAGNOSIS_FILE,
     "                              capture_output=True, text=True, timeout=120, check=False,\n"
     "                              env=gitcredential.forge_env(url))",
     "                              capture_output=True, text=True, timeout=120, check=False)",
     CONVERSATION),

    ("the tech-lead's diagnosis checkout asks the operator's helper", DIAGNOSIS_FILE,
     "                              capture_output=True, text=True, timeout=120, check=False,\n"
     "                              env=gitcredential.forge_env(url))",
     "                              capture_output=True, text=True, timeout=120, check=False)",
     DIAGNOSIS),

    ("the boxed job's clone asks the operator's helper", BOXED_FILE,
     "                          env=gitcredential.forge_env(gitcredential.reached(argv)))",
     "                          env=None)", BOXED),

    # ── the preview ────────────────────────────────────────────────────────────────────────────
    ("the preview's head probe asks the operator's helper", DEMAND_FILE,
     "env=gitcredential.cleared_for(remote, env))", "env=env)", PROBE),

    ("the preview's git runner asks the operator's helper", COMPOSE_FILE,
     "    env = gitcredential.cleared_for(gitcredential.reached(args), env)\n", "", PREVIEW),

    # ── the context declaration ────────────────────────────────────────────────────────────────
    ("the context declaration clones and pushes asking the operator's helper", CATALOG_FILE,
     "    env = gitcredential.forge_env(url)\n    try:", "    env = None\n    try:",
     DECLARATION),
]
