"""A trigger outside GitHub starts the night, and the schedule stays as its fallback (#1136),
proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/1136_a_trigger_outside_github_starts_the_night.py

GitHub's scheduler created one run a day, 7 to 14 hours late, and some nights none. A function
outside GitHub dispatches `nightly-release.yml` at 02:05 in Lisbon as a GitHub App of its own
(#1155), and the repository variable `NIGHTLY_TRIGGER` names the App's bot. The claims, each broken:

  the trigger   the first attempt of a dispatch by that login, in any letter case, is the night's
                run, an App's `[bot]` login included; empty names nobody, a later attempt, another
                account or another event is not; a variable naming the workflow's own token stops
                the run
  the kind      the trigger's run is `nightly` whatever its inputs say; any other run is what they
                say, and a kind that is not one stops
  the go        the trigger's run goes to `release` and asks nobody
  the night     `due` holds the trigger's run to its night, with no cron line; its run takes the
                night once it planned; any other dispatch still needs its tag
  the workflow  the plan job reads the variable and gives it to `kind`, `due` and `go`; every
                later step and job reads the kind and the merge from `kind`, never the inputs
  the docs      RELEASING.md says to set the variable before the schedule is turned on

`879_main_is_released_every_night.py` re-pins four rows this change moved: the kind is the
script's `kind_of` now, and the go's flags carry the trigger.
"""

TEST = "tests/test_main_is_released_every_night.py"
SCRIPT = "scripts/nightly_release.py"
WORKFLOW = ".github/workflows/nightly-release.yml"
RELEASING = "docs/RELEASING.md"

