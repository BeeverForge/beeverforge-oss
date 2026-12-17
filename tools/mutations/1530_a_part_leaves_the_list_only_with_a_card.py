"""A part recorded as missing leaves the list only with a card, proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/1530_a_part_leaves_the_list_only_with_a_card.py

The claims, each a row:

  1. a part the breakdown did not answer for stays listed, saying so — never silently gone;
  2. a part leaves the list with `filed` or `covered`, and they are not the same word: a card
     that was there already is `covered`, with the criterion of it quoted;
  3. a part the breakdown could not file stays with its reason;
  4. the whole breakdown says which recorded part each front is, and a part a card carries by its
     title is answered for with that card;
  5. the outcomes are carried by the requirements read, the product role's facts, and the act's
     message.
"""

TEST = "tests/test_a_part_leaves_the_list_only_with_a_card.py"
UNFILED = "beeverforge/product/unfiled.py"
MODULE = "beeverforge/product/module.py"
FILED = "beeverforge/product/filed.py"
ROLE = "beeverforge/product/role.py"
CATALOG = "beeverforge/actions/catalog.py"

MUTATIONS = [
    # 1. and 2. what becomes of a part
    ("a part the breakdown did not answer for leaves the list", UNFILED,
     '    stays += [(said, _entry({**entry, "why": why_not}))\n'
     '              for key, (said, entry) in unanswered.items() if key not in present]\n',
     "    stays += []\n"),
    ("a part the breakdown did not answer for is not said to be", UNFILED,
     '            outcomes.append({**one, "outcome": NOT_ANSWERED, "why": why_not})\n',
     '            outcomes.append({**one, "outcome": NOT_FILED, "why": why_not})\n'),
    ("a part covered by an existing card is said to be filed", UNFILED,
     '                if getattr(hit, "existed", False) else {"outcome": FILED})})\n',
     '                if False else {"outcome": FILED})})\n'),
    ("a part covered keeps no criterion", UNFILED,
     '{"outcome": COVERED, "criterion": _cut(getattr(hit, "criterion", ""))}',
     '{"outcome": COVERED, "criterion": ""}'),
    ("the loop closes whatever the breakdown filed", UNFILED,
     "    if left:\n        out.append(_loop_of(subject, left, ts=ts, outcomes=text))\n",
     "    if False:\n        out.append(_loop_of(subject, left, ts=ts, outcomes=text))\n"),
    ("what became of the parts of earlier breakdowns is lost", UNFILED,
     "    kept = [*(o for o in _latest_outcomes(rows, subject) "
     "if o[\"outcome\"] in (FILED, COVERED)",
     "    kept = [*(o for o in [] if o[\"outcome\"] in (FILED, COVERED)"),

    # 3. a part that could not be filed
    ("a part that could not be filed is not said to be", UNFILED,
     "        elif key in said_again:\n",
     "        elif False:\n"),

    # 4. which front is which part
    ("the whole breakdown does not say which part a front is", MODULE,
     "        part_of = chosen.part if named is not None else lacking.answers(\n"
     "            fronts, [p[0] for p in missing])\n",
     "        part_of = chosen.part\n"),
    ("a card that was there already carries no criterion", MODULE,
     '                                if filed[index].ok and filed[index].existed else "")\n',
     '                                if False else "")\n'),
    ("a part a card carries by its title is not answered for", MODULE,
     "        carded = (lacking.carded_by_title(self, requirement, whole) "
     "if named is None else [])\n",
     "        carded = []\n"),

    # 5. carried to whoever reads
    ("the requirements read drops the outcomes", FILED,
     '        entry["outcomes"] = [dict(o) for o in found]\n',
     '        entry["outcomes"] = []\n'),
    ("the requirements read is not given the outcomes", CATALOG,
     "    return (filed_for(tickets, stages, left_out, outcomes),",
     "    return (filed_for(tickets, stages, left_out, {}),"),
    ("the role is not told what became of the parts", ROLE,
     "            said += _outcomes_said(self.breakdowns.outcomes.get(r.number, ()))\n",
     ""),
    ("the role's facts are not given the outcomes", MODULE,
     "                          missing=missing, outcomes=outcomes)",
     "                          missing=missing)"),
    ("the act's message says nothing of the parts", CATALOG,
     '    carried += (" " + parts) if parts else ""\n',
     ""),
]
