"""`main` is released every night by a workflow, and a hotfix is one action (#879), proven by
breaking it.

Run:  .venv/bin/python tools/mutate.py tools/mutations/879_main_is_released_every_night.py

Every step of a release was taken by hand. Now `.github/workflows/nightly-release.yml` takes them,
each decision being a function of `scripts/nightly_release.py`, and the upgrade rehearsal being
`scripts/rehearse-upgrade.sh`. The claims, each put back the way it could break:

  the hour       moved to 906_a_night_github_drops_a_run_of_is_released_all_the_same.py (#906)
  the plan       nothing without a fragment or a merge, or during a candidate; the night and the
                 hotfix are the next patch (#917); never over a release left half made; a hotfix
                 only when `main` carries nothing but fixes
  the checks     a release merges on all of CI and the review, on the latest run of each check,
                 and never on the note check that could not read the label
  the pull       the App's, on a branch that is not a release line; one rerun and no more; never
  request        merged over a refusal, a moved `main`, or a head it did not check
  the release    from a green CI only; no fragment left at the tagged commit; published and Latest
  the rehearsal  marks what a real installation holds, fails on any loss, runs this tree's CLI
                 the way the installer does, and removes what it made
  the workflow   the order of the jobs, who can read the App's key, and a night that says why
  the go         a night needs none; an admin's start is one; anybody else's waits for the team,
                 in an environment read before it is named, that deploys from `main` only
                 (#883); a go that does not pass is written in the issue, which closes, and a
                 re-run says it inherits the first run's go
  the scope      every pull request of a release names #881, and a closing word in its notes
                 never reaches its description
  the label      (#982) a merged pull request carrying `HOTFIX_LABEL`, in any case, or closing an
                 issue that does, dispatches one `patch` run from `main`; an empty label, an
                 unmerged pull request or another base starts nothing; the dispatched run asks
                 again, is always a patch, and waits for a release manager whoever started it
"""

TEST = "tests/test_main_is_released_every_night.py"
SCRIPT = "scripts/nightly_release.py"
MARKS = "scripts/rehearse_upgrade.py"
REHEARSAL = "scripts/rehearse-upgrade.sh"
WORKFLOW = ".github/workflows/nightly-release.yml"
RELEASING = "docs/RELEASING.md"

GO_ENVIRONMENT = ("    environment: ${{ needs.plan.outputs.go == 'release' && 'release'"
                  " || 'release-by-hand' }}\n")

