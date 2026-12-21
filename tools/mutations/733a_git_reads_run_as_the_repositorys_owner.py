"""The platform's reads of a person's repository run git as its owner when the platform is root
(#733), proven by breaking each one back to root.

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/733a_git_reads_run_as_the_repositorys_owner.py

The claims, each with its rows:

  1. `gitowner.run_git` starts git as the owner, at the real path;
  2. each read the issue lists runs that way, or names the served side where git reads the
     person's path as a clone, fetch or ls-remote source;
  3. the `--ref` worktree is the owner's before git adds it.

A row that reads as root starts git in the repository with no user and no served side, which is
what `test_no_switched_read_starts_git_in_the_repository_as_root` refuses, one read per node id.
What only real ownership shows is in
`tests/test_the_platforms_git_reads_as_root_leave_the_repository_to_its_owner.py`, which needs
root, and is not proven here.
"""

TEST = "tests/test_the_platforms_git_reads_run_as_the_repositorys_owner.py"
OWNER = "beeverforge/gitowner.py"


def _as_root(name: str) -> str:
    return f"{TEST}::test_no_switched_read_starts_git_in_the_repository_as_root[{name}]"


#: A read as root, in the shape of `gitowner.read_as_owner`: `(stdout, "")`.
READ_AS_ROOT = ('(lambda p, a, **k: (__import__("subprocess").run(["git", "-C", str(p), *a], '
                'capture_output=True, text=True).stdout, ""))(')
#: A call as root, in the shape of `gitowner.run_git`.
RUN_AS_ROOT = ('(lambda p, a, **k: __import__("subprocess").run(["git", "-C", str(p), *a], '
               'capture_output=True, text=k.get("text", True)))(')
#: No served side, in the shape of `gitowner.upload_pack`.
NOT_SERVED = '__import__("contextlib").nullcontext([])'

