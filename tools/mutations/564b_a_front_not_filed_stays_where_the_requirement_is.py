"""A front a breakdown did not file stays where the requirement is shown, beside the retry (#564),
proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/564b_a_front_not_filed_stays_where_the_requirement_is.py

The claims, each a row:

  1. the fronts a breakdown leaves out are kept, over what the requirement's last breakdown left
     out, for that requirement alone — never a card that landed or the verdict that the
     requirement is already built;
  2. the breakdown on the worker keeps them, and a ledger that cannot take them costs no card;
  3. the requirements read carries how many there are (a count since #488), and a ledger that
     cannot be read costs that column only;
  4. the page shows the count on the row and reloads after a breakdown;
  5. nobody is chased about them.
"""

TEST = "tests/test_a_front_not_filed_stays_where_the_requirement_is.py"
UNFILED = "beeverforge/product/unfiled.py"
FILED = "beeverforge/product/filed.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
CATALOG = "beeverforge/actions/catalog.py"
PAGE = "beeverforge/api/panel.html"

MUTATIONS = [
    # 1. what is kept
    ("the next breakdown leaves the last one's fronts standing", UNFILED,
     '    out = [replace(loop, state=CLOSED, outcome=PARTLY_ANSWERED if left else ANSWERED,\n'
     '                   context={**(loop.context or {}), "outcomes": text})'
     ' for loop in open_now]\n',
     "    out = []\n"),
    ("one requirement's breakdown clears every requirement's fronts", UNFILED,
     '                if loop.subject == subject and not loop.about]\n',
     '                if not loop.about]\n'),
    ("a card that landed is kept as a front left out", UNFILED,
     '            if not getattr(r, "ok", False) and not getattr(r, "nothing_to_build", False)',
     '            if not getattr(r, "nothing_to_build", False)'),
    ("the verdict that the requirement is already built is kept as a front left out", UNFILED,
     '            if not getattr(r, "ok", False) and not getattr(r, "nothing_to_build", False)',
     '            if not getattr(r, "ok", False)'),

    # 2. kept by the breakdown
    ("TODAY'S RUN: the breakdown keeps nothing of what it left out", ACTIVITIES,
     "    await _keep_what_was_not_filed(project, inp, results)\n", ""),
    ("a ledger that cannot take it costs the cards", ACTIVITIES,
     "    except Exception:  # noqa: BLE001 — the cards stand; only the record of what is missing "
     "failed",
     "    except ArithmeticError:  # noqa: BLE001"),

    # 3. carried by the read
    # RE-PINNED 2026-12-02 (#488): the read hands the grouping each front left out
    # (`unfiled.left_out`), and the count is their number
    # RE-PINNED (#1180): the filed read moved from the action layer into product/filed.py
    ("the requirements read drops what was left out", FILED,
     "    return (filed_for(tickets, stages, left_out, outcomes),",
     "    return (filed_for(tickets, stages, {}, outcomes),"),
    ("a ledger that cannot be read costs the whole list", FILED,
     "    except Exception:  # noqa: BLE001 — the list stands without the not-filed counts, said",
     "    except ArithmeticError:  # noqa: BLE001 — the list stands without the not-filed counts, said"),

    # 4. shown on the row
    ("the row shows nothing left out", PAGE,
     "  const left=Number(f.not_filed)||0;", "  const left=0;"),
    ("the page keeps the rows it had before the breakdown", PAGE,
     "  loadRequirements();   // what it left out is shown on the row", "  // what it left out"),

    # 5. nobody is chased
    ("the product role's readers see the fronts left out", UNFILED,
     'OWNER = "breakdown"', 'OWNER = "product"'),
    # review of #621: nobody but the row sees them
    ("the facts the role reads tell a front left out as waiting", "beeverforge/product/model.py",
     "                                   else loop_store.read(member.name)) if x.kind != UNFILED]",
     "                                   else loop_store.read(member.name))]"),
    ("the operator's list of what is waiting carries a front left out", "beeverforge/api/app.py",
     "             if x.kind != UNFILED]\n    return {", "             ]\n    return {",
     "tests/test_events_and_the_agenda.py"),
]
