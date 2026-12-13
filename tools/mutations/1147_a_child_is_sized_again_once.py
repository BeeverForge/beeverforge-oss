"""#1147 — a child of an auto-split is sized again against the project's rule, once, and its
parent waits for the grandchildren. Proven by breaking each guard."""

TEST = "tests/test_local_flow.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
TRIAGE = "beeverforge/product/triage.py"
DELIVERY = "tests/test_a_card_that_was_split_is_not_delivered_until_its_children_are.py"

MUTATIONS = [
    ("a grandchild is sized again: the guard reads generation >= 1, so the cascade runs on",
     ACTIVITIES,
     "resize = generation == 1 and bool(",
     "resize = generation >= 1 and bool("),

    ("a re-size with no verdict stops the child instead of sending it to code",
     ACTIVITIES,
     '        if verdict.verdict == "unclear":\n            # a child is already scoped',
     '        if False:\n            # a child is already scoped'),

    ("the note on a re-size with no verdict is not written",
     ACTIVITIES,
     "                _queued(project, tracker).comment(ticket.id, note)\n"
     "            except Exception as exc:\n                # the note",
     "                pass\n            except Exception as exc:\n                # the note"),

    ("a re-size that proposes too many children is let through",
     ACTIVITIES,
     "1 <= len(verdict.children) <= _MAX_RESIZE_CHILDREN):",
     "1 <= len(verdict.children)):"),

    ("a parent counts as delivered though a grandchild is open (the child's word is read alone)",
     TRIAGE,
     "        ok = all(done(p, walking | {card.number}) for p in parts)",
     "        ok = all(p.delivered or p.number in split for p in parts)",
     DELIVERY),
]