MUTATIONS = [
    # 1. the runner
    ("run_git starts git as root", OWNER,
     "input=input, timeout=timeout, check=False, **how)",
     "input=input, timeout=timeout, check=False)",
     f"{TEST}::test_run_git_starts_git_as_the_owner_at_the_real_path"),
    ("run_git starts git at the path as it was spelled, not where gitowner points", OWNER,
     '["git", *options, "-C", at, *args]',
     '["git", *options, "-C", str(path), *args]',
     f"{TEST}::test_run_git_starts_git_as_the_owner_at_the_real_path"),
    # 2. each read
    ("the author-first commit is read as root", "beeverforge/orchestrator/machine.py",
     'head, unread = gitowner.read_as_owner(self.repo_path, ["rev-parse", "HEAD"], timeout=30)',
     f'head, unread = {READ_AS_ROOT}self.repo_path, ["rev-parse", "HEAD"], timeout=30)',
     _as_root("author_first")),
    ("the --ref worktree's git runs as root", "beeverforge/factory.py",
     "    if not gitowner.is_switched(repo):",
     "    if True:",
     _as_root("worktree_at")),
    ("the box's origin is read as root", "beeverforge/adapters/sandbox/container.py",
     '    done = gitowner.run_git(repo, ["remote", "get-url", "origin"], timeout=_HOST_TIMEOUT)',
     f'    done = {RUN_AS_ROOT}repo, ["remote", "get-url", "origin"], timeout=_HOST_TIMEOUT)',
     _as_root("push_door")),
    ("the preview's default branch is read as root", "beeverforge/adapters/preview/compose.py",
     "        done = gitowner.run_git(source, args, timeout=_OWNERS_READ_TIMEOUT)",
     f"        done = {RUN_AS_ROOT}source, args, timeout=_OWNERS_READ_TIMEOUT)",
     _as_root("default_branch")),
    ("the preview's base is cloned with no served side", "beeverforge/adapters/preview/compose.py",
     '["clone", "--no-local", "--quiet", *served,',
     '["clone", "--no-local", "--quiet",',
     _as_root("preview_checkout")),
    ("the preview's change is fetched with no served side",
     "beeverforge/adapters/preview/compose.py",
     '"fetch", "--quiet", "--no-tags", *served, "--", url,',
     '"fetch", "--quiet", "--no-tags", "--", url,',
     _as_root("preview_checkout")),
    ("the preview's ls-remote names no served side", "beeverforge/preview/demand.py",
     '["ls-remote", "--heads", *served, "--", remote,',
     '["ls-remote", "--heads", "--", remote,',
     _as_root("ls_remote")),
    ("the proposal's clone names no served side", "beeverforge/onboarding/propose_manifest.py",
     "        with gitowner.upload_pack(clone_url) as served:",
     f"        with {NOT_SERVED} as served:",
     _as_root("clone_for_proposal")),
    ("the map's commit is read as root", "beeverforge/knowledge/pipeline.py",
     "    head, unread = gitowner.read_as_owner(repo_path, [",
     f"    head, unread = {READ_AS_ROOT}repo_path, [",
     _as_root("head_commit")),
    ("the bundle's clone names no served side", "beeverforge/knowledge/pipeline.py",
     "        with gitowner.upload_pack(remote_url) as served:",
     f"        with {NOT_SERVED} as served:",
     _as_root("fetch_bundle")),
    ("what git ignores is read as root", "beeverforge/knowledge/generator.py",
     "    out, unread = gitowner.read_as_owner(\n        repo, [",
     f"    out, unread = {READ_AS_ROOT}\n        repo, [",
     _as_root("ignored_by_git")),
    ("the bundle's source commit is read as root", "beeverforge/cli.py",
     'head, unread = gitowner.read_as_owner(repo, ["rev-parse", "HEAD"], timeout=10)',
     f'head, unread = {READ_AS_ROOT}repo, ["rev-parse", "HEAD"], timeout=10)',
     _as_root("git_head")),
    ("the onboarding's commit is read as root", "beeverforge/onboarding/onboard.py",
     'head, unread = gitowner.read_as_owner(checkout, ["rev-parse", "HEAD"], timeout=30)',
     f'head, unread = {READ_AS_ROOT}checkout, ["rev-parse", "HEAD"], timeout=30)',
     _as_root("map_size")),
    ("the corpus's HEAD is read as root", "beeverforge/product/loader.py",
     # RE-PINNED 2026-12-02 (#733): the call now ends `unstarted=True)`, taken by `**k`
     'head, unread = gitowner.read_as_owner(path, ["rev-parse", "HEAD"], timeout=15,',
     f'head, unread = {READ_AS_ROOT}path, ["rev-parse", "HEAD"], timeout=15,',
     _as_root("loader_head")),
    ("a document's date is read as root", "beeverforge/product/documents/record.py",
     "    said, unread = gitowner.read_as_owner(root, [",
     f"    said, unread = {READ_AS_ROOT}root, [",
     _as_root("commit_date")),
    ("the gate's change is read as root", "beeverforge/knowledge/gate.py",
     "        out = gitowner.run_git(repo, args, timeout=60)",
     f"        out = {RUN_AS_ROOT}repo, args, timeout=60)",
     _as_root("changed_paths")),
    ("the history is read as root", "beeverforge/onboarding/history.py",
     # RE-PINNED 2026-12-19 (#400): the read is started as the owner directly, in a scrubbed env
     "        with gitowner.running_as_owner(str(repo)) as (at, how):",
     '        with __import__("contextlib").nullcontext((str(repo), {})) as (at, how):',
     _as_root("history")),
    ("whether a file is tracked is asked as root", "beeverforge/certify/pack.py",
     "        return gitowner.run_git(path.parent, args, timeout=20)",
     f"        return {RUN_AS_ROOT}path.parent, args, timeout=20)",
     _as_root("tracked")),
    ("the references outside the folder are read as root",
     "beeverforge/onboarding/migrate_folder.py",
     "        done = gitowner.run_git(checkout, args, timeout=_GIT_TIMEOUT)",
     f"        done = {RUN_AS_ROOT}checkout, args, timeout=_GIT_TIMEOUT)",
     _as_root("outside_references")),
    ("the files to copy are listed as root", "beeverforge/actions/catalog.py",
     "        listed = gitowner.run_git(checkout, args, timeout=60, text=False)",
     f"        listed = {RUN_AS_ROOT}checkout, args, timeout=60, text=False)",
     _as_root("what_to_copy")),
    # 3. the worktree is the owner's before git adds it
    ("the --ref worktree is left root's", "beeverforge/factory.py",
     "    gitowner.hand_to_the_owner_of(str(repo), str(dest))\n",
     "",
     f"{TEST}::test_the_worktree_of_a_ref_is_handed_to_the_owner_before_git_adds_it"),
]
