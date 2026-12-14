"""A release lists the pull request GitHub links a commit to, not the number its subject ends with
(#1211), proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/1211_a_release_lists_the_pull_request_github_links_a_commit_to.py

The night of 2026-12-14 stopped on `gh api repos/…/pulls/1143 failed in 4 tries: Not Found`: #1154
was merged by a rebase, which leaves each of its commits on `main` under its own subject, and two
of them ended with `(#1143)`, an issue's number. The claims, each broken:

  the defect   a commit's pull request is read from its subject's number, `pulls/<n>`
  the listing  a pull request that put several commits on `main` is listed once; one not merged,
               or merged into another branch, is not what put a commit on `main`; a commit no pull
               request merged is listed by its title
  the reading  a commit's pull request that cannot be read stops the night by name, and is not
               "no pull request"
"""

TEST = "tests/test_main_is_released_every_night.py"
SCRIPT = "scripts/nightly_release.py"

MUTATIONS = [
    # ── the defect ──────────────────────────────────────────────────────────────────────────
    ("THE DEFECT: the pull request is the number the subject ends with, and `pulls/<n>` is read",
     SCRIPT,
     "        made = merged_into_main(sha, repo=repo, run=run)\n",
     '        found = re.search(r"\\(#(\\d+)\\)$", subject)\n'
     '        made = [{"number": int(found.group(1)), **json.loads(\n'
     '            run(["gh", "api", f"repos/{repo}/pulls/{found.group(1)}"]))}] if found else []\n'),

    # ── the listing ─────────────────────────────────────────────────────────────────────────
    ("a pull request that put four commits on `main` is listed four times", SCRIPT,
     "            if number in listed:\n                continue\n",
     "            if False:\n                continue\n"),

    ("a pull request that is not merged is what put a commit on `main`", SCRIPT,
     '                if one.get("merged_at") and (one.get("base") or {}).get("ref") == MAIN]\n',
     '                if (one.get("base") or {}).get("ref") == MAIN]\n'),

    ("a pull request merged into another branch is what put a commit on `main`", SCRIPT,
     '                if one.get("merged_at") and (one.get("base") or {}).get("ref") == MAIN]\n',
     '                if one.get("merged_at")]\n'),

    ("a commit no pull request merged is dropped from the list", SCRIPT,
     '            pulls.append({"sha": sha[:7], "title": subject})\n            continue\n',
     "            continue\n"),

    # ── the reading ─────────────────────────────────────────────────────────────────────────
    ("a read of a commit's pull request that failed is no pull request", SCRIPT,
     "    except (Stop, ValueError, TypeError, AttributeError, KeyError) as error:\n"
     "        raise Stop(f\"the pull request that merged commit",
     "    except (Stop, ValueError, TypeError, AttributeError, KeyError) as error:\n"
     "        return []\n        raise Stop(f\"the pull request that merged commit"),

    ("a pull request with no number or no title is read half and raises a KeyError", SCRIPT,
     "    except (Stop, ValueError, TypeError, AttributeError, KeyError) as error:\n"
     "        raise Stop(f\"the pull request that merged commit",
     "    except (Stop, ValueError, TypeError, AttributeError) as error:\n"
     "        raise Stop(f\"the pull request that merged commit"),

    ("the read asks about the commit, not the pull requests GitHub links it to", SCRIPT,
     '/pulls?per_page=100"]))\n        made = [one for one in listed\n',
     '"]))\n        made = [one for one in listed\n'),
]
