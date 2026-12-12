"""Every release lists the issues it closes, by their own titles, before the pull requests
(#912), proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/912_every_release_lists_the_issues_it_closes.py

The maintainers follow each release by the issues it delivers. The claims, each broken:

  the reading    no issue read; an issue's title not read, or read without a retry; an issue
                 closed twice listed twice; an issue that cannot be read stops the night; a title
                 of two lines handed over as it is
  the notes      the section not written, or after the pull requests; an issue closed twice named
                 once; no sentence when none was closed; a name notifies; a closing word written;
                 an issue entry that cannot be read accepted
  the docs       RELEASING.md no longer says it
"""

TEST = "tests/test_main_is_released_every_night.py"
NOTES_TEST = "tests/test_a_release_is_noted_by_its_pull_requests.py"
SCRIPT = "scripts/nightly_release.py"
NOTES = "scripts/release_notes.py"
RELEASING = "docs/RELEASING.md"

MUTATIONS = [
    # ── the reading ─────────────────────────────────────────────────────────────────────────
    ("THE DEFECT: no issue is handed over", SCRIPT,
     '                        "pulls": by} for issue, by in closed.items()]}\n',
     '                        "pulls": by} for issue, by in closed.items() if False]}\n'),

    ("an issue's title is not read", SCRIPT,
     '            "issues": [{"number": issue, "title": issue_title(issue, repo=repo, run=run),\n',
     '            "issues": [{"number": issue, "title": "",\n'),

    ("an issue closed twice is listed twice", SCRIPT,
     "            closed.setdefault(issue, []).append(number)\n",
     "            closed[issue * 1000 + number] = [number]\n"),

    ("an issue that cannot be read stops the night", SCRIPT,
     "    except (Stop, KeyError, TypeError, ValueError) as exc:\n",
     "    except (KeyError, TypeError, ValueError) as exc:\n"),

    ("a title of two lines is handed over as it is", SCRIPT,
     '        return " ".join(json.loads(run(["gh", "api",'
     ' f"repos/{repo}/issues/{number}"]))["title"]\n'
     "                        .split())\n",
     '        return json.loads(run(["gh", "api", f"repos/{repo}/issues/{number}"]))["title"]\n'),

    # ── the notes ───────────────────────────────────────────────────────────────────────────
    ("the section is not written", NOTES,
     '        notes += "\\n" + render_issues(listed) + "\\n" + render_merged(listed)\n',
     '        notes += "\\n" + render_merged(listed)\n',
     NOTES_TEST),

    ("the section comes after the pull requests", NOTES,
     '        notes += "\\n" + render_issues(listed) + "\\n" + render_merged(listed)\n',
     '        notes += "\\n" + render_merged(listed) + "\\n" + render_issues(listed)\n',
     NOTES_TEST),

    ("an issue closed twice names one pull request", NOTES,
     '    by = ", ".join(f"#{number}" for number in issue["pulls"])\n',
     '    by = f"#{issue[\'pulls\'][0]}"\n',
     NOTES_TEST),

    ("no sentence when no issue was closed", NOTES,
     '        f"No pull request merged since {listed[\'since\']}'
     ' closes an issue of this repository.")\n',
     '        "")\n',
     NOTES_TEST),

    ("a name in an issue's title notifies", NOTES,
     "    title = f\" {_quiet(issue['title'])}\" if issue[\"title\"].strip() else \"\"\n",
     "    title = f\" {issue['title']}\" if issue[\"title\"].strip() else \"\"\n",
     NOTES_TEST),

    ("an issue whose title was not read is written with an empty title", NOTES,
     "    title = f\" {_quiet(issue['title'])}\" if issue[\"title\"].strip() else \"\"\n",
     "    title = f\" {_quiet(issue['title'])}\"\n",
     NOTES_TEST),

    ("a closing word is written before the issue", NOTES,
     '    return f"- #{issue[\'number\']}{title} ({by})"\n',
     '    return f"- closes #{issue[\'number\']}{title} ({by})"\n',
     NOTES_TEST),

    ("a list with no issues is read", NOTES,
     "    if not isinstance(issues, list):\n        return wrong('it needs \"issues\", a list')\n",
     "    if issues is None:\n        issues = []\n",
     NOTES_TEST),

    ("an issue closed by nothing is read", NOTES,
     "                or not isinstance(by, list) or not by"
     " or any(type(n) is not int for n in by):\n",
     "                or not isinstance(by, list) or any(type(n) is not int for n in by):\n",
     NOTES_TEST),

    ("an issue's title of two lines is read", NOTES,
     '                or not isinstance(issue.get("title"), str) or "\\n" in issue["title"] \\\n',
     '                or not isinstance(issue.get("title"), str) \\\n',
     NOTES_TEST),

    # ── the docs ────────────────────────────────────────────────────────────────────────────
    # RETIRED 2026-12-12: "RELEASING.md no longer says the issues come first": #1128: no test
    # pins the wording of docs/RELEASING.md any more; the behaviour the sentence describes is
    # asserted on the script.
]