MUTATIONS = [
    # ── the hour ────────────────────────────────────────────────────────────────────────────
    # RETIRED 2026-12-03: the two cron lines and the per-line `due` they broke are gone (#906).
    # The hour's claims, a night released once and by its first run after 02:00 in Lisbon, are
    # 906_a_night_github_drops_a_run_of_is_released_all_the_same.py's.

    # ── the plan ────────────────────────────────────────────────────────────────────────────
    # Re-pinned 2026-12-03 (#909): a night releases nothing when neither a fragment nor a merge.
    ("a night with no fragment and nothing merged releases", SCRIPT,
     "        if not fragments and not merged:\n            return Plan(False,",
     "        if False:\n            return Plan(False,"),

    ("the night releases over a candidate being tried", SCRIPT,
     "        if _CANDIDATE.match(declared):\n",
     "        if False:\n"),

    ("a release left half made is released over", SCRIPT,
     '    if _FINAL.match(declared) and f"v{declared}" not in [tag.strip() for tag in tags]:\n',
     "    if False:\n"),

    ("the last release is the newest tag, not the highest", SCRIPT,
     "    return max(finals) if finals else None\n",
     "    return finals[-1] if finals else None\n"),

    ("a candidate counts as a release", SCRIPT,
     '_FINAL_TAG = re.compile(r"^v(\\d+)\\.(\\d+)\\.(\\d+)$")\n',
     '_FINAL_TAG = re.compile(r"^v(\\d+)\\.(\\d+)\\.(\\d+)")\n'),

    ("a hotfix ships the features main carries", SCRIPT,
     "        if beyond:\n            raise Stop(",
     "        if False:\n            raise Stop("),

    ("an upgrade note passes as a fix without the fix it belongs to", SCRIPT,
     '(found["type"] in WITH_A_FIX and found["ref"] in fixed)',
     '(found["type"] in WITH_A_FIX)'),

    # Re-pinned (#917): the night is numbered as the next patch, as a hotfix is, and `minor` is
    # no longer a kind. The night and the hotfix are cut one at a time, so each has its own row.
    ("THE DEFECT: the night is numbered as a minor again", SCRIPT,
     '                          f"{previous}", following, previous)\n',
     '                          f"{previous}", f"{last[0]}.{last[1] + 1}.0", previous)\n'),

    ("a hotfix is numbered as a minor", SCRIPT,
     '                    following, previous)\n',
     '                    f"{last[0]}.{last[1] + 1}.0", previous)\n'),

    ("`minor` is a kind of night again", SCRIPT,
     '    if kind == "nightly":\n',
     '    if kind in ("nightly", "minor"):\n'),

    ("the command still takes `minor`", SCRIPT,
     '    planning.add_argument("--kind", required=True, choices=("nightly", "patch"))\n',
     '    planning.add_argument("--kind", required=True, choices=("nightly", "minor", "patch"))\n'),

    ("after a release main declares the next minor, not the next patch", SCRIPT,
     '    return f"{found.group(1)}.{found.group(2)}.{int(found.group(3)) + 1}.dev0"\n',
     '    return f"{found.group(1)}.{int(found.group(2)) + 1}.0.dev0"\n'),

    ("the rehearsal on a pull request goes to the next minor, not the next patch", SCRIPT,
     '    return "v{}.{}.{}".format(*last), f"v{last[0]}.{last[1]}.{last[2] + 1}"\n',
     '    return "v{}.{}.{}".format(*last), f"v{last[0]}.{last[1] + 1}.0"\n'),

    ("the version is written in one of the two files", SCRIPT,
     "        (root / PACKAGE, r'^__version__ = \"[^\"]+\"$', f'__version__ = \"{version}\"'),\n",
     ""),

    ("a command that stops does not say why in its output", SCRIPT,
     '        if os.environ.get("GITHUB_OUTPUT"):\n',
     "        if False:\n"),

    # ── the checks ──────────────────────────────────────────────────────────────────────────
    ("THE DEFECT: the review alone merges a release", SCRIPT,
     '    red = {name: run for name, run in latest.items() if run.get("conclusion") not in PASSED}\n',
     "    red = {}\n"),

    ("it is green before CI's last job exists", SCRIPT,
     "    unfinished += [name for name in EXPECTED if name not in latest]\n",
     ""),

    ("it is green or red while a check still runs", SCRIPT,
     '    if unfinished:\n        return Checks("waiting", tuple(unfinished))\n',
     ""),

    ("it merges without the review", SCRIPT,
     '    if review != "success":\n        return Checks("waiting", (REVIEW,))\n',
     ""),

    ("a review that refuses is waited out instead of stopping", SCRIPT,
     '    if review in ("failure", "error"):\n        return Checks("refused", (REVIEW,))\n',
     ""),

    ("the first run of a check is read, not the latest", SCRIPT,
     'if held is None or (run.get("started_at") or "", run["id"]) > (',
     'if held is None or (run.get("started_at") or "", run["id"]) < ('),

    ("a check run that was set aside is read", SCRIPT,
     '        if run["id"] in ignore:\n            continue\n',
     ""),

    # ── the pull request ────────────────────────────────────────────────────────────────────
    ("the label goes on before the note check that cannot read it is known", SCRIPT,
     "        while not unlabelled:\n",
     "        while False:\n"),

    ("the note check that read no label is read", SCRIPT,
     '            runs(), api(f"repos/{repo}/commits/{head}/statuses?per_page=100"), unlabelled\n',
     '            runs(), api(f"repos/{repo}/commits/{head}/statuses?per_page=100"), frozenset()\n'),

    ("THE DEFECT: it merges though main moved under its notes", SCRIPT,
     "        if now != base:\n",
     "        if False:\n"),

    ("a development version waits on main as a release does", SCRIPT,
     "    if final:\n        now = api(",
     "    if True:\n        now = api("),

    ("a development version assembles the notes", SCRIPT,
     "    if final:\n        used = len(",
     "    if True:\n        used = len("),

    ("the merge is not held to the head that was checked", SCRIPT,
     '                 "-f", f"sha={head}", "-f", f"commit_title={title} (#{number})")\n',
     '                 "-f", f"commit_title={title} (#{number})")\n'),

    ("a failed check stops the night at once, with no rerun", SCRIPT,
     "            if reran:\n                raise Stop(",
     "            if True:\n                raise Stop("),

    ("a check that fails again is started again for ever", SCRIPT,
     "            if reran:\n                raise Stop(",
     "            if False:\n                raise Stop("),

    ("the failed run GitHub still lists is taken for a second failure", SCRIPT,
     '        if seen.state == "red" and not seen.failed <= reran:\n',
     '        if seen.state == "red":\n'),

    ("the branch is a release line, which a ruleset keeps", SCRIPT,
     '    branch = f"version/{version}"\n',
     '    branch = f"release/{version}"\n'),

    ("git does not push with the App's token", SCRIPT,
     '        run(["gh", "auth", "setup-git"])\n',
     ""),

    ("the description closes the tracking issue at the merge", SCRIPT,
     '    tracked = f", tracked in #{issue}" if issue else ""\n',
     '    tracked = f", closes #{issue}" if issue else ""\n'),

    ("a description longer than GitHub holds is sent", SCRIPT,
     "    if len(whole) <= 60000:\n",
     "    if True:\n"),

    ("main moving is an ordinary failure, so nothing is tried again", SCRIPT,
     "        return MOVED\n",
     "        return 1\n"),

    # ── the release ─────────────────────────────────────────────────────────────────────────
    ("THE DEFECT: a release starts from a red CI", SCRIPT,
     '            if found["conclusion"] == "success":\n                return found["url"]\n',
     '            if True:\n                return found["url"]\n'),

    ("a pull request's CI run passes for main's", SCRIPT,
     '"--commit", sha, "--event", "push", repo=repo)',
     '"--commit", sha, repo=repo)'),

    ("the fragments are read at the checkout, not at the commit to be tagged", SCRIPT,
     '    listed = run(["git", "ls-tree", "--name-only", sha, f"{FRAGMENTS}/"])\n',
     '    listed = run(["git", "ls-tree", "--name-only", "HEAD", f"{FRAGMENTS}/"])\n'),

    ("a release workflow that failed passes for a publication", SCRIPT,
     '            if found["conclusion"] != "success":\n',
     "            if False:\n"),

    ("a release that is not Latest passes", SCRIPT,
     "    if latest != tag:\n",
     "    if False:\n"),

    # ── the rehearsal: what it writes and reads back ────────────────────────────────────────
    ("the ports are left on their defaults, so one put back is not seen", MARKS,
     "    wanted.update(MOVED_PORTS)\n",
     ""),

    ("a credential the previous release wrote no row for is not marked", MARKS,
     "    for key in list(rows(text)) + list(ALWAYS_MARKED):\n",
     "    for key in list(rows(text)):\n"),

    ("no row is added by hand", MARKS,
     "    wanted[HAND_ROW[0]] = HAND_ROW[1]\n",
     ""),

    ("THE DEFECT: a value the upgrade changed passes", MARKS,
     # RE-PINNED 2026-12-11 (BeeverForge/beeverforge-panel#9): a default the platform renamed is
     # the one change allowed, on the same line
     "        elif now[key] != value and not renamed(key, value, now[key]):\n",
     "        elif False:\n"),

    ("a pin that did not move passes", MARKS,
     "    if now.get(PIN) != version:\n",
     "    if False:\n"),

    ("a file already pinned to the new version passes", MARKS,
     "    if was.get(PIN) == version:\n",
     "    if False:\n"),

    ("a port Compose does not publish passes", MARKS,
     "            if port not in serving:\n",
     "            if False:\n"),

    ("quotes alone are a value lost", MARKS,
     "        return value[1:-1]\n",
     "        return value\n"),

    ("the comparison never fails the rehearsal", MARKS,
     "    return 1 if found else 0\n",
     "    return 0\n"),

    # ── the rehearsal: the script ───────────────────────────────────────────────────────────
    ("the new CLI is built from wherever the script is run", REHEARSAL,
     'docker build --quiet -f "$ROOT/docker/cli.Dockerfile"',
     'docker build --quiet -f "docker/cli.Dockerfile"'),

    ("the upgrade is run without --force", REHEARSAL,
     'init_as_the_installer_does "$ROOT/install.sh" "$rehearsal_to" 1 )',
     'init_as_the_installer_does "$ROOT/install.sh" "$rehearsal_to" 0 )'),

    ("the previous release's CLI is run under the new version", REHEARSAL,
     'init_as_the_installer_does "$rehearsal_scratch/previous/install.sh" "$rehearsal_from" 0\n',
     'init_as_the_installer_does "$rehearsal_scratch/previous/install.sh" "$rehearsal_to" 0\n'),

    ("the rehearsal leaves its images and its directory behind", REHEARSAL,
     "trap cleanup EXIT\n",
     ""),

    ("a version something published is rehearsed, and its image removed", REHEARSAL,
     'if docker image inspect "$rehearsal_new_cli" >/dev/null 2>&1; then\n',
     "if false; then\n"),

    ("an installer that does not match its release is run", REHEARSAL,
     "    || stop \"the installer of $rehearsal_from does not match its release's SHA256SUMS\"\n",
     "    || true\n"),

    ("a rehearsal that found a loss passes", REHEARSAL,
     'exit "$rehearsal_result"\n',
     "exit 0\n"),

    ("a CLI that was given is removed like one that was built", REHEARSAL,
     '    say "given: $rehearsal_cli"\n',
     '    say "given: $rehearsal_cli"\n    rehearsal_built=1\n'),

    # ── the workflow ────────────────────────────────────────────────────────────────────────
    ("a step that pipes a failed command into tee passes", WORKFLOW,
     "    shell: bash\n",
     "    shell: sh\n"),

    ("a second run cancels a release half made", WORKFLOW,
     "  cancel-in-progress: false\n",
     "  cancel-in-progress: true\n"),

    ("THE DEFECT: the tag does not wait for the rehearsal", WORKFLOW,
     "    needs: [plan, version, rehearse]\n",
     "    needs: [plan, version]\n"),

    ("the rehearsal job can read the App's key", WORKFLOW,
     "    name: the upgrade rehearsal\n    needs: [plan, version]\n",
     "    name: the upgrade rehearsal\n    needs: [plan, version]\n    environment: release\n"),

    ("the second try runs whether main moved or not", WORKFLOW,
     "        name: once more, because main moved while the first was checked\n"
     "        if: steps.first.outputs.moved == 'true'\n",
     "        name: once more, because main moved while the first was checked\n"),

    ("a commit that still holds a fragment is tagged", WORKFLOW,
     '        run: python scripts/nightly_release.py left "$SHA"\n',
     "        run: true\n"),

    ("the tag is pushed with the workflow's own token, which starts no release", WORKFLOW,
     "          GH_TOKEN: ${{ steps.app.outputs.token }}\n"
     "          AUTHOR: ${{ steps.app.outputs.app-slug }}\n"
     "        run: |\n          gh auth setup-git\n",
     "          GH_TOKEN: ${{ github.token }}\n"
     "          AUTHOR: ${{ steps.app.outputs.app-slug }}\n"
     "        run: |\n          gh auth setup-git\n"),

    ("the checkout of the tag job keeps a token in the repository's configuration", WORKFLOW,
     "          ref: ${{ needs.version.outputs.sha }}\n          persist-credentials: false\n",
     "          ref: ${{ needs.version.outputs.sha }}\n          persist-credentials: true\n"),

    ("the publication is not waited for", WORKFLOW,
     '        run: python3 scripts/nightly_release.py published "$TAG"\n',
     "        run: true\n"),

    ("a night that could not start tells nobody", WORKFLOW,
     "    if: failure()\n",
     "    if: false\n"),

    ("a fork's schedule releases too", WORKFLOW,
     # Re-pinned (#1207): a merge's run is a push to `main`.
     "    if: github.repository == 'BeeverForge/beeverforge-oss' && "
     "github.event_name != 'push'\n",
     "    if: github.event_name != 'push'\n"),

    # ── the go ────────────────────────────────────────────────────────────────────────────
    ("THE DEFECT: anybody who can write starts a release, and the App tags it", SCRIPT,
     "    if merge is None and _is_admin(actor, repo=repo, run=run):\n        return ENVIRONMENT,",
     "    if True:\n        return ENVIRONMENT,"),

    ("a maintainer's role is read as an admin's", SCRIPT,
     '        return role.get("permission") == "admin"\n',
     '        return role.get("permission") in ("admin", "maintain", "write")\n'),

    ("a role that cannot be read is an admin's", SCRIPT,
     "    except (Stop, ValueError, AttributeError):\n        return False\n",
     "    except (Stop, ValueError, AttributeError):\n        return True\n"),

    ("a night started again by a person is still the night's", SCRIPT,
     '    if event == "schedule" and attempt == 1:\n',
     '    if event == "schedule":\n'),

    ("an environment that asks nobody lets the run through", SCRIPT,
     "    if not asked:\n        raise Stop(",
     "    if False:\n        raise Stop("),

    ("an environment that asks somebody besides the team lets the run through", SCRIPT,
     '    if asked != [f"Team {MANAGERS}"]:\n',
     '    if f"Team {MANAGERS}" not in asked:\n'),

    ("an environment that cannot be read is taken as asking nobody", SCRIPT,
     '        raise Stop(f"{cannot}could not be read ({error}){setup}") from None\n',
     '        return BY_HAND, "unread"\n'),

    ("the job `go` waits in the environment that holds the key", WORKFLOW,
     GO_ENVIRONMENT,
     "    environment: release\n"),

    ("an answer that is not `release` goes through without a wait", WORKFLOW,
     GO_ENVIRONMENT,
     "    environment: ${{ needs.plan.outputs.go == 'release-by-hand' && 'release-by-hand'"
     " || 'release' }}\n"),

    ("the version pull request does not wait for the go", WORKFLOW,
     "    needs: [plan, go]\n    if: needs.plan.outputs.release == 'true'\n",
     "    needs: plan\n    if: needs.plan.outputs.release == 'true'\n"),

    # Re-pinned (#1136): `kind` and `due` are given the same flags now; this is the go's.
    ("the run is asked about whoever started its first attempt", WORKFLOW,
     'go --event "$GITHUB_EVENT_NAME" --attempt "$GITHUB_RUN_ATTEMPT" '
     '--actor "$GITHUB_TRIGGERING_ACTOR"',
     'go --event "$GITHUB_EVENT_NAME" --attempt "$GITHUB_RUN_ATTEMPT" --actor "$GITHUB_ACTOR"'),

    # Added (#883): the go a person's start waits for is a go for `main` only.
    ("THE DEFECT: a start by hand never reads the branches its environment deploys from", SCRIPT,
     "    _from_main_only(rules, run, repo, cannot, setup)\n",
     ""),

    ("an environment that deploys from every branch lets the run through", SCRIPT,
     "    if not policy.get(\"custom_branch_policies\"):\n",
     "    if False:\n"),

    ("an environment that deploys from main and another branch lets the run through", SCRIPT,
     '    if named != [f"branch {MAIN}"]:\n',
     '    if f"branch {MAIN}" not in named:\n'),

    ("branches that cannot be read are taken as main alone", SCRIPT,
     '        raise Stop(f"{cannot}could not have its branches read ({error}){setup}") from None\n',
     '        listed = {"branch_policies": [{"name": MAIN}]}\n'),

    # Added (#883): a go that did not pass is written in the issue, which closes.
    ("THE DEFECT: a refused go leaves its tracking issue open and empty", WORKFLOW,
     '          gh issue comment "$ISSUE" --repo "$GITHUB_REPOSITORY" --body-file '
     '"$RUNNER_TEMP/comment.md"\n          gh issue close "$ISSUE" --repo "$GITHUB_REPOSITORY" '
     '--reason "not planned"\n',
     "          true\n"),

    ("the issue is written in and left open", WORKFLOW,
     '          gh issue close "$ISSUE" --repo "$GITHUB_REPOSITORY" --reason "not planned"\n',
     ""),

    ("a go cancelled while it waited is not written", WORKFLOW,
     " || needs.go.result == 'cancelled')",
     ")"),

    ("the job runs past a plan that was skipped", WORKFLOW,
     "    if: always() && needs.plan.outputs.issue != '' && ",
     "    if: always() && "),

    ("the job does not wait for the go it writes about", WORKFLOW,
     "    needs: [plan, go]\n    if: always()",
     "    needs: plan\n    if: always()"),

    ("a cancelled go is said to be refused", WORKFLOW,
     '          if [ "$GO" = "cancelled" ]; then\n',
     '          if [ "$GO" = "never" ]; then\n'),

    ("the comment does not say how to release", WORKFLOW,
     " To release, start the release again, or re-run",
     " Re-run"),

    ("the go's log does not say a re-run inherits it", WORKFLOW,
     '          echo "\\"Re-run failed jobs\\" inherits this go: it runs neither the plan nor '
     'this job again, and tags the commit that already merged only once the rehearsal passed on '
     'it."\n',
     ""),

    # RETIRED 2026-12-12: "the page no longer says a re-run inherits the first run's go":
    # (#883) #1128: no test pins the wording of docs/RELEASING.md any more; the behaviour the
    # sentence describes is asserted on the workflow's steps and the script.

    # Added (#883, review of 40a9e26): each cause said, and a re-run after a refusal.
    ("an environment that deploys from protected branches is said to allow every branch", SCRIPT,
     '"the protected branches" if policy.get("protected_branches") else "every branch"',
     '"every branch"'),

    ("a go whose job could not start is said to be refused", WORKFLOW,
     ", or its job could not start: the run's page says which\"\n",
     "\"\n"),

    ("the comment does not say a re-run asks for the go again", WORKFLOW,
     " or re-run all of this run's jobs: that asks for the go again. An admin can re-run its failed "
     "jobs alone: that asks for the go again too, and reopens this issue once it is given",
     ""),

    ("THE DEFECT: a re-run given its go goes on into a closed issue", WORKFLOW,
     '            gh issue reopen "$ISSUE" --repo "$GITHUB_REPOSITORY" --comment',
     '            true || gh issue reopen "$ISSUE" --repo "$GITHUB_REPOSITORY" --comment'),

    ("an open issue is reopened and a closed one is not", WORKFLOW,
     '--json state --jq .state)" = "CLOSED" ]; then\n',
     '--json state --jq .state)" = "OPEN" ]; then\n'),

    ("the reopen step runs only on a first attempt", WORKFLOW,
     "        if: github.run_attempt != '1'\n",
     "        if: github.run_attempt == '1'\n"),

    # RETIRED 2026-12-12: "the page does not say a refused run's re-run asks for the go
    # again": (#883) #1128: no test pins the wording of docs/RELEASING.md any more; the
    # behaviour the sentence describes is asserted on the workflow's steps and the script.

    # Added (#883, review of a0a838f).
    ("a late re-run reopens an old issue before `still` stops it", WORKFLOW,
     '      - id: still\n        name: main still releases what the plan said\n        env:\n          MERGE: ${{ needs.plan.outputs.merge }}\n        run: python3 scripts/nightly_release.py plan --kind "$KIND" --merge "$MERGE" --still "$VERSION"\n\n      # A RE-RUN GIVEN ITS GO AFTER A REFUSAL REOPENS THE TRACKING ISSUE (#883): `refused` closed\n      # it, and the release that goes on now writes each step there. After `still`: a late re-run of\n      # a night another run released stops there, and reopens nothing.\n      - id: reopen\n        name: a re-run that got its go reopens the tracking issue\n        if: github.run_attempt != \'1\'\n        env:\n          GH_TOKEN: ${{ github.token }}\n        run: |\n          if [ "$(gh issue view "$ISSUE" --repo "$GITHUB_REPOSITORY" --json state --jq .state)" = "CLOSED" ]; then\n            gh issue reopen "$ISSUE" --repo "$GITHUB_REPOSITORY" --comment "**This run\'s failed jobs were re-run, and the release got its go:** it goes on, and this issue is open again. $RUN"\n          fi\n',
     '      # A RE-RUN GIVEN ITS GO AFTER A REFUSAL REOPENS THE TRACKING ISSUE (#883): `refused` closed\n      # it, and the release that goes on now writes each step there. After `still`: a late re-run of\n      # a night another run released stops there, and reopens nothing.\n      - id: reopen\n        name: a re-run that got its go reopens the tracking issue\n        if: github.run_attempt != \'1\'\n        env:\n          GH_TOKEN: ${{ github.token }}\n        run: |\n          if [ "$(gh issue view "$ISSUE" --repo "$GITHUB_REPOSITORY" --json state --jq .state)" = "CLOSED" ]; then\n            gh issue reopen "$ISSUE" --repo "$GITHUB_REPOSITORY" --comment "**This run\'s failed jobs were re-run, and the release got its go:** it goes on, and this issue is open again. $RUN"\n          fi\n\n      - id: still\n        name: main still releases what the plan said\n        env:\n          MERGE: ${{ needs.plan.outputs.merge }}\n        run: python3 scripts/nightly_release.py plan --kind "$KIND" --merge "$MERGE" --still "$VERSION"\n'),

    # RETIRED 2026-12-12: "the setup does not say the environment deploys from main only":
    # (#883) #1128: no test pins the wording of docs/RELEASING.md any more; the behaviour the
    # sentence describes is asserted on the workflow's steps and the script.

    # RETIRED 2026-12-12: "the page says a re-run always rehearses again": (#883) #1128: no
    # test pins the wording of docs/RELEASING.md any more; the behaviour the sentence
    # describes is asserted on the workflow's steps and the script.

    # Added (#883, review of 9d2fd1e).
    # RETIRED 2026-12-12: "the page says only a refused go closes the issue": (#883) #1128: no
    # test pins the wording of docs/RELEASING.md any more; the behaviour the sentence
    # describes is asserted on the workflow's steps and the script.

    # ── the label (#982) ──────────────────────────────────────────────────────────────────
    # Re-pinned (#1128): the dispatch moved from the merge job into the script's `hotfix`.
    ("THE DEFECT: a merged fix carrying the label starts nothing", SCRIPT,
     '    if why:\n        run(["gh", "workflow", "run", "nightly-release.yml",',
     '    if False:\n        run(["gh", "workflow", "run", "nightly-release.yml",'),

    # Added (#1128): the merge job only calls the script now.
    ("the merge job no longer calls the command that starts the hotfix", WORKFLOW,
     # Re-pinned (#1207): the command is given the pushed commit.
     '        run: python3 scripts/nightly_release.py hotfix --label "$HOTFIX_LABEL" --commit "$COMMIT"',
     '        run: true'),

    ("the label is matched with its case", SCRIPT,
     '        on = any(str(one.get("name", "")).casefold() == wanted\n',
     '        on = any(str(one.get("name", "")) == wanted\n'),

    ("an empty label is a label every pull request is asked about", SCRIPT,
     '    if not wanted:\n        return "", None\n',
     '    if False:\n        return "", None\n'),

    # RETIRED 2026-12-12: "a pull request closed without its merge starts a hotfix" survived once
    # a label counts only as it was at the merge (review of 4160808): a pull request that is not
    # merged has no `mergedAt`, so no label counts and the cut cannot be seen. The `merged` check
    # stays as the line that says it; the label-at-the-merge rows prove the refusal.

    ("a pull request merged into another branch starts a hotfix", SCRIPT,
     '    if not merged.get("merged") or merged.get("baseRefName") != "main":\n',
     '    if not merged.get("merged"):\n'),

    ("an issue the pull request closes is not read", SCRIPT,
     "    for issue in issues:\n        try:\n            found = _asked(",
     "    for issue in []:\n        try:\n            found = _asked("),

    ("an issue of another repository is read as this one's", SCRIPT,
     '                  if (one.get("repository") or {}).get("nameWithOwner") == repo]\n',
     "                  ]\n"),

    ("THE DEFECT: an issue another pull request closed, months ago, starts a hotfix", SCRIPT,
     "                or closer.get(\"number\") != pull:\n",
     "                or False:\n"),

    ("an issue still open starts a hotfix", SCRIPT,
     '        if found.get("state") != "CLOSED" or closer',
     "        if False or closer"),

    ("THE DEFECT: a label anybody put on is a request", SCRIPT,
     '                roles[login] = (role.get("role_name") in TRIAGE\n',
     "                roles[login] = (True\n"),

    ("THE DEFECT: a role that cannot be read is read as nobody's, and no hotfix starts", SCRIPT,
     '                if "HTTP 404" not in str(error):\n',
     "                if False:\n"),

    ("a login GitHub no longer knows stops the run instead of being nobody", SCRIPT,
     '                if "HTTP 404" not in str(error):\n',
     "                if True:\n"),

    ("a command that stops says why in its log and output only", SCRIPT,
     '        if os.environ.get("GITHUB_STEP_SUMMARY"):\n',
     "        if False:\n"),

    ("the first person who put the label on counts, not the last", SCRIPT,
     '        login = (put[-1].get("actor")',
     '        login = (put[0].get("actor")'),

    ("THE DEFECT: a label put on after the merge starts a hotfix", SCRIPT,
     '               and str(event.get("createdAt", "")) <= merged_at]\n',
     "               ]\n"),

    ("a label taken off before the merge, put back after it, starts a hotfix", SCRIPT,
     '        if not on or not put or put[-1].get("__typename") != "LabeledEvent":\n',
     "        if not on or not put:\n"),

    ("an input that is not a number is taken as one", SCRIPT,
     "    if not given.strip().isdigit():\n",
     "    if False:\n"),

    ("the check again reads the closing links, which an edited description changes", SCRIPT,
     "            issues = ([given] if given is not None else []) if args.started else None\n",
     "            issues = None\n"),

    ("an admin who starts a merge's run gives its go", SCRIPT,
     "    if merge is None and _is_admin(actor, repo=repo, run=run):\n",
     "    if _is_admin(actor, repo=repo, run=run):\n"),

    ("the run a merge dispatched releases though that merge starts no hotfix", SCRIPT,
     "            if args.started and not why:\n",
     "            if False:\n"),

    ("the run a merge dispatched does not ask again", WORKFLOW,
     '--issue "$ISSUE" --started |',
     '--issue "$ISSUE" |'),

    # Re-pinned (#1128): the dispatch is the script's `start_hotfix`.
    ("the dispatch does not say which issue the first check found", SCRIPT,
     '"-f", f"merge={pull}", "-f", f"issue={issue or \'\'}"]',
     '"-f", f"merge={pull}"]'),

    # Re-pinned (#1207): a push carries no pull request; the script finds the merged one.
    ("the merge job runs for a pull request closed without a merge", SCRIPT,
     '        made = [int(one["number"]) for one in listed\n'
     '                if one.get("merged_at") and',
     '        made = [int(one["number"]) for one in listed\n'
     '                if True and'),

    ("the merge job checks out the pull request's head", WORKFLOW,
     "          ref: main\n          persist-credentials: false\n      - id: hotfix\n",
     "          ref: ${{ github.event.pull_request.head.sha }}\n"
     "          persist-credentials: false\n      - id: hotfix\n"),

    # Re-pinned (#1128): the dispatch is the script's `start_hotfix`.
    ("a merge dispatches the night's kind, which ships features", SCRIPT,
     '"-f", "kind=patch", "-f", f"merge={pull}"',
     '"-f", "kind=nightly", "-f", f"merge={pull}"'),

    # Re-pinned (#1136): the kind is the script's `kind_of` now, not the workflow's `KIND`.
    ("a run a merge started plans as the night when kind says so", SCRIPT,
     '    if merge:\n        return "patch", _number(merge, "merge")\n',
     '    if False:\n        return "patch", _number(merge, "merge")\n'),

    # Re-pinned (#1207): the merge's run is a push; a label is an event only by another trigger.
    ("a label put on after the merge starts a hotfix", WORKFLOW,
     "  push:\n    branches: [main]\n\n",
     "  push:\n    branches: [main]\n  pull_request_target:\n    types: [labeled]\n\n"),

    ("the run a merge makes replaces a release waiting in the group", WORKFLOW,
     # Re-pinned (#1207): a merge's run is a push, in a group of its own per commit.
     "  group: ${{ github.event_name == 'push' && "
     "format('nightly-release-merge-{0}', github.sha) || "
     "'nightly-release' }}\n",
     "  group: nightly-release\n"),

    ("the run a merge makes plans a release itself", WORKFLOW,
     # Re-pinned (#1207): a merge's run is a push to `main`.
     "    if: github.repository == 'BeeverForge/beeverforge-oss' && "
     "github.event_name != 'push'\n",
     "    if: github.repository == 'BeeverForge/beeverforge-oss'\n"),

    # Re-pinned (#1136): the go is given the night's trigger after the merge.
    ("the go is not told a merge started the run", WORKFLOW,
     '--actor "$GITHUB_TRIGGERING_ACTOR" --merge "$MERGE" --trigger',
     '--actor "$GITHUB_TRIGGERING_ACTOR" --trigger'),

    # Re-pinned (#1128): the tracking issue's body is the script's `tracking_body`.
    ("the tracking issue does not say which merge and label started it", SCRIPT,
     '            f"- {why}",\n',
     ""),

    ("THE DEFECT: a hotfix holds the night's runs back, and its tracking issue says nothing", SCRIPT,
     "            \"- **while this run waits for a release manager's go, the night's runs wait behind \"",
     "            \"- **while this run waits \""),

    # ── what cannot be read (review of 9c1e9c7) ────────────────────────────────────────────
    ("THE DEFECT: a GraphQL read the network drops is never tried again", SCRIPT,
     '    if command[:3] == ["gh", "api", "graphql"]:\n',
     "    if False:\n"),

    ("a GraphQL mutation is tried again like a read", SCRIPT,
     '        return bool(asked) and all(query.startswith(("query", "{")) for query in asked) \\\n',
     "        return bool(asked) and True \\\n"),

    ("THE DEFECT: a pull request that cannot be read is read as no label", SCRIPT,
     '        raise Stop(f"pull request #{pull} could not be read ({error}), so whether it starts a "\n'
     '                   f"hotfix is not known; {by_hand}") from None\n',
     '        return "", None\n'),

    ("an issue that cannot be read is skipped", SCRIPT,
     '            raise Stop(f"issue #{issue} could not be read ({error}); pull request #{pull} closed "\n'
     '                       f"it, so whether it starts a hotfix is not known; {by_hand}") from None\n',
     "            continue\n"),

    ("a job runs past a plan that was skipped", WORKFLOW,
     "    if: failure()\n",
     "    if: always()\n"),

    # ── two close merges are one release (review of 42f2609) ──────────────────────────────
    ("THE DEFECT: the later of two close merges releases a second patch, or fails", SCRIPT,
     "        if merge is not None and not fragments \\\n",
     "        if False and not fragments \\\n"),

    ("the run for a merge still to release, with no fragment, ends green", SCRIPT,
     '                and not any(f"(#{merge})" in subject for _, _, subject in merged):\n',
     "                and True:\n"),

    ("the plan is not told a merge started the run", WORKFLOW,
     'plan --kind "$KIND" --merge "$MERGE" | tee',
     'plan --kind "$KIND" | tee'),

    ("THE DEFECT: at its go a run releases what merged since its plan unchecked", SCRIPT,
     "            if args.still and (not found.release or found.version != args.still):\n",
     "            if False:\n"),

    ("at its go a run releases another version than it planned", SCRIPT,
     "            if args.still and (not found.release or found.version != args.still):\n",
     "            if args.still and not found.release:\n"),

    ("the version job does not plan main again at its go", WORKFLOW,
     '        run: python3 scripts/nightly_release.py plan --kind "$KIND" --merge "$MERGE" '
     '--still "$VERSION"\n',
     "        run: true\n"),

    # ── the night, beside the runs a merge makes (review of 42f2609) ──────────────────────
    ("THE DEFECT: the runs of a busy day past the first page are not read", SCRIPT,
     "        if len(runs) < 100:\n            return sorted(found)\n",
     "        return sorted(found)\n"),

    ("the jobs of every run a merge made are read", SCRIPT,
     # Re-pinned (#1207): a merge's run is a push, or a blocked `pull_request_target` before it.
     '            if other["id"] == this_run or other.get("event") in MERGE_EVENTS:\n',
     '            if other["id"] == this_run:\n'),

    # Re-pinned (#1136): the line also lets the night's trigger's run through.
    ("THE DEFECT: a hotfix refused at its plan takes the night", SCRIPT,
     '    if event == "workflow_dispatch" and not (trigger',
     "    if False and not (trigger"),

    ("a run started by hand takes the night whether it tagged or not", SCRIPT,
     '        return any(job.get("name") == TAG_JOB and job.get("conclusion") == "success"\n',
     '        return any(job.get("name") == TAG_JOB\n'),

    # ── the scope ─────────────────────────────────────────────────────────────────────────
    ("THE DEFECT: a release's pull request names no scope, and the review cannot pass it", SCRIPT,
     '        f"Closes #{SCOPE}, the issue',
     '        f"See #{SCOPE}, the issue'),

    ("the development version's pull request names no scope", SCRIPT,
     '            f"patch{tracked} (`docs/RELEASING.md`, \\"Versions\\").{by}\\n\\n{scope}"\n',
     '            f"patch{tracked} (`docs/RELEASING.md`, \\"Versions\\").{by}\\n\\n"\n'),

    ("a closing word in the notes reaches the description", SCRIPT,
     "    if _CLOSING.search(notes):\n",
     "    if False:\n"),

    # Re-pinned (#1128): the page no longer names it; a test holds the value itself.
    ("the scope is another issue", SCRIPT,
     "SCOPE = 881\n",
     "SCOPE = 882\n"),

    # ── the rehearsal's installer ─────────────────────────────────────────────────────────
    ("an installer without a function the rehearsal calls is run anyway", REHEARSAL,
     '            || stop "the installer of $rehearsal_version has no function',
     '            || say "the installer of $rehearsal_version has no function'),

    # ── the installer and the docs ──────────────────────────────────────────────────────────
    ("the installer no longer ends with the line the rehearsal cuts", "install.sh",
     'main "$@"\n',
     'main "$@"\nexit 0\n'),

    # RETIRED 2026-12-12: "the page still says the night is made by hand": #1128: no test pins
    # the wording of docs/RELEASING.md any more; the behaviour the sentence describes is
    # asserted on the script.

    # RETIRED 2026-12-12: "the page says the night is the next minor again": #1128: no test
    # pins the wording of docs/RELEASING.md any more; the behaviour the sentence describes is
    # asserted on the script.

    # Added (#1128, review of 40c95e0): what only the workflow says, held by parsed-YAML tests.
    ('a failed version pull request writes nothing in the tracking issue', WORKFLOW,
     '      - name: write it in the tracking issue\n        if: always()\n        env:\n          GH_TOKEN: ${{ github.token }}\n          SHA: ${{ steps.second.outputs.sha || steps.first.outputs.sha }}\n          STOPPED: ${{ steps.rerun',
     '      - name: write it in the tracking issue\n        env:\n          GH_TOKEN: ${{ github.token }}\n          SHA: ${{ steps.second.outputs.sha || steps.first.outputs.sha }}\n          STOPPED: ${{ steps.rerun'),

    ('the rehearsal runs on main, not on the commit to be tagged', WORKFLOW,
     '      - uses: actions/checkout@v4\n        with:\n          ref: ${{ needs.version.outputs.sha }}\n      - name: from the last release',
     '      - uses: actions/checkout@v4\n        with:\n          ref: main\n      - name: from the last release'),

    ("the App's token is made before main is planned again at the go", WORKFLOW,
     '      - id: still\n        name: main still releases what the plan said\n        env:\n          MERGE: ${{ needs.plan.outputs.merge }}\n        run: python3 scripts/nightly_release.py plan --kind "$KIND" --merge "$MERGE" --still "$VERSION"\n\n      # A RE-RUN GIVEN ITS GO AFTER A REFUSAL REOPENS THE TRACKING ISSUE (#883): `refused` closed\n      # it, and the release that goes on now writes each step there. After `still`: a late re-run of\n      # a night another run released stops there, and reopens nothing.\n      - id: reopen\n        name: a re-run that got its go reopens the tracking issue\n        if: github.run_attempt != \'1\'\n        env:\n          GH_TOKEN: ${{ github.token }}\n        run: |\n          if [ "$(gh issue view "$ISSUE" --repo "$GITHUB_REPOSITORY" --json state --jq .state)" = "CLOSED" ]; then\n            gh issue reopen "$ISSUE" --repo "$GITHUB_REPOSITORY" --comment "**This run\'s failed jobs were re-run, and the release got its go:** it goes on, and this issue is open again. $RUN"\n          fi\n\n      - id: app\n        uses: actions/create-github-app-token@v2\n        with:\n          app-id: ${{ vars.RELEASE_APP_ID }}\n          private-key: ${{ secrets.RELEASE_APP_PRIVATE_KEY }}\n      - id: first\n',
     '      - id: app\n        uses: actions/create-github-app-token@v2\n        with:\n          app-id: ${{ vars.RELEASE_APP_ID }}\n          private-key: ${{ secrets.RELEASE_APP_PRIVATE_KEY }}\n      - id: still\n        name: main still releases what the plan said\n        env:\n          MERGE: ${{ needs.plan.outputs.merge }}\n        run: python3 scripts/nightly_release.py plan --kind "$KIND" --merge "$MERGE" --still "$VERSION"\n\n      # A RE-RUN GIVEN ITS GO AFTER A REFUSAL REOPENS THE TRACKING ISSUE (#883): `refused` closed\n      # it, and the release that goes on now writes each step there. After `still`: a late re-run of\n      # a night another run released stops there, and reopens nothing.\n      - id: reopen\n        name: a re-run that got its go reopens the tracking issue\n        if: github.run_attempt != \'1\'\n        env:\n          GH_TOKEN: ${{ github.token }}\n        run: |\n          if [ "$(gh issue view "$ISSUE" --repo "$GITHUB_REPOSITORY" --json state --jq .state)" = "CLOSED" ]; then\n            gh issue reopen "$ISSUE" --repo "$GITHUB_REPOSITORY" --comment "**This run\'s failed jobs were re-run, and the release got its go:** it goes on, and this issue is open again. $RUN"\n          fi\n\n      - id: first\n'),

    ("the tag job's token is made at its start, before the checkout", WORKFLOW,
     '    steps:\n      - uses: actions/checkout@v4\n        with:\n          ref: ${{ needs.version.outputs.sha }}\n          persist-credentials: false\n\n      # THE GO IS THE ATTEMPT\'S IT WAS GIVEN IN (#969): a re-run of some jobs reuses `plan`\'s answer\n      # and asks nobody. Before any token of the App, and never read from the job `go`.\n      - id: rerun\n        name: this attempt has the run\'s go\n        env:\n          GH_TOKEN: ${{ github.token }}\n          GIVEN: ${{ needs.plan.outputs.attempt }}\n        run: python3 scripts/nightly_release.py rerun --attempt "$GITHUB_RUN_ATTEMPT" --given "$GIVEN" --actor "$GITHUB_TRIGGERING_ACTOR"\n\n      - id: app\n        uses: actions/create-github-app-token@v2\n        with:\n          app-id: ${{ vars.RELEASE_APP_ID }}\n          private-key: ${{ secrets.RELEASE_APP_PRIVATE_KEY }}\n',
     '    steps:\n      - id: app\n        uses: actions/create-github-app-token@v2\n        with:\n          app-id: ${{ vars.RELEASE_APP_ID }}\n          private-key: ${{ secrets.RELEASE_APP_PRIVATE_KEY }}\n      - uses: actions/checkout@v4\n        with:\n          ref: ${{ needs.version.outputs.sha }}\n          persist-credentials: false\n\n      # THE GO IS THE ATTEMPT\'S IT WAS GIVEN IN (#969): a re-run of some jobs reuses `plan`\'s answer\n      # and asks nobody. Before any token of the App, and never read from the job `go`.\n      - id: rerun\n        name: this attempt has the run\'s go\n        env:\n          GH_TOKEN: ${{ github.token }}\n          GIVEN: ${{ needs.plan.outputs.attempt }}\n        run: python3 scripts/nightly_release.py rerun --attempt "$GITHUB_RUN_ATTEMPT" --given "$GIVEN" --actor "$GITHUB_TRIGGERING_ACTOR"\n\n'),

    ('a night whose script cannot run is not written down', WORKFLOW,
     '--run-url "$RUN" && exit 0\n',
     '--run-url "$RUN"\n          exit 0\n'),

]
