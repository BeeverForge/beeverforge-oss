"""The git calls #733 did not reach run as the checkout's owner, or say why git refused them
(#893), proven by breaking each one.

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/893_the_remaining_git_calls_run_as_the_checkouts_owner.py

The claims, each with its rows:

  1. each call site's clone and push is served by the repository's owner (`gitowner.serving`, or
     `upload_pack` where the call is its own);
  2. a repository git refuses is said, cause and remedy, where each call site says its failures:
     in the sentence a person reads, read alone, and in the log only where a call answers no
     sentence (a map's publication). A refusal is kept whole where a failure is cut for a person,
     and a git call that never raises does not raise one;
  3. a history clone of a person's repository is not a partial one, whose blobs root would fetch;
  4. the HEAD probe of a repository with no commits yet runs as its owner (measured as root);
  5. `serving` leaves alone what is not its to change;
  6. the preview adapter's docstring says what its git calls do.
"""

TEST = NEW = "tests/test_the_remaining_git_calls_run_as_the_checkouts_owner.py"
SEED = ("tests/test_a_refused_push_of_the_seed_is_said.py::"
        "test_a_refused_push_of_the_seed_is_said_in_the_step_a_person_reads")
ROOT = "tests/test_git_run_as_root_leaves_the_repository_to_its_owner.py"
GITOWNER = "beeverforge/gitowner.py"


def _served(name: str) -> str:
    return f"{NEW}::test_each_call_is_served_by_the_owner[{name}]"


def _said(name: str) -> str:
    return f"{NEW}::test_each_call_says_why_when_git_refuses_the_owner[{name}]"


