"""Every release names every pull request merged since the one before, and a night with merges
releases (#909), proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/909_every_release_names_every_merge_since_the_one_before.py

The maintainers follow every day what went into `main`. A night released only with a fragment,
and the notes named only what fragments said. Now a night releases what merged, and the notes end
with "Merged since vX.Y.Z". The claims, each broken:

  the night      only a fragment releases again; the release's own pull requests release; a
                 person's pull request titled like them is left out; the plan command reads none
  the list       from the wrong range or to the wrong commit, newest first, no issues read, a
                 mention read as a closing, a commit with no pull request dropped, not handed to
                 the assembly, an empty `changes/` added
  the notes      the list not written, written with a closing word; a list that cannot be read,
                 or an empty one with no fragment, accepted; a version with no fragment silent
  the docs       RELEASING.md no longer says it
"""

TEST = "tests/test_main_is_released_every_night.py"
NOTES_TEST = "tests/test_a_release_is_noted_by_its_pull_requests.py"
SCRIPT = "scripts/nightly_release.py"
NOTES = "scripts/release_notes.py"
RELEASING = "docs/RELEASING.md"

MUTATIONS = [
    # ── the night ───────────────────────────────────────────────────────────────────────────
    ("THE DEFECT: a night that merged only labelled pull requests releases nothing", SCRIPT,
     "        if not fragments and not merged:\n",
     "        if not fragments:\n"),

    ("the release's own pull requests make a night release", SCRIPT,
     '            if not (author.endswith("[bot]") and _OWN.match(subject))]\n',
     "            if True]\n"),

    ("a person's pull request titled like the release's own is left out", SCRIPT,
     '            if not (author.endswith("[bot]") and _OWN.match(subject))]\n',
     "            if not _OWN.match(subject)]\n"),

    ("the plan command reads nothing merged", SCRIPT,
     '            merged = merges(merged_commits("v{}.{}.{}".format(*last),'
     ' "HEAD")) if last else []\n',
     "            merged = []\n"),

    # ── the list ────────────────────────────────────────────────────────────────────────────
    ("the list is read from every commit, not since the last release", SCRIPT,
     '                   f"{previous}..{ref}"])\n',
     '                   f"{ref}"])\n'),

    ("the list is newest first", SCRIPT,
     '    printed = run(["git", "log", "--first-parent", "--reverse",'
     ' "--format=%H%x09%an%x09%s",\n',
     '    printed = run(["git", "log", "--first-parent", "--format=%H%x09%an%x09%s",\n'),

    # RETIRED 2026-12-14: two rows of #1213 cut `is_pull`, which asked the issues whether a number a
    # subject ends with is a pull request. A commit's pull request is now the one GitHub links it to
    # (`merged_into_main`), and the same two claims, a subject's number is not read as a pull request's
    # and a read that cannot be made is not "no pull request", are held by the rows of
    # `1211_a_release_lists_the_pull_request_github_links_a_commit_to.py`.

    ("the issues a pull request closes are not read", SCRIPT,
     '        issues = closed_by(pull.get("body") or "", repo)\n',
     "        issues = []\n"),

    ("a mention with no closing word is read as one", SCRIPT,
     '_CLOSING_WORD = r"\\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\\b:?\\s+"\n',
     '_CLOSING_WORD = r""\n'),

    ("an issue closed by its URL is not read", SCRIPT,
     '    closing = re.compile(rf"{_CLOSING_WORD}(?:#|{named}#|https://github\\.com/{named}/issues/)"\n',
     '    closing = re.compile(rf"{_CLOSING_WORD}(?:#|{named}#)"\n'),

    ("another repository's issue is read as this one's", SCRIPT,
     '    closing = re.compile(rf"{_CLOSING_WORD}(?:#|{named}#|https://github\\.com/{named}/issues/)"\n',
     '    closing = re.compile(rf"{_CLOSING_WORD}(?:#|[\\w.-]+/[\\w.-]+#|https://github\\.com/[^/]+/[^/]+/issues/)"\n'),

    ("a name in a title notifies its person", NOTES,
     '    return title.replace("@", "@\\u200b")\n',
     "    return title\n",
     NOTES_TEST),

    ("the list's file is left behind when reading what merged stops", SCRIPT,
     "            if listing:\n                os.unlink(listing)\n",
     "            pass\n"),

    ("a commit no pull request merged is dropped", SCRIPT,
     '            pulls.append({"sha": sha[:7], "title": subject})\n            continue\n',
     "            continue\n"),

    ("the list goes up to the checkout, not to main as fetched", SCRIPT,
     '                json.dump(merged_since("v{}.{}.{}".format(*last),'
     ' "origin/main", repo=repo,\n',
     '                json.dump(merged_since("v{}.{}.{}".format(*last), "HEAD", repo=repo,\n'),

    ("the version pull request hands the assembly no list", SCRIPT,
     '            assemble += ["--merged", listing]\n',
     "            pass\n"),

    ("a `changes/` that is not there is added", SCRIPT,
     "        if (root / FRAGMENTS).is_dir():\n            paths.append(str(FRAGMENTS))\n",
     "        paths.append(str(FRAGMENTS))\n"),

    # ── the notes ───────────────────────────────────────────────────────────────────────────
    # Re-pinned 2026-12-03 (#912): the issues' section is written beside it.
    ("the list is not written", NOTES,
     '        notes += "\\n" + render_issues(listed) + "\\n" + render_merged(listed)\n',
     '        notes += "\\n" + render_issues(listed)\n',
     NOTES_TEST),

    ("the list closes the issues it names", NOTES,
     '    tail = f", issue {named}" if len(issues) == 1 else f", issues'
     ' {named}" if issues else ""\n',
     '    tail = f", closes {named}" if issues else ""\n',
     NOTES_TEST),

    ("a list that names no release before is read", NOTES,
     '    if not isinstance(listed, dict) or not _TAG.match(str(listed.get("since", ""))):\n',
     "    if not isinstance(listed, dict):\n",
     NOTES_TEST),

    ("a title of two lines is written", NOTES,
     '                or not pull["title"].strip() or "\\n" in pull["title"]:\n',
     '                or not pull["title"].strip():\n',
     NOTES_TEST),

    ("a version with no fragment and nothing merged is written", NOTES,
     '    if not fragments and not (listed and listed["pulls"]):\n',
     "    if not fragments and not listed:\n",
     NOTES_TEST),

    ("a version with no fragment does not say so", NOTES,
     '    notes = render(fragments, still) if fragments else f"{NO_FRAGMENT}\\n"\n',
     '    notes = render(fragments, still) if fragments else ""\n',
     NOTES_TEST),

    # ── the docs ────────────────────────────────────────────────────────────────────────────
    # RETIRED 2026-12-12: "RELEASING.md no longer says what the notes end with": #1128: no
    # test pins the wording of docs/RELEASING.md any more; the behaviour the sentence
    # describes is asserted on the script.
]
