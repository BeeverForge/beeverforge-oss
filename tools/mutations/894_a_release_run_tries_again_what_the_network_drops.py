"""A release run tries again what the network drops, and stops only on what it checks (#894),
proven by breaking it.

Run:  .venv/bin/python tools/mutate.py tools/mutations/894_a_release_run_tries_again_what_the_network_drops.py

The release of 0.3.0 stopped twice on 2026-12-02 on a dropped connection: ghcr.io answered `EOF`
half way through the previous CLI, and GitHub refused a push with `fatal error in
commit_refs_rules`. Each time a person started the run again. The claims, each put back the way
it could break:

  the script     a command that only reads, or puts back what is there, runs up to four times,
                 15, 30 and 60 seconds apart, says each failed try, and says how often it tried;
                 a command that writes runs once
  the tag        is pushed through the script
  the rehearsal  each download runs up to four times, 15, 30 and 60 seconds apart; a check runs
                 once
"""

TEST = "tests/test_main_is_released_every_night.py"
SCRIPT = "scripts/nightly_release.py"
REHEARSAL = "scripts/rehearse-upgrade.sh"
WORKFLOW = ".github/workflows/nightly-release.yml"
RELEASING = "docs/RELEASING.md"

MUTATIONS = [
    # ── the script ──────────────────────────────────────────────────────────────────────────
    ("THE DEFECT of #894: a command the network drops is not tried again", SCRIPT,
     "    tries = len(WAITS) + 1 if _again(command) else 1\n",
     "    tries = 1\n"),
    ("every command is tried again, the ones that write included", SCRIPT,
     "    tries = len(WAITS) + 1 if _again(command) else 1\n",
     "    tries = len(WAITS) + 1\n"),
    ("a push is not tried again", SCRIPT,
     '    if command[:2] in (["git", "fetch"], ["git", "push"]):\n',
     '    if command[:2] in (["git", "fetch"],):\n'),
    ("a fetch is not tried again", SCRIPT,
     '    if command[:2] in (["git", "fetch"], ["git", "push"]):\n',
     '    if command[:2] in (["git", "push"],):\n'),
    ("the runs a check waits on are not read again", SCRIPT,
     '    if command[:3] in (["gh", "run", "list"], ["gh", "run", "view"]):\n',
     '    if False:\n'),
    ("a read of GitHub's API is not tried again", SCRIPT,
     '    return command[:2] == ["gh", "api"] and not any(word in _WRITES for word in command[2:])\n',
     '    return False\n'),
    ("a call that writes with a method is tried again", SCRIPT,
     '_WRITES = ("-X", "--method", "-f", "--raw-field", "-F", "--field", "--input")\n',
     '_WRITES = ("-f", "--raw-field", "-F", "--field", "--input")\n'),
    ("a call that writes with a field is tried again", SCRIPT,
     '_WRITES = ("-X", "--method", "-f", "--raw-field", "-F", "--field", "--input")\n',
     '_WRITES = ("-X", "--method", "--input")\n'),
    ("a call that writes a file it is given is tried again", SCRIPT,
     '_WRITES = ("-X", "--method", "-f", "--raw-field", "-F", "--field", "--input")\n',
     '_WRITES = ("-X", "--method", "-f", "--raw-field", "-F", "--field")\n'),
    ("the tries come at once, with no wait", SCRIPT,
     "            _pause(wait)\n", "            pass\n"),
    ("the waits do not grow", SCRIPT,
     "WAITS = (15, 30, 60)\n", "WAITS = (15, 15, 15)\n"),
    ("a failed try is not said", SCRIPT,
     '            print(f"`{\' \'.join(command[:4])}` failed (try {tried} of {tries}), trying again in "\n'
     '                  f"{wait}s: {said[-300:]}", file=sys.stderr)\n',
     ""),
    ("a stop does not say how often it tried", SCRIPT,
     '        raise Stop(f"`{\' \'.join(command[:4])}` failed in {tries} tries: {said}")\n',
     '        raise Stop(f"`{\' \'.join(command[:4])}` failed: {said}")\n'),

    # ── the tag ─────────────────────────────────────────────────────────────────────────────
    ("the tag is pushed once, by git", WORKFLOW,
     '          python3 scripts/nightly_release.py push "$TAG"\n',
     '          git push origin "$TAG"\n'),
    ("the push command pushes nothing", SCRIPT,
     '            _command(["git", "push", "origin", args.ref])\n',
     "            pass\n"),

    # ── the rehearsal ───────────────────────────────────────────────────────────────────────
    ("THE DEFECT of #894 in the rehearsal: the previous CLI is pulled once", REHEARSAL,
     'rehearsal_again docker pull --quiet "${rehearsal_registry}/beeverforge-cli:${rehearsal_from}"',
     'docker pull --quiet "${rehearsal_registry}/beeverforge-cli:${rehearsal_from}"'),
    ("the previous release's assets are downloaded once", REHEARSAL,
     '    rehearsal_again curl -fsSL -o', '    curl -fsSL -o'),
    ("the new CLI is built once", REHEARSAL,
     "    rehearsal_again docker build --quiet", "    docker build --quiet"),
    ("a CLI that is given is pulled once", REHEARSAL,
     '        || rehearsal_again docker pull --quiet "$rehearsal_cli" >/dev/null \\\n',
     '        || docker pull --quiet "$rehearsal_cli" >/dev/null \\\n'),
    ("the rehearsal tries once more than it says", REHEARSAL,
     "rehearsal_tries=4\n", "rehearsal_tries=5\n"),
    ("the rehearsal's waits do not grow", REHEARSAL,
     "        rehearsal_wait=$((rehearsal_wait * 2))\n", ""),
    ("the rehearsal tries again with no wait", REHEARSAL,
     '        sleep "$rehearsal_wait"\n', ""),
    ("the rehearsal does not say a failed try", REHEARSAL,
     '        say "\\`$1 $2\\` failed (try $rehearsal_tried of $rehearsal_tries), trying again in ${rehearsal_wait}s" >&2\n',
     ""),
    ("the rehearsal's stop does not say how often it tried", REHEARSAL,
     '    || stop "could not pull the CLI of $rehearsal_from in $rehearsal_tries tries"',
     '    || stop "could not pull the CLI of $rehearsal_from"'),
    ("a sum that does not match is tried again", REHEARSAL,
     "( cd \"$rehearsal_scratch/previous\" && sha256sum -c SHA256SUMS --ignore-missing >/dev/null 2>&1 ) \\\n",
     "rehearsal_again sh -c 'cd \"$0\" && sha256sum -c SHA256SUMS --ignore-missing >/dev/null 2>&1' \"$rehearsal_scratch/previous\" \\\n"),

    # ── the page ────────────────────────────────────────────────────────────────────────────
    # RETIRED 2026-12-12: "the page does not say what a run tries again": #1128: no test pins
    # the wording of docs/RELEASING.md any more; the behaviour the sentence describes is
    # asserted on the script.
]
