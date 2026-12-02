"""`project init`'s manifest step reads the branch and writes the manifest as the checkout's owner
when the platform is root (#732), proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/732_project_init_reads_and_writes_the_manifest_as_the_checkouts_owner.py

The claims, each with its rows:

  1. the branch is read as the checkout's owner, at the path gitowner hands back;
  2. a refusal is a failed step, with its cause and remedy, and nothing is written;
  3. a read git fails in a repository is a failed step, never `main`, and a detached HEAD stays
     `main`; a repository is what git recognises, a linked worktree included;
  4. the manifest and its directory are written by a process running as the owner, never by root
     and handed over (the review of #826: a link the person made would have been followed), and a
     write the owner cannot make is a failed step with its remedy;
  5. a manifest already there is already there, whatever the branch read says.

What only real ownership shows is in
`tests/test_project_init_as_root_leaves_the_manifest_to_the_checkouts_owner.py`, which needs root,
and is not proven here.
"""

TEST = "tests/test_project_init_writes_the_manifest_as_the_checkouts_owner.py"
STEP = "beeverforge/actions/catalog.py"
OWNER = "beeverforge/gitowner.py"

MUTATIONS = [
    # 1. read as the owner
    ("the branch is read as root", STEP,
     "                              capture_output=True, text=True, check=False, **how)",
     "                              capture_output=True, text=True, check=False)"),
    ("the branch is read at the path as it was spelled, not where gitowner points", STEP,
     '["git", "-C", at, "symbolic-ref", "--quiet", "--short", "HEAD"]',
     '["git", "-C", checkout, "symbolic-ref", "--quiet", "--short", "HEAD"]'),
    # 2. a refusal
    ("a refusal is passed over: the branch is read as root and the manifest written", STEP,
     "    with gitowner.running_as_owner(checkout) as (at, how):",
     "    import contextlib\n"
     "    with contextlib.nullcontext((checkout, {})) as (at, how):"),
    ("a refusal is said cut, as any other failure is", STEP,
     '    except gitowner.Refused as exc:\n'
     '        # WHOLE, cause and remedy: the broad branch below cuts at 300 characters (#704).\n'
     '        return _step("manifest", STEP_FAILED, f"manifest: {exc}"), base_branch\n',
     ""),
    # 3. a failed read
    ("a failed read in a repository is `main`", STEP,
     "    if head.returncode in (0, 1) or not gitowner.is_repository(checkout):",
     "    if True:"),
    ("a failed read in a repository is passed over by the step", STEP,
     '            return _step("manifest", STEP_FAILED, unread), "main"\n',
     "            pass\n"),
    ("a `.git` git does not recognise is a repository, and its read a failed step", OWNER,
     '            (git_dir / "objects").is_dir() and (git_dir / "refs").is_dir()))',
     "            True))"),
    ("a linked worktree is no repository, and its failed read is `main`", OWNER,
     '        return (git_dir / "HEAD").is_file() and ((git_dir / "commondir").is_file() or (',
     '        return (git_dir / "HEAD").is_file() and ((False) or ('),
    ("a detached HEAD is a failed step", STEP,
     "    if head.returncode in (0, 1) or not gitowner.is_repository(checkout):",
     "    if head.returncode == 0 or not gitowner.is_repository(checkout):"),
    # 4. the write is the owner's (the review of #826: root writing and handing over followed a
    #    link the person made)
    ("the manifest is written by root, as before", STEP,
     "        if gitowner.is_switched(checkout):\n"
     "            _write_as_the_owner(checkout, dest, scaffold)\n",
     "        if False:\n"
     "            _write_as_the_owner(checkout, dest, scaffold)\n"),
    ("the owner's write runs as root", STEP,
     "            input=text, capture_output=True, text=True, check=False, **how)",
     "            input=text, capture_output=True, text=True, check=False)"),
    # 5. a manifest already there (the review of #826)
    ("a manifest already there is failed by a branch read git refuses", STEP,
     '            return _step("manifest", STEP_ALREADY, f"manifest already exists: {dest}",\n',
     '            if unread:\n'
     '                return _step("manifest", STEP_FAILED, unread), "main"\n'
     '            return _step("manifest", STEP_ALREADY, f"manifest already exists: {dest}",\n',
     "tests/test_project_init_writes_the_manifest_as_the_checkouts_owner.py::"
     "test_a_manifest_already_there_is_already_there_whatever_the_read_says"),

    ("the unread branch says git's cause and no remedy", STEP,
     'f"{checkout} and run `beeverforge project init` again"), "main"',
     'f""), "main"',
     "tests/test_project_init_writes_the_manifest_as_the_checkouts_owner.py::"
     "test_a_branch_read_git_refuses_is_a_failed_manifest_step_never_main"),

    ("a write the owner cannot make is said with no remedy", STEP,
     '            f"give what is already there back to the owner (`chown -R {owner} "\n'
     '            f"{dest.parent}`) and run `beeverforge project init` again")\n',
     '            "")\n',
     "tests/test_project_init_writes_the_manifest_as_the_checkouts_owner.py::"
     "test_a_write_the_owner_cannot_make_is_a_failed_step_with_its_remedy"),
]
