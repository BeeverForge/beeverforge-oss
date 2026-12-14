"""#1147 — a child of an auto-split is sized again against the project's rule, once, and its
parent waits for the grandchildren — and so does every card that waits on it. Proven by breaking
each guard."""

TEST = "tests/test_local_flow.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
TRIAGE = "beeverforge/product/triage.py"
DELIVERY = "tests/test_a_card_that_was_split_is_not_delivered_until_its_children_are.py"
GRANDCHILDREN = ("tests/test_local_flow.py::"
                 "test_a_child_over_the_rule_is_split_once_more_and_the_grandchildren_are_not")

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

    ("the grandchild test, alone, sees a grandchild sized again (the depth guard removed)",
     ACTIVITIES,
     "resize = generation == 1 and bool(",
     "resize = generation >= 1 and bool(",
     GRANDCHILDREN),

    ("the generation is searched for anywhere in the body, so the sizer's own text sets it",
     ACTIVITIES,
     "    found = _GENERATION.fullmatch(_unmarked(lines[-1])) if lines else None",
     "    found = _GENERATION.search(raw or \"\")"),

    ("the marker is read only as the factory wrote it, so a body saved in a tracker's editor "
     "(Jira's emphasis mark, Azure's html, an escape) reads as spent",
     ACTIVITIES,
     "    found = _GENERATION.fullmatch(_unmarked(lines[-1])) if lines else None",
     "    found = _re_module.fullmatch(r\"_Split generation: (\\d+)_\", lines[-1].strip()) if lines else None"),

    ("a wait on a card split once is followed into its parts (a project with no rule changes at "
     "pickup)",
     ACTIVITIES,
     " and tracker is not None and split_parent_of(getattr(card, \"title\", \"\")):",
     " and tracker is not None:"),

    ("a wait on a card closed because it was split reads the close alone (the sibling starts)",
     ACTIVITIES,
     "            if dead[dep] and tracker is not None and split_parent_of(",
     "            if False and split_parent_of("),

    ("a split card whose work is open holds nothing",
     ACTIVITIES,
     "                    if split == \"open\":\n                        still_open.add(dep)",
     "                    if split == \"open\":\n                        pass"),

    ("an open part of a split card is read as delivered",
     ACTIVITIES,
     "            return \"open\"   # held: nothing below changes that",
     "            continue"),

    ("a part that was split once more is not followed down to its own parts",
     ACTIVITIES,
     "        if deeper == \"open\":\n            return \"open\"",
     "        if False:\n            return \"open\""),

    ("a split card with a part closed without delivery reads as delivered",
     ACTIVITIES,
     "            worst = \"dead\"  # closed without delivery and not split, or split with a dead part",
     "            pass"),

    ("the column's titles are not read for the parts a tracker could not link",
     ACTIVITIES,
     "        if split_parent_of(getattr(read_card, \"title\", \"\")) == me and other not in known:",
     "        if False:"),

    ("an ordinary sub-issue of a withdrawn card is counted as a part of a split (the waiter is held, "
     "then started)",
     ACTIVITIES,
     "        if split_parent_of(getattr(part, \"title\", \"\")) != me:\n            continue",
     "        if False:\n            continue"),

    ("a card known not to be a split has its children read again on every poll",
     ACTIVITIES,
     "    if remembered and remembered in _NOT_A_SPLIT:\n        return None",
     "    if False:\n        return None"),

    ("a card known not to be a split is never remembered as one",
     ACTIVITIES,
     "            _NOT_A_SPLIT[remembered] = True",
     "            pass"),

    ("a child the column already read is read again",
     ACTIVITIES,
     "        part = column.get(canonical_ref(child))",
     "        part = None"),

    ("a re-size held for a person stays in the queue: pre-flight does not take it out",
     ACTIVITIES,
     "            _return_unready(project, tracker, ticket, why, _lang)\n"
     "            return PreflightVerdict(verdict=\"not_ready\", reasons=why)",
     "            return PreflightVerdict(verdict=\"not_ready\", reasons=why)"),
]
