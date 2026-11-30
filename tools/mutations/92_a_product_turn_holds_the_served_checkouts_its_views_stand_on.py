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
     "                self._held_views = hold_views(ws.sources.values())\n",
     "                self._held_views = []\n"),
    ("M2 the turn's end leaves the marks, so a view on disk holds its source's refresh",
     MODULE,
     '        release_views(self.__dict__.pop("_held_views", ()))\n',
     '        self.__dict__.pop("_held_views", ())\n'),
    ("M3 a mark already gone is an error", MARKS,
     "    (Path(admin) / JOB_MARKER).unlink(missing_ok=True)\n",
     "    (Path(admin) / JOB_MARKER).unlink()\n"),
    ("M4 a mark that cannot be written is not said", WORKSPACE,
     '            log.warning("could not mark %s as a product turn\'s view (%s) — a repository '
     'cache "\n'
     '                        "sync may swap the checkout it stands on while the turn runs", '
     'view, exc)\n',
     "            pass\n"),
]
