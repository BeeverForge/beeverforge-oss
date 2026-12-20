"""#901, proven by breaking it — the pull request a job opens on GitHub carries the milestone of its
card's issue, never over a person's choice, and never at the price of the pull request."""

TEST = "tests/test_a_pull_request_carries_its_cards_milestone.py"

GITHUB = "beeverforge/adapters/forge/github.py"

MUTATIONS = [
    ("THE DEFECT ITSELF: the card is not handed to GitHub", GITHUB,
     "    links_work_items = True\n", "    links_work_items = False\n"),
    ("the milestone is never carried", GITHUB,
     "            self._carry_the_milestone(pr, item, repo=self._repo_or_self(repo))\n",
     "            pass\n"),
    ("a person's milestone is replaced", GITHUB,
     "            if not wanted or ask(f\"repos/{repo}/issues/{number}\"):\n",
     "            if not wanted:\n"),
    ("a card with none writes one", GITHUB,
     "            if not wanted or ask(f\"repos/{repo}/issues/{number}\"):\n",
     "            if ask(f\"repos/{repo}/issues/{number}\"):\n"),
    ("a milestone GitHub left out is taken as set", GITHUB,
     "            if got != wanted:\n", "            if False:\n"),
    ("a refusal loses the pull request", GITHUB,
     "        except (RuntimeError, subprocess.SubprocessError, OSError) as exc:\n"
     "            log.warning(\"BEEVERFORGE_PR_MILESTONE_NOT_SET",
     "        except (subprocess.SubprocessError, OSError) as exc:\n"
     "            log.warning(\"BEEVERFORGE_PR_MILESTONE_NOT_SET"),
    # a place in the tree, not this adapter: the guard reads every subclass and wrapper
    ("a GitHubForge subclass defines open_pr without work_items",
     "tests/a_forge_with_threads.py",
     "class GitHubThreads(GitHubForge):\n"
     "    \"\"\"The real adapter over a `gh` that answers from `threads`.\"\"\"\n\n"
     "    def __init__(self, *threads: Thread) -> None:\n",
     "class GitHubThreads(GitHubForge):\n"
     "    \"\"\"The real adapter over a `gh` that answers from `threads`.\"\"\"\n\n"
     "    def open_pr(self, *, head, base, title, body, repo=\"\"):\n"
     "        raise NotImplementedError\n\n"
     "    def __init__(self, *threads: Thread) -> None:\n"),
]
