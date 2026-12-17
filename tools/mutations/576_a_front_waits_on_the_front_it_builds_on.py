"""A front is filed after the fronts it builds on (#576), proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/576_a_front_waits_on_the_front_it_builds_on.py

The review refused a breakdown's first front and the second, built on the first's rows, was filed
anyway; the pre-flight parked it a move later. The claims, each a row:

  1. the decomposition is asked what each front builds on, and a position outside its own list is
     read as no dependency;
  2. a front is filed after its base when it was listed first; the results keep the
     decomposition's order; a circle files in its own order;
  3. the reply names every front that was not opened;
  4. a hold is logged as a hold, never as a write that failed (review of #586).

RETIRED BY #487: a front on one not filed is no longer held but filed waiting on it, and the
breakdown is said as one summary — the rows that cut the hold (`elif waits_on is not None:`) and
the "held" sentence (its base, its promise) went with the code they cut. Their claims, reversed,
are carried by `487_a_refused_front_files_its_dependents_as_waiting.py`.
"""

TEST = "tests/test_a_front_waits_on_the_front_it_builds_on.py"
ROLE = "beeverforge/product/role.py"
MODULE = "beeverforge/product/module.py"
VOICE = "beeverforge/product/voice.py"
CONFIRM = "beeverforge/product/confirm.py"

MUTATIONS = [
    # 1. the decomposition says it
    ("the decomposition is never asked what a front builds on", ROLE,
     '             "already_on_board": str|null, "builds_on": [int],\n',
     '             "already_on_board": str|null,\n'),
    ("a position outside the breakdown is kept as a dependency", ROLE,
     # re-pinned 2026-12-13: one rule for the first draft and the second (`positions_of_others`)
     "            kept = positions_of_others(issue.builds_on, position, len(issues))\n",
     "            kept = list(issue.builds_on)\n"),

    # 2. filing
    # RETIRED 2026-12-02 (#487): "a front on a refused one is filed anyway" — it is filed now, on
    # purpose, waiting on it (`487_…`'s rows cut the waiting rule)
    ("the fronts are filed in the order they were listed", MODULE,
     # re-pinned 2026-12-13: a front put off by its second draft takes its place again
     "        left = _filing_order(fronts)\n",
     "        left = list(range(len(fronts)))\n"),
    ("the results come back in the order they were filed", MODULE,
     "        results = [filed[index] if index not in part_of\n"
     "                   else replace(filed[index], part=part_of[index],\n"
     "                                criterion=lacking.quote(whole, filed[index].ref, "
     "part_of[index])\n"
     "                                if filed[index].ok and filed[index].existed else \"\")\n"
     "                   for index in range(len(fronts))]\n",
     "        results = list(filed.values())\n"),
    # RETIRED 2026-12-14: a circle is not filed, on purpose — its claims are in
    # `no_circle_of_waits_is_filed_nor_started.py`
    # ADDED 2026-10-10 (review of #586)
    # re-pinned 2026-12-14: one pick at a time, a circle's own cards first
    ("ordering a circle strips what the fronts said they build on", MODULE,
     '        order.append(pick)\n',
     '        order.append(pick)\n'
     '        fronts[pick].builds_on = []\n'),
    ("a position written as 2.0 is no position", ROLE,
     "            if number.is_integer():\n",
     "            if str(item).strip().lstrip(\"#\").isdigit():\n"),

    # 3. the reply
    # RE-TARGETED (#487): a reply whose results carry their fronts is the summary now; the old
    # rendering is what a row with no front (an older worker's) still reads
    ("the reply names the first front not opened, and no other", CONFIRM,
     "        out += said[\"not_registered_some\"].format(n=len(failed)) + \" \".join(told)\n",
     "        out += said[\"not_registered_some\"].format(n=len(failed)) + told[0]\n",
     TEST + "::test_a_row_with_no_front_names_every_front_not_opened_as_before"),
    ("when nothing was opened, the reply names the first front alone", CONFIRM,
     "        return head + \" \".join(told)\n",
     "        return head + told[0]\n",
     TEST + "::test_a_row_with_no_front_names_every_front_not_opened_as_before"),
    # RETIRED 2026-12-02 (#487): the two rows on the "held" sentence (it names its base; it
    # promises nothing a second ask cannot keep) — the sentence is gone with the hold

    # 4. the log
    ("a hold is logged as a write that failed", MODULE,
     '    log.info("BEEVERFORGE_PRODUCT_WRITE_HELD act=%s — %s", act, why)',
     '    log.warning("BEEVERFORGE_PRODUCT_WRITE_FAILED act=%s ref=- — %s", '
     'act, why)'),
]
