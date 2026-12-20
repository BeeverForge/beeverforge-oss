"""#92, proven by breaking it — a product turn holds the served checkouts its views stand on.

Run:  .venv/bin/python tools/mutate.py tools/mutations/92_*.py

THE CLAIMS, each held by a row:
  1. **The turn marks its views** after the workspace is composed, new or reused.
  2. **The turn's end takes the marks back**, so the next sync swaps the tree as before.
  3. **A mark already gone is not an error.**
  4. **A mark that cannot be written is said**, and the turn goes on.
"""

TEST = "tests/test_a_product_turn_holds_the_served_checkouts_its_views_stand_on.py"

MODULE = "beeverforge/product/module.py"
MARKS = "beeverforge/adapters/gitworktrees.py"
WORKSPACE = "beeverforge/product/workspace.py"

MUTATIONS = [
    ("M1 THE DEFECT ITSELF: the turn marks no view, and a sync swaps the tree under it", MODULE,
     # RE-PINNED 2026-12-19 (#454): each view is marked as it is placed
     "hold=lambda view: held.extend(hold_views([view], holder=self._hold_token())))",
     "hold=None)"),
    ("M2 the turn's end leaves the marks, so a view on disk holds its source's refresh",
     MODULE,
     '        release_views(self.__dict__.pop("_held_views", ()), holder=self._hold_token())\n',
     '        self.__dict__.pop("_held_views", ())\n'),
    ("M3 a mark already gone is an error", MARKS,
     "    (Path(admin) / _marker_name(holder)).unlink(missing_ok=True)\n",
     "    (Path(admin) / _marker_name(holder)).unlink()\n"),
    ("M4 a mark that cannot be written is not said", WORKSPACE,
     '            log.warning("could not mark %s as a product turn\'s view (%s) — a repository '
     'cache "\n'
     '                        "sync may swap the checkout it stands on while the turn runs", '
     'view, exc)\n',
     "            pass\n"),
    # ── the review of #799 ──
    ("M5 every turn writes the one job marker, so the first turn to end takes the other's hold",
     MARKS,
     "    return TURN_MARKER_PREFIX + holder\n",
     "    return JOB_MARKER\n"),
    ("M6 every module shares one holder name, so one turn's end takes another's hold", MODULE,
     "            token = self.__dict__[\"_hold_name\"] = uuid.uuid4().hex[:16]\n",
     "            token = self.__dict__[\"_hold_name\"] = \"turn\"\n"),
    ("M7 a turn's marker is read with the job's day, so a forgotten turn holds its source a day",
     MARKS,
     "                limit = TURN_MARKER_MAX_AGE\n",
     "                limit = JOB_MARKER_MAX_AGE\n"),
    ("M8 a turn's marker is not read at all, so a turn holds nothing", MARKS,
     "            elif entry.name.startswith(TURN_MARKER_PREFIX):\n",
     "            elif False:\n"),
    ("M9 the youngest marker's limit is not its own: an aged-out turn's marker hides a job's",
     MARKS,
     "    return min(age for age, _ in found), any(live for _, live in found)\n",
     "    return min(found)\n"),
    ("M10 a holder is not checked, so it can name a path outside the admin directory", MARKS,
     "    if not all(c.isalnum() or c in \"-_\" for c in holder):\n",
     "    if False:\n"),
]
