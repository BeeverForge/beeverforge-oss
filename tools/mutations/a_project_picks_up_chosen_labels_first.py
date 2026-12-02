"""A project picks up cards with chosen labels first — `pickup_priority`, proven by breaking it.

THREE CLAIMS:

  1. **The order is the list's.** A card ranks by the first listed label it carries, unlisted cards
     come after every listed one, board order breaks ties, labels match without regard to case,
     and the order is applied in `scan_todo` before the free-slot cut.
  2. **What the cards declare wins.** A card is never put ahead of a card of the column it waits
     on, and the parts of one split keep their order.
  3. **The labels come with the column, and only when asked.** Each row answers them in the read
     that lists the column; with the setting empty the queue is read exactly as before.
"""

TEST = "tests/test_a_project_picks_up_chosen_labels_first.py"

ROWS = "tests/test_each_board_reads_labels_with_its_column.py"
SETTING = "tests/test_pickup_priority_is_set_through_the_catalogue.py"

ORDER = "beeverforge/runtime/pickup_order.py"
LABELS = "beeverforge/contracts/labels.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
GITHUB = "beeverforge/adapters/tracker/github_project.py"
JIRA = "beeverforge/adapters/board/jira.py"
ADO = "beeverforge/adapters/board/azure_devops.py"
LOCAL = "beeverforge/adapters/board/local.py"
CATALOG = "beeverforge/actions/catalog.py"
DOCTOR = "beeverforge/doctor.py"

MUTATIONS = [
    # ── 1. the order is the list's ──────────────────────────────────────────────────────────────
    ("a card ranks by the LAST listed label it carries, not the highest", ORDER,
     "    return next((i for i, key in enumerate(keys) if key in carried), len(keys))",
     "    return max((i for i, key in enumerate(keys) if key in carried), default=len(keys))"),

    ("labels are matched case-sensitively", LABELS,
     '    return str(label or "").strip().casefold()',
     '    return str(label or "").strip()'),

    ("board order no longer breaks a tie", ORDER,
     "        pick = min(ready, key=lambda ref: (standing[ref], at[ref]))",
     "        pick = min(ready, key=lambda ref: (standing[ref], -at[ref]))"),

    ("scan_todo forgets to order the queue", ACTIVITIES,
     "        admitted = _in_pickup_order(open_refs, admitted, labels_of, read, priority)",
     "        pass"),

    ("the order is applied AFTER the free-slot cut, so the cut keeps the board's first cards",
     ACTIVITIES,
     "    if priority:\n        admitted = _in_pickup_order(open_refs, admitted, labels_of, read, "
     "priority)\n    return await _no_more_than_the_floor_has_free(admitted)",
     "    cut = await _no_more_than_the_floor_has_free(admitted)\n    if priority:\n        cut = "
     "_in_pickup_order(open_refs, cut, labels_of, read, priority)\n    return cut"),

    # ── 2. what the cards declare wins ──────────────────────────────────────────────────────────
    ("a card may go ahead of a card it waits on", ORDER,
     "        ready = [ref for ref in left if all(d in taken for d in waits[ref])]",
     "        ready = list(left)"),

    ("a card's depends_on is not read at pickup", ACTIVITIES,
     '        waits[ref] = [here[key(d)] for d in (getattr(ticket, "depends_on", None) or [])\n'
     "                      if key(d) in here]",
     "        waits[ref] = []"),

    ("the parts of one split are not held in their order", ACTIVITIES,
     "            waits[ref] = [*waits[ref], *earlier]",
     "            waits[ref] = list(waits[ref])"),

    # ── 3. the labels come with the column, and only when asked ─────────────────────────────────
    ("the GitHub column query no longer asks for the issue's labels", GITHUB,
     '        issue_labels = " labels(first:20) { nodes { name } }" if labels else ""',
     '        issue_labels = ""', ROWS),

    ("the plain GitHub queue read pays for labels too", GITHUB,
     '        issue_labels = " labels(first:20) { nodes { name } }" if labels else ""',
     '        issue_labels = " labels(first:20) { nodes { name } }"', ROWS),

    ("the Jira search no longer asks for labels", JIRA,
     '        for i in (self._queue(status, fields="status,labels") or []) if i.get("key")]',
     '        for i in (self._queue(status) or []) if i.get("key")]', ROWS),

    ("Azure Boards no longer reads the column's tags", ADO,
     '        fields = "System.Id,System.Tags" + (",System.AreaPath" if self._default_repo else "")',
     '        fields = "System.Id" + (",System.AreaPath" if self._default_repo else "")', ROWS),

    ("an unreadable tag set empties the Azure queue", ADO,
     "            return [(ref, []) for ref in self._qualify(ids)]",
     "            return []", ROWS),

    ("the local board no longer joins its labels", LOCAL,
     "            if r[\"label\"]:\n                out[str(r[\"ref\"])].append(str(r[\"label\"]))",
     "            pass", ROWS),

    ("with the setting empty, the scan asks for labels anyway", ACTIVITIES,
     '    priority = list(getattr(project, "pickup_priority", None) or [])\n    labels_of: dict',
     '    priority = list(getattr(project, "pickup_priority", None) or []) or ["-"]\n'
     "    labels_of: dict"),

    # ── the setting, its row and its report ─────────────────────────────────────────────────────
    ("the row writes nothing", CATALOG,
     "        changed = ProjectRegistry().set_pickup_priority(found.name, wanted)",
     "        changed = False", SETTING),

    ("a label that is not text is stored", LABELS,
     '        if not isinstance(item, str):\n            raise ValueError(f"{item!r} is not a label '
     '— every label is text")',
     "        if not isinstance(item, str):\n            continue", SETTING),

    ("doctor stops saying the list", DOCTOR,
     "        *([_guarded(\"pickup_priority\", lambda: _pickup_priority(probes))]\n"
     "          if probes.pickup_priority else []),",
     "", SETTING),
]
