"""What each priority label means is written down, and a reader is sent to it (#914), proven by
breaking it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/914_what_each_priority_means_is_written_down.py

The repository has no milestones: every open issue carries one priority label, and the order of
work is read from it. `docs/PRIORITIES.md` says what each label means. The claims, each broken:

  the page       a priority loses its row; a question loses its place; `p0` is no longer what
                 blocks the BEP; anyone may set it; a closed issue there still blocks; a priority
                 follows an issue's size; milestones come back; a factory is told half the order,
                 or is said to take the older issue; a search is gone; a mention is a dependency;
                 the label stays when the reason goes; a plan's labels or a hotfix set a priority
  the way in     CONTRIBUTING.md and the documentation's index no longer link the page, and
                 CONTRIBUTING no longer says the rule
  the release    RELEASING.md speaks of a milestone again
  the intake     (#1338) a small finding is filed as an issue again; a split issue stays open
                 after its last part; the six questions still open a `p4`; the parked issues
                 cannot be found; the list of small findings is counted as work; CONTRIBUTING.md
                 and the review rule no longer say where a small finding goes
"""

TEST = "tests/test_what_each_priority_means_is_written_down.py"
PAGE = "docs/PRIORITIES.md"
CONTRIBUTING = "CONTRIBUTING.md"
INDEX = "docs/README.md"
RELEASING = "docs/RELEASING.md"
REVIEW = ".beeverforge/guidelines/review.md"

MUTATIONS = [
    # ── the page ────────────────────────────────────────────────────────────────────────────
    ("THE DEFECT: a priority has no row, so its label means what each reader guesses", PAGE,
     "| `p5` | someday | it is an idea, a long-term plan, a nit, or a question nobody waits on |\n",
     ""),

    ("a question loses its place in the order", PAGE,
     "4. **Is it a real improvement, or a defect few deployments meet?** → `p3`\n",
     "- **Is it a real improvement, or a defect few deployments meet?** `p3`\n"),

    ("p0 is no longer every issue that blocks the BEP", PAGE,
     "**`p0` is every issue that blocks the BEP, and it is always first.**",
     "**`p0` is the most urgent work.**"),

    ("the row of p0 names something else", PAGE,
     "| `p0` | blocks the BEP |",
     "| `p0` | urgent |"),

    ("anyone may set p0, with or without reading the BEP's repository", PAGE,
     "**Who cannot read that repository never adds or removes `p0`.**",
     "**Anyone may add `p0`.**"),

    ("an issue closed in the BEP's repository still blocks", PAGE,
     "An issue there that is closed blocks\nnothing.",
     "Open or closed, it counts."),

    ("a priority follows an issue's size", PAGE,
     "- **Its size.** A priority is about what the issue costs while it stays open",
     "- **Its effort.** A priority is about what the issue costs while it stays open"),

    ("milestones come back", PAGE,
     "**There are no milestones.**",
     "**Milestones are optional.**"),

    ("a factory is told only the first label", PAGE,
     "beeverforge project pickup-priority <project> p0 p1 p2 p3 p4 p5",
     "beeverforge project pickup-priority <project> p0"),

    ("inside one priority a factory is said to take the older issue (review of #915)", PAGE,
     "- A factory takes the cards of one priority as the board ranks them: board order breaks"
     " every tie.\n",
     "- A factory takes its cards in the same order.\n"),

    ("one of the two searches is gone", PAGE,
     '  --match body,comments "CORE#<n>"\n',
     '  --match body,comments "<n>"\n'),

    ("a mention is read as a dependency", PAGE,
     "Read what each result says: a mention is not a dependency.",
     "Every result is a dependency."),

    ("the label stays when the reason goes", PAGE,
     "**The label goes when the reason goes.**",
     "**The label stays.**"),

    ("the labels of a plan set a priority", PAGE,
     "**The labels `critical-path` and `epic`.** They record a plan.",
     "**The labels `critical-path` and `epic`.** They raise a priority."),

    ("a hotfix is a priority of its own", PAGE,
     "**The label `hotfix`.** It says how a fix ships",
     "**The label `hotfix`.** It comes before `p0`"),

    # ── the way in ──────────────────────────────────────────────────────────────────────────
    ("CONTRIBUTING.md no longer links the page", CONTRIBUTING,
     "[docs/PRIORITIES.md](docs/PRIORITIES.md) says what each label means",
     "`docs/PRIORITIES.md` says what each label means"),

    ("CONTRIBUTING.md no longer says the rule of p0", CONTRIBUTING,
     "`p0` is every issue that blocks the BEP, the BeeverForge Enterprise Platform",
     "`p0` is the most urgent"),

    ("the documentation's index no longer links the page", INDEX,
     "| [PRIORITIES.md](PRIORITIES.md) |",
     "| PRIORITIES.md |"),

    # ── the release ─────────────────────────────────────────────────────────────────────────
    ("RELEASING.md speaks of a milestone again", RELEASING,
     "The repository uses no milestones: the order of work is each\n"
     "   issue's priority label ([PRIORITIES.md](PRIORITIES.md)).",
     "A milestone, where one is used, only groups work."),

    # ── the intake: what is worth an issue, and when one closes (#1338) ─────────────────────
    ("THE DEFECT: a small finding is filed as an issue again", PAGE,
     "**A finding that would be `p4` or `p5` is a comment on #1336, not an issue.**",
     "**A finding that would be `p4` or `p5` is filed with that label.**"),

    ("an issue split into parts stays open after its last part", PAGE,
     "**An issue split into parts closes with its last part.**",
     "**An issue split into parts stays open until somebody reads it again.**"),

    ("the six questions still open a p4 or a p5", PAGE,
     "**When the answer is `p4` or `p5`, do not open the issue**",
     "**When the answer is `p4` or `p5`, open it with that label**"),

    ("the issues closed in the cut cannot be found", PAGE,
     "gh issue list --state closed --label parked --limit 200",
     "gh issue list --state closed --limit 200"),

    ("the list of small findings is counted as work with no priority", PAGE,
     "Today that is two: #881, the standing scope of the\n"
     "  release's own pull requests, and #1336, the list of small findings.",
     "Today that is one: #881, the standing scope of the\n"
     "  release's own pull requests."),

    ("CONTRIBUTING.md no longer says where a small finding goes", CONTRIBUTING,
     "is a comment on #1336, not an issue",
     "is an issue like any other"),

    ("CONTRIBUTING.md no longer says when a split issue closes", CONTRIBUTING,
     "is closed when its last part merges",
     "stays open"),

    ("the review rule no longer says where a small finding goes", REVIEW,
     "is a comment on #1336",
     "is an issue"),
]
