"""A read of a person's repository that git cannot make says why, with the remedy, instead of an
empty commit, date, set, default branch or None (#733), proven by breaking each report.

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/733b_a_refused_git_read_says_its_cause_and_remedy.py

The claims, each with its rows:

  1. a refusal reaches each caller whole, cause and remedy, through the channel it already has (a
     raised error, a job note, a failed step, a warning);
  2. git's own failure in a repository is said in git's words with a remedy, and a path that is
     no repository keeps its empty answer in silence;
  3. a refused or failed `ls-files` never falls back to walking the tree, and a refused `--ref`
     is never "not in" the repository nor cut before its remedy;
  4. a git that does not answer in a repository is said with a remedy where a stamp or the
     preview's default branch reads it, and a refused sparse sync is logged with its cause;
  5. a branch with no commit yet (a fresh `git init`) is an empty answer with no warning, and only
     that: another failure there, a HEAD that resolves, or a probe git could not make is still
     said; the product loader says why when git cannot be started.
"""

TEST = "tests/test_a_refused_git_read_says_its_cause_and_remedy.py"
OWNER = "beeverforge/gitowner.py"
UNBORN = "tests/test_a_repository_with_no_commits_yet_is_read_in_silence.py"


def _refused(name: str) -> str:
    return f"{TEST}::test_each_refused_read_says_its_cause_and_remedy[{name}]"


def _failed(name: str) -> str:
    return f"{TEST}::test_a_failed_read_inside_a_repository_says_gits_words_and_a_remedy[{name}]"


def _unborn_guard(shape: str) -> str:
    return (f"{UNBORN}::test_a_failed_head_read_where_the_branch_is_not_unborn_is_still_said"
            f"[{shape}]")


def _hung(name: str) -> str:
    return f"{TEST}::test_a_read_that_times_out_inside_a_repository_says_so_and_a_remedy[{name}]"