MUTATIONS = [
    # ── the trigger ─────────────────────────────────────────────────────────────────────────
    ("THE DEFECT: the trigger's dispatch is a start by hand, and waits for a release manager", SCRIPT,
     '    return (bool(login) and event == "workflow_dispatch" and attempt == 1\n',
     '    return (False and event == "workflow_dispatch" and attempt == 1\n'),

    ("an empty variable names a run whose actor GitHub did not say", SCRIPT,
     '    return (bool(login) and event == "workflow_dispatch" and attempt == 1\n',
     '    return (event == "workflow_dispatch" and attempt == 1\n'),

    ("a run the trigger's account starts again is the night's too", SCRIPT,
     '    return (bool(login) and event == "workflow_dispatch" and attempt == 1\n',
     '    return (bool(login) and event == "workflow_dispatch"\n'),

    ("any event the trigger's account made is the night's", SCRIPT,
     '    return (bool(login) and event == "workflow_dispatch" and attempt == 1\n',
     '    return (bool(login) and attempt == 1\n'),

    ("logins are compared with their case", SCRIPT,
     "    login = named.strip().casefold()\n",
     "    login = named.strip()\n"),

    ("THE DEFECT, MISCONFIGURED: the workflow's own token is the trigger, and every merge the night",
     SCRIPT,
     "    if login == OWN_TOKEN:\n",
     "    if False:\n"),

    # Added (#1155): the night's trigger is a GitHub App's bot, so refusing every bot refuses it.
    ("every `[bot]` login is refused, the night's App's included", SCRIPT,
     "    if login == OWN_TOKEN:\n",
     '    if login.endswith("[bot]"):\n'),

    # ── the kind ────────────────────────────────────────────────────────────────────────────
    ("THE DEFECT: the trigger's run is a hotfix, or a merge's run, when its inputs say so", SCRIPT,
     '    if triggered(event, attempt, actor, trigger):\n        return "nightly", None\n',
     '    if False:\n        return "nightly", None\n'),

    ("a kind that is not one is taken as one", SCRIPT,
     "    if kind and kind not in KINDS:\n",
     "    if False:\n"),

    # ── the go ──────────────────────────────────────────────────────────────────────────────
    ("THE DEFECT: the trigger's run waits for a release manager's go", SCRIPT,
     "    if triggered(event, attempt, actor, trigger):\n        return ENVIRONMENT, (",
     "    if False:\n        return ENVIRONMENT, ("),

    ("the go command is not told the trigger", SCRIPT,
     '                                      merge=_number(args.merge, "merge"), trigger=args.trigger)\n',
     '                                      merge=_number(args.merge, "merge"))\n'),

    # ── the night ───────────────────────────────────────────────────────────────────────────
    ("THE DEFECT: the trigger's run is always due, and releases a night already released", SCRIPT,
     '    return triggered(event, attempt, actor, trigger) or event == "schedule"\n',
     '    return event == "schedule"\n'),

    ("the trigger's run is asked for a cron line it does not have", SCRIPT,
     '            schedule = args.schedule if args.event == "schedule" else None\n',
     "            schedule = args.schedule\n"),

    ("the trigger's run that planned does not take its night", SCRIPT,
     '    if event == "workflow_dispatch" and not (trigger and actor.casefold() == trigger):\n',
     '    if event == "workflow_dispatch":\n'),

    ("with nobody named, a dispatch the listing names nobody for takes the night untagged", SCRIPT,
     '    if event == "workflow_dispatch" and not (trigger and actor.casefold() == trigger):\n',
     '    if event == "workflow_dispatch" and not (actor.casefold() == trigger):\n'),

    ("the listing's actor is not read", SCRIPT,
     '                               (other.get("actor") or {}).get("login") or "", login):\n',
     '                               "", login):\n'),

    ("`due` does not tell `went_past` the trigger", SCRIPT,
     "                          went_past(since, args.run, repo=repo, trigger=args.trigger)), end=\"\")\n",
     "                          went_past(since, args.run, repo=repo)), end=\"\")\n"),

    # ── the workflow ────────────────────────────────────────────────────────────────────────
    ("THE DEFECT: the plan job never reads the variable", WORKFLOW,
     "      NIGHTLY_TRIGGER: ${{ vars.NIGHTLY_TRIGGER }}\n",
     "      NIGHTLY_TRIGGER: ${{ vars.HOTFIX_LABEL }}\n"),

    ("the step `kind` is not given the trigger", WORKFLOW,
     '--trigger "$NIGHTLY_TRIGGER" --kind "$INPUT_KIND"',
     '--kind "$INPUT_KIND"'),

    ("the step `due` is not given the trigger", WORKFLOW,
     '--trigger "$NIGHTLY_TRIGGER" --schedule "$SCHEDULE"',
     '--schedule "$SCHEDULE"'),

    ("the step `go` is not given the trigger", WORKFLOW,
     '--merge "$MERGE" --trigger "$NIGHTLY_TRIGGER" | tee',
     '--merge "$MERGE" | tee'),

    ("the plan reads the input `kind`, not the script's", WORKFLOW,
     "          KIND: ${{ steps.kind.outputs.kind }}\n          MERGE: ${{ steps.kind.outputs.merge }}\n",
     "          KIND: ${{ inputs.kind }}\n          MERGE: ${{ steps.kind.outputs.merge }}\n"),

    ("the go reads the input `merge`, and the trigger's run waits as a merge's", WORKFLOW,
     "          MERGE: ${{ steps.kind.outputs.merge }}\n        run: |\n"
     "          python3 scripts/nightly_release.py go",
     "          MERGE: ${{ inputs.merge }}\n        run: |\n"
     "          python3 scripts/nightly_release.py go"),

    ("the version job plans the input `kind` at its go", WORKFLOW,
     "      KIND: ${{ needs.plan.outputs.kind }}\n      VERSION:",
     "      KIND: ${{ inputs.kind }}\n      VERSION:"),

    ("the trigger's run asks `labelled` about its input `merge`", WORKFLOW,
     "        if: steps.due.outputs.due == 'true' && steps.kind.outputs.merge != ''\n",
     "        if: steps.due.outputs.due == 'true' && inputs.merge != ''\n"),

    ("a run stopped at `due` writes nothing in the issue of nights that did not start", WORKFLOW,
     "steps.kind.outputs.stopped || steps.due.outputs.stopped || ",
     "steps.kind.outputs.stopped || "),

    # ── the docs ────────────────────────────────────────────────────────────────────────────
    # Re-pinned (#1155): the switch outside GitHub is a schedule now, not a rule.
    ("RELEASING.md no longer says to set the variable before the schedule is turned on", RELEASING,
     "  **Set the variable before the schedule is turned on.**",
     "  **Set the variable when convenient.**"),

    # Added (#1155): the one-time setup is in order, and the schedule is turned on last.
    ("RELEASING.md turns the schedule on before the App is made", RELEASING,
     "  1. **A GitHub App of its own**",
     "  5. **The schedule turned on**, in `beeverforge-infra`.\n  1. **A GitHub App of its own**"),
]