MUTATIONS = [
    # 1. served by the owner
    ("the product role's clones and pushes (writes, capabilities, imports) name no served side",
     "beeverforge/product/authoring.py",
     "        with gitowner.serving(args) as served:\n"
     '            p = subprocess.run(["git", *ident, *served], cwd=cwd, capture_output=True, '
     "text=True,\n",
     '        with gitowner.serving([]) as served:\n'
     '            served = args\n'
     '            p = subprocess.run(["git", *ident, *served], cwd=cwd, capture_output=True, '
     "text=True,\n",
     f"{NEW}::test_each_call_is_served_by_the_owner"),
    ("the manifest proposal's, the context onboarding's and the reachability probe's clones, "
     "pushes and ls-remotes name no served side",
     "beeverforge/onboarding/propose_manifest.py",
     "        with gitowner.serving(args) as served:\n",
     "        with gitowner.serving([]) as served:\n            served = args\n",
     f"{NEW}::test_each_call_is_served_by_the_owner"),
    ("the first source's push to the context names no served side",
     "beeverforge/product/before_code.py",
     "        with gitowner.serving(args, url) as served:\n",
     "        with gitowner.serving([]) as served:\n            served = args\n",
     _served("before_code")),
    ("the first source's clone of the context names no served side",
     "beeverforge/product/before_code.py",
     '                    gitpin.argv(["clone", "--no-local", "-q", *served,\n'
     '                                 *(["--branch", branch] if branch else []), "--", url,\n',
     '                    gitpin.argv(["clone", "--no-local", "-q",\n'
     '                                 *(["--branch", branch] if branch else []), "--", url,\n',
     _served("before_code")),
    ("the seeded context is probed as root", "beeverforge/product/onboard.py",
     '        has_a_commit = gitowner.run_git(where, ["rev-parse", "--verify", "main"], '
     "timeout=60)\n",
     '        has_a_commit = subprocess.run(["git", "-C", where, "rev-parse", "--verify", '
     '"main"],\n'
     "                                      capture_output=True, text=True, check=False)\n",
     _served("seeded")),
    ("the seeded context is cloned with no served side", "beeverforge/product/onboard.py",
     '                subprocess.run(gitpin.argv(["clone", "--no-local", "-q", *served, "--", '
     "where,\n",
     '                subprocess.run(gitpin.argv(["clone", "--no-local", "-q", "--", where,\n',
     _served("seeded")),
    ("the seeded context's push names no served side", "beeverforge/product/onboard.py",
     "            with gitowner.serving(args, where) as served:\n",
     "            with gitowner.serving([]) as served:\n                served = args\n",
     _served("seeded")),
    ("the box's clone names no served side", "beeverforge/runtime/boxed_job.py",
     '                gitpin.argv(["clone", "--no-local", "--no-single-branch", *served, "--", '
     "url,\n",
     '                gitpin.argv(["clone", "--no-local", "--no-single-branch", "--", url,\n',
     _served("boxed_job")),
    ("the context's map is published with no served side", "beeverforge/knowledge/pipeline.py",
     "        with gitowner.serving(args, forge) as served:\n",
     "        with gitowner.serving([]) as served:\n            served = args\n",
     _served("pipeline")),
    ("the push to origin is not read as the context's", "beeverforge/knowledge/pipeline.py",
     "        with gitowner.serving(args, forge) as served:\n",
     "        with gitowner.serving(args) as served:\n",
     _served("pipeline")),
    # 2. said
    ("a refused write of the product's role is a failed call that says nothing",
     "beeverforge/product/authoring.py",
     "        return 128, _Refused(_scrub(str(exc)))\n",
     '        return 128, _Refused("")\n',
     _said("authoring")),
    ("a refusal is cut for a person like any other failure", "beeverforge/product/authoring.py",
     "    return _scrub(out) if isinstance(out, _Refused) else _scrub(out)[-200:]\n",
     "    return _scrub(out)[-200:]\n",
     _said("authoring")),
    ("a refused push of the manifest proposal says nothing",
     "beeverforge/onboarding/propose_manifest.py",
     "        return 128, _Refused(scrub(str(exc)))\n",
     '        return 128, _Refused("")\n',
     f"{NEW}::test_a_refused_push_of_a_proposal_says_why"),
    ("a refusal is cut for the onboarding's person", "beeverforge/onboarding/propose_manifest.py",
     "    return scrub(out) if isinstance(out, _Refused) else scrub(out)[-most:]\n",
     "    return scrub(out)[-most:]\n",
     _said("onboarding")),
    ("a refused first source is not said", "beeverforge/product/before_code.py",
     '    except gitowner.Refused as exc:\n'
     '        raise Refused(UNAVAILABLE, f"{project.name}\'s context repository {cfg.docs_repo} '
     "could \"\n"
     '                                   f"not be reached as its owner: {scrub(str(exc))} — '
     "nothing \"\n"
     '                                   f"was written, so running this again is safe") '
     "from None\n",
     '    except gitowner.Refused:\n        raise\n',
     _said("before_code")),
    ("a refused seed is not said", "beeverforge/product/onboard.py",
     '        raise ValueError(f"the context repository {docs} could not be read: {exc}") '
     "from exc\n    if has_a_commit",
     '        raise ValueError("the context repository could not be read") from exc\n'
     "    if has_a_commit",
     _said("seeded")),
    ("a refused clone of the box says nothing of why", "beeverforge/runtime/boxed_job.py",
     '        raise RuntimeError(f"clone failed: {redact(str(exc))}") from exc\n',
     '        raise RuntimeError("clone failed") from exc\n',
     _said("boxed_job")),
    ("a refused call of the map's publication raises out of a git that never raises",
     "beeverforge/knowledge/pipeline.py",
     "            )\n    except gitowner.Refused as exc:\n        return 128, _redact(str(exc))\n",
     "            )\n",
     _said("pipeline")),
    ("a refused push of the seed says nothing of why", "beeverforge/product/onboard.py",
     '                raise ValueError(f"the context repository {docs} could not be written: "\n'
     '                                 f"{exc}") from exc\n',
     '                raise ValueError(f"the context repository {docs} could not be written") '
     "from exc\n",
     SEED),
    ("a refused push of the seed escapes as a bare refusal, never named as the seed's write",
     "beeverforge/product/onboard.py",
     "            except gitowner.Refused as exc:\n"
     '                raise ValueError(f"the context repository {docs} could not be written: "\n',
     "            except gitowner.Refused:\n"
     "                raise\n"
     "            if False:\n"
     '                raise ValueError(f"the context repository {docs} could not be written: "\n',
     SEED),
    ("a refused confirmation of a capability tells the person nothing of why",
     "beeverforge/product/capabilities.py",
     "        if isinstance(out, _Refused):\n"
     '            said = f"{said} ({why})"\n',
     "",
     _said("capabilities")),
    ("a capability's refusal is cut for the person like any other failure",
     "beeverforge/product/capabilities.py",
     "        why = _tail(out)\n",
     "        why = out[-200:]\n",
     _said("capabilities")),
    ("an import's refused clone is cut for the person", "beeverforge/product/importing.py",
     'detail=f"could not clone {docs_repo}: {_tail(out)}")',
     'detail=f"could not clone {docs_repo}: {out[-200:]}")',
     _said("importing")),
    ("the context onboarding's refused clone is cut for the person",
     "beeverforge/onboarding/onboard.py",
     'out.detail = f"could not clone {docs_repo}: {tail(log_out)}"',
     'out.detail = f"could not clone {docs_repo}: {log_out[-200:]}"',
     _said("onboarding")),
    ("the reachability probe's refusal is cut for the person", "beeverforge/product/onboard.py",
     'return False, f"{label} cannot read it — {tail(out, 240).strip()}"',
     'return False, f"{label} cannot read it — {scrub(out).strip()[-240:]}"',
     _said("reachability")),
    ("a refused clone of the context to publish is not logged", "beeverforge/knowledge/pipeline.py",
     '        _log.warning("knowledge: the context repository could not be cloned to publish '
     '(%s)",\n'
     '                     " ".join(out.split())[-2000:])\n',
     "        pass\n",
     _said("pipeline")),
    # 3. whole
    ("a history clone of a person's repository is partial",
     "beeverforge/onboarding/propose_manifest.py",
     '    kind = [] if served else ["--filter=blob:none"]\n',
     '    kind = ["--filter=blob:none"]\n',
     f"{NEW}::test_a_history_clone_of_the_owners_repository_asks_for_no_partial_clone"),
    ("a history clone of a person's repository is partial, measured as root",
     "beeverforge/onboarding/propose_manifest.py",
     '    kind = [] if served else ["--filter=blob:none"]\n',
     '    kind = ["--filter=blob:none"]\n',
     f"{ROOT}::test_a_history_clone_of_the_owners_repository_is_whole_and_fetches_nothing_later"),
    # 4. no commits yet, as root
    ("the HEAD probe of a repository with no commits runs as root", GITOWNER,
     '        probe = run_git(path, ["rev-parse", "--verify", "-q", "HEAD"], '
     "options=gitpin.HOOKLESS,\n"
     "                        timeout=10)\n",
     '        probe = subprocess.run(["git", *gitpin.HOOKLESS, "-C", str(path), "rev-parse",\n'
     '                                "--verify", "-q", "HEAD"], capture_output=True, text=True,\n'
     "                               timeout=10, check=False)\n",
     f"{ROOT}::test_a_repository_with_no_commits_yet_is_read_in_silence_as_root"),
    # 5. what is not `serving`'s to change
    ("a call that names its own served side is given a second", GITOWNER,
     "            or any(w.startswith((\"--upload-pack\", \"--receive-pack\")) for w in words)):\n",
     "            or False):\n",
     f"{NEW}::test_a_call_that_names_its_own_served_side_or_no_local_path_is_left_alone"),
    ("a subcommand that reaches no remote is given a served side", GITOWNER,
     '    side = _SERVES.get(gitpin.subcommand(words) or "")\n',
     '    side = _SERVES.get(gitpin.subcommand(words) or "", "upload-pack")\n',
     f"{NEW}::test_a_call_that_names_its_own_served_side_or_no_local_path_is_left_alone"),
    ("a push to a named remote is read as the first word after --", GITOWNER,
     "    target = target or (words[at + 1] if at + 1 < len(words) else \"\")\n",
     "    target = words[at + 1] if at + 1 < len(words) else \"\"\n",
     f"{NEW}::test_a_call_that_names_its_own_served_side_or_no_local_path_is_left_alone"),
    # 6. the docstring
    ("the preview adapter's docstring says every git call goes through _host",
     "beeverforge/adapters/preview/compose.py",
     "`_owners_read`, a read of the person's own repository",
     "a read of the person's own repository",
     f"{NEW}::test_the_preview_adapters_docstring_names_the_git_call_that_skips_host"),
]