MUTATIONS = [
    # 1. a refusal, whole
    ("a refused read is an empty answer with nothing said", OWNER,
     '    except Refused as exc:\n        return "", str(exc)\n',
     '    except Refused as exc:\n        return "", ""\n',
     _refused("head_commit")),
    ("the author-first commit's refusal is not said", "beeverforge/orchestrator/machine.py",
     "        if unread:\n            log.warning(\"BEEVERFORGE_KNOWLEDGE_NO_SOURCE_COMMIT",
     "        if False:\n            log.warning(\"BEEVERFORGE_KNOWLEDGE_NO_SOURCE_COMMIT",
     _refused("author_first")),
    ("a refused --ref read is \"not in\" the repository", "beeverforge/factory.py",
     "    done = gitowner.run_git(repo, args, options=gitpin.HOOKLESS, "
     "timeout=repo_cache._GIT_TIMEOUT)",
     "    try:\n"
     "        done = gitowner.run_git(repo, args, options=gitpin.HOOKLESS,\n"
     "                                timeout=repo_cache._GIT_TIMEOUT)\n"
     "    except gitowner.Refused:\n"
     "        return 1, ''",
     _refused("worktree_at")),
    ("a refused --ref is cut at 200 characters", "beeverforge/box_prove.py",
     "    return cause if isinstance(exc, gitowner.Refused) else cause[:200]",
     "    return cause[:200]",
     f"{TEST}::test_a_refused_ref_checkout_reaches_the_proof_whole"),
    ("a refused default branch is none", "beeverforge/adapters/preview/compose.py",
     '        raise _Refusal(f"the base branch of `{source}` could not be read: {exc}") from exc',
     '        return Ran(128, "", "")',
     _refused("default_branch")),
    ("a refused preview clone goes on with no served side",
     "beeverforge/adapters/preview/compose.py",
     '        raise _Refusal(f"`{_redact(source)}` could not be read: {_redact(str(exc))}") '
     'from exc',
     "        yield []",
     f"{TEST}::test_a_refused_preview_clone_says_its_cause_and_remedy"),
    ("a refused ls-remote is logged without its cause", "beeverforge/preview/demand.py",
     '        log.warning("could not read the head of %s: %s", branch, redact(str(exc)))',
     '        log.warning("could not read the head of %s", branch)',
     _refused("ls_remote")),
    ("a refused proposal clone says no reason", "beeverforge/onboarding/propose_manifest.py",
     "        return None, scrub(str(exc))",
     '        return None, "the clone failed"',
     _refused("clone_for_proposal")),
    ("the map's commit is refused in silence", "beeverforge/knowledge/pipeline.py",
     "    if unread:\n        _log.warning(\"knowledge: the map of",
     "    if False:\n        _log.warning(\"knowledge: the map of",
     _refused("head_commit")),
    ("a refused context repository is the unreadable without its cause",
     "beeverforge/knowledge/pipeline.py",
     # RE-PINNED 2026-12-02 (#893): `_git` answers a refusal in the same words
     '        return 128, _redact(str(exc))\n    return rc, " ".join(out.split())[-300:]',
     '        return 128, ""\n    return rc, " ".join(out.split())[-300:]',
     _refused("fetch_bundle")),
    ("what git ignores is refused in silence", "beeverforge/knowledge/generator.py",
     "    if unread:\n        _log.warning(\"knowledge: what %s ignores",
     "    if False:\n        _log.warning(\"knowledge: what %s ignores",
     _refused("ignored_by_git")),
    ("the bundle's source commit is refused in silence", "beeverforge/cli.py",
     "    if unread:\n        log.warning(\"the bundle's source links",
     "    if False:\n        log.warning(\"the bundle's source links",
     _refused("git_head")),
    ("the onboarding's commit is refused in silence", "beeverforge/onboarding/onboard.py",
     "        if unread:\n            log.warning(\"the module map of",
     "        if False:\n            log.warning(\"the module map of",
     _refused("map_size")),
    ("the corpus's HEAD is refused in silence", "beeverforge/product/loader.py",
     "    if unread:\n        log.warning(\"could not read HEAD of",
     "    if False:\n        log.warning(\"could not read HEAD of",
     _refused("loader_head")),
    ("a document's date is refused in silence", "beeverforge/product/documents/record.py",
     "    if unread:\n        log.warning(\"%s is undated",
     "    if False:\n        log.warning(\"%s is undated",
     _refused("commit_date")),
    ("the gate's refusal says no cause", "beeverforge/knowledge/gate.py",
     'raise GitCannotSay(f"git could not say what changed in {repo}: {exc} — an unread change "',
     'raise GitCannotSay(f"git could not say what changed in {repo}: — an unread change "',
     _refused("changed_paths")),
    ("the history's refusal says nothing", "beeverforge/onboarding/history.py",
     '        return subprocess.CompletedProcess(args, 128, "", str(exc))',
     '        return subprocess.CompletedProcess(args, 128, "", "")',
     _refused("history")),
    ("whether a file is tracked is refused in silence", "beeverforge/certify/pack.py",
     "        _unknown_whether_tracked(path, str(exc))\n",
     "        pass\n",
     _refused("tracked")),
    ("the references outside the folder are refused in silence",
     "beeverforge/onboarding/migrate_folder.py",
     '        log.warning("the files outside %s/ that name it are unknown — %s", namespace.DIR, '
     'exc)\n',
     "",
     _refused("outside_references")),
    ("a refused listing walks the tree", "beeverforge/actions/catalog.py",
     '    except gitowner.Refused as exc:\n        raise ValueError(f"{unlisted}: {exc}") from exc\n',
     "    except gitowner.Refused:\n        return None\n",
     f"{TEST}::test_a_refused_repository_is_never_walked_for_a_copy"),
    # 2. git's own failure in a repository
    ("git's failure in a repository is an empty answer with nothing said", OWNER,
     "    if not is_repository(path):\n        return \"\"\n    said =",
     "    if True:\n        return \"\"\n    said =",
     _failed("head_commit")),
    ("git's failure is said with no remedy", OWNER,
     'f"{words}) — mend what git names, as the repository\'s owner (`git -C "',
     'f"{words}) — (`git -C "',
     _failed("loader_head")),
    ("the box's origin is unresolved with no remedy", "beeverforge/adapters/sandbox/container.py",
     '        f"-C {shlex.quote(str(repo))} remote add origin <url>`, as its owner), or register '
     'the "\n        "project\'s forge URL")',
     '        f"-C {shlex.quote(str(repo))} remote add origin <url>`, as its owner)")',
     _failed("push_door")),
    ("the preview's default branch is none when git fails in the repository",
     "beeverforge/adapters/preview/compose.py",
     "    if why:\n        raise _Refusal(",
     "    if False:\n        raise _Refusal(",
     _failed("default_branch")),
    ("the gate's failure says git's words and no remedy", "beeverforge/knowledge/gate.py",
     "{gitowner.failed_read(repo, args, out) or\n",
     "{\n",
     _failed("changed_paths")),
    ("a history git fails to read is \"not a git checkout\"", "beeverforge/onboarding/history.py",
     "    if not gitowner.is_repository(root):",
     "    if True:",
     _failed("history")),
    ("a failed tracked read is None in silence", "beeverforge/certify/pack.py",
     "    _unknown_whether_tracked(path, gitowner.failed_read(path.parent, args, done))\n",
     "",
     _failed("tracked")),
    ("a failed read of the references outside is an empty list in silence",
     "beeverforge/onboarding/migrate_folder.py",
     "    if unread:\n        log.warning(",
     "    if False:\n        log.warning(",
     _failed("outside_references")),
    ("a failed listing walks the tree", "beeverforge/actions/catalog.py",
     '    if unread:\n        raise ValueError(f"{unlisted}: {unread}")\n',
     "",
     _failed("what_to_copy")),
    ("a git failure in a repository is said only when it is a refusal", OWNER,
     "    return \"\", failed_read(path, args, done)\n",
     "    return \"\", \"\"\n",
     _failed("commit_date")),
    # 4. a git that does not answer in a repository, and a refused sparse sync's log line
    ("a read that times out in a repository is an empty answer with nothing said", OWNER,
     "    except subprocess.TimeoutExpired:\n        return \"\", timed_out(path, args, timeout)\n",
     "    except subprocess.TimeoutExpired:\n        return \"\", \"\"\n",
     _hung("head_commit")),
    ("a read that times out is said with no remedy", OWNER,
     'f"hung filesystem), as the repository\'s owner (`git -C {shlex.quote(str(path))} "\n'
     '            f"status` shows it), and run again")',
     'f"hung filesystem))")',
     _hung("loader_head")),
    ("a read that times out where there is no repository is said", OWNER,
     "    if not is_repository(path):\n        return \"\"\n    return (f\"git could not read",
     "    if False:\n        return \"\"\n    return (f\"git could not read",
     f"{TEST}::test_a_read_that_times_out_where_there_is_no_repository_is_the_empty_answer_it_"
     "was"),
    ("the preview's default branch is none when git does not answer in the repository",
     "beeverforge/adapters/preview/compose.py",
     "        if hung:\n            raise _Refusal(",
     "        if False:\n            raise _Refusal(",
     _hung("default_branch")),
    ("a refused sparse sync is logged by its tail, without its cause",
     "beeverforge/runtime/repo_cache.py",
     "    return slice(None) if isinstance(exc, gitowner.Refused) else _GITS_TAIL",
     "    return _GITS_TAIL",
     f"{TEST}::test_a_refused_sparse_sync_is_logged_with_its_cause"),
    # 5. a branch with no commit yet is read in silence, and only that; the loader says no git
    ("a repository with no commits yet is warned to mend what git names", OWNER,
     "    if _no_commits_yet(path, said or \"\"):\n        return \"\"\n",
     "",
     f"{UNBORN}::test_a_repository_with_no_commits_yet_is_an_empty_answer_with_no_warning"),
    ("any failure in a repository with no commits yet is silent, whatever git said", OWNER,
     "    if not any(words in said for words in _UNBORN_WORDS):\n        return False\n",
     "",
     f"{UNBORN}::test_a_head_read_that_fails_otherwise_in_a_repository_with_no_commits_is_still_"
     "said"),
    ("a HEAD that resolves is taken for a branch with no commits", OWNER,
     "    return probe.returncode == 1\n",
     "    return probe.returncode in (0, 1)\n",
     _unborn_guard("with_commits")),
    ("a probe git could not make is taken for a branch with no commits", OWNER,
     "    return probe.returncode == 1\n",
     "    return probe.returncode != 0\n",
     _unborn_guard("the_probe_fails_too")),
    ("the loader's HEAD read is silent when git cannot be started",
     "beeverforge/product/loader.py",
     '["rev-parse", "HEAD"], timeout=15, unstarted=True)',
     '["rev-parse", "HEAD"], timeout=15, unstarted=False)',
     f"{UNBORN}::test_the_loader_says_why_when_git_cannot_be_started"),
    ("a git that cannot be started is said with no remedy", OWNER,
     '    return (f"git could not be started ({exc}) — install git on this machine, '
     'or put it on "\n'
     '            f"the PATH of the process that reads the repository")',
     '    return f"git could not be started ({exc})"',
     f"{UNBORN}::test_the_loader_says_why_when_git_cannot_be_started"),
]
