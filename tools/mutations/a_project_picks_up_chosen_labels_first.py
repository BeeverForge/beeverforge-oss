"""A project picks up cards with chosen labels first — `pickup_priority`, proven by breaking it.

THREE CLAIMS:

  1. **The order is the list's.** A card ranks by the first listed label it carries, unlisted cards
     come after every listed one, board order breaks ties, labels match without regard to case,
     and the order is applied in `scan_todo` before the free-slot cut.
  2. **What the cards declare wins.** A card is never put ahead of a card of the column it waits
     on, and the parts of one split keep their order. A card the scan does not start (its
     repository's box gate holds it) holds the cards that wait on it, down the chain, and the log
     names the pair.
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
CLI = "beeverforge/cli.py"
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
     # the lane's cut (#473) stands between the order and the free-slot cut; this row keeps it
     # ahead of the free-slot cut and moves the order behind both
     "    if priority:\n        admitted = _in_pickup_order(open_refs, admitted, labels_of, read, "
     "priority)\n    admitted = await _within_the_projects_lane(inp.project, admitted, beside=beside,\n                                              record_waits=record_waits)\n"
     "    return await _no_more_than_the_floor_has_free(admitted)",
     "    admitted = await _within_the_projects_lane(inp.project, admitted, beside=beside,\n                                              record_waits=record_waits)\n"
     "    cut = await _no_more_than_the_floor_has_free(admitted)\n    if priority:\n        cut = "
     "_in_pickup_order(open_refs, cut, labels_of, read, priority)\n    return cut"),

    # ── 2. what the cards declare wins ──────────────────────────────────────────────────────────
    ("a card may go ahead of a card it waits on", ORDER,
     "        ready = [ref for ref in left if all(d in taken for d in waits[ref])]",
     "        ready = list(left)"),

    # THE WAITS OF THE COLUMN MOVED TO `pickup_order.waits_in_column` (T6, one queue order): the
    # pickup and every reader of the queue ask the same function
    ("a card's depends_on is not read at pickup", ORDER,
     '        waits[ref] = [here[_key(d)] for d in (getattr(ticket, "depends_on", None) or [])\n'
     "                      if _key(d) in here]",
     "        waits[ref] = []"),

    ("the parts of one split are not held in their order", ORDER,
     "            waits[ref] = [*waits[ref], *earlier]",
     "            waits[ref] = list(waits[ref])"),

    ("a card that waits on a card the box gate holds is started in its place", ACTIVITIES,
     "    out = [ref for ref in order if ref in chosen and ref not in held]",
     "    out = [ref for ref in order if ref in chosen]"),

    ("a card the scan did not admit counts as started, so nothing waits for it", ORDER,
     "        if ref not in chosen:\n            continue\n",
     ""),

    ("a held card counts as started, so the hold stops at the first card of a chain", ORDER,
     "        if before is None:\n            starts.add(ref)\n        else:\n"
     "            held[ref] = before",
     "        starts.add(ref)\n        if before is not None:\n            held[ref] = before"),

    ("a card is held by a card the order put after it, so a cycle never starts", ORDER,
     "                       if d in at and at[d] < at[ref] and d not in starts), None)",
     "                       if d in at and d not in starts), None)"),

    ("a held card is not said in the log", ACTIVITIES,
     "    for ref, before in held.items():",
     "    for ref, before in ():"),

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
     "    if priority or required:\n"
     "        from beeverforge.adapters.board.base import items_with_labels",
     "    if True:\n"
     "        from beeverforge.adapters.board.base import items_with_labels"),

    # ── the setting, its row and its report ─────────────────────────────────────────────────────
    ("the row writes nothing", CATALOG,
     "        changed = ProjectRegistry().set_pickup_priority(found.name, wanted)",
     "        changed = False", SETTING),

    ("the shell verb stores `urgent,bug` as one label", CLI,
     '    wanted = [part for label in labels or [] for part in label.split(",")]\n'
     '    params: dict[str, object] = {"labels": []} if clear else '
     '{"labels": wanted} if labels else {}\n'
     '    _says_the_row(_perform("pickup_priority"',
     '    wanted = list(labels or [])\n'
     '    params: dict[str, object] = {"labels": []} if clear else '
     '{"labels": wanted} if labels else {}\n'
     '    _says_the_row(_perform("pickup_priority"', SETTING),

    ("a label that is not text is stored", LABELS,
     '        if not isinstance(item, str):\n            raise ValueError(f"{item!r} is not a label '
     '— every label is text")',
     "        if not isinstance(item, str):\n            continue", SETTING),

    ("doctor stops saying the list", DOCTOR,
     "        *([_guarded(\"pickup_priority\", lambda: _pickup_priority(probes))]\n"
     "          if probes.pickup_priority else []),",
     "", SETTING),
]
