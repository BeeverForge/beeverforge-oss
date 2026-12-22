"""#1180: a project's requirements are published through the sink, proven red.

The guard is `tests/test_requirements_are_published.py`: a real corpus in a git repository, the
real local board and tracker with cards citing their requirements, the scheduled activity and
the after-action path, a fake sink and a fake clock. Each row breaks one rule the file states:
the fields and what is withheld, the bounds, the markers, removed requirements, the sink asked
before the corpus, retry and lock, the scheduled round, and every corpus-writing row.
"""

TEST = "tests/test_requirements_are_published.py"
MODULE = "beeverforge/observability/requirements_publication.py"
FILED = "beeverforge/product/filed.py"
CATALOG = "beeverforge/actions/catalog.py"
PORTS = "beeverforge/lifecycle/ports.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"

MUTATIONS = [
    ("the title is not cut at 200 characters", MODULE,
     '        "title": str(getattr(requirement, "title", "") or "")[:TITLE_CHARS],\n',
     '        "title": str(getattr(requirement, "title", "") or ""),\n'),

    ("every card is listed, past the bound of 200", MODULE,
     '        filed = {"cards": slim[:MAX_CARDS], "not_filed": not_filed}\n',
     '        filed = {"cards": slim, "not_filed": not_filed}\n'),

    ("more is not said beyond the 200 cards", MODULE,
     '        if total > MAX_CARDS:\n            filed["more"] = total - MAX_CARDS\n',
     '        if False:\n            filed["more"] = total - MAX_CARDS\n'),

    ("an oversize row keeps its cards instead of dropping them", MODULE,
     '    if len(json.dumps(body, ensure_ascii=False, default=str).encode("utf-8")) > ROW_BYTES:\n',
     '    if False:\n'),

    ("a card's title is published beside ref, stage and closed", MODULE,
     '            out.append({"ref": str(card.get("ref") or ""), "stage": str(card.get("stage") or ""),\n'
     '                        "closed": bool(card.get("closed"))})\n',
     '            out.append({"ref": str(card.get("ref") or ""), "title": str(card.get("title") or ""),\n'
     '                        "stage": str(card.get("stage") or ""), "closed": bool(card.get("closed"))})\n'),

    ("an unreadable corpus publishes an empty readable model", MODULE,
     '        pub = Publication(project=project, model=MODEL, ts=now.isoformat(), unreadable=True)\n',
     '        pub = Publication(project=project, model=MODEL, ts=now.isoformat(), unreadable=False)\n'),

    ("an unreadable board publishes empty card lists instead of null", MODULE,
     '        filed: dict[str, Any] = {"cards": None, "not_filed": not_filed}\n',
     '        filed: dict[str, Any] = {"cards": [], "not_filed": not_filed}\n'),

    ("a board read in part with an error publishes its partial cards", FILED,
     '        if error:\n'
     '            # A READ WITH SOME TICKETS AND AN ERROR IS NOT THE BOARD: showing it as the full\n',
     '        if error and not read:\n'
     '            # A READ WITH SOME TICKETS AND AN ERROR IS NOT THE BOARD: showing it as the full\n'),

    ("a round publishes unchanged rows again", MODULE,
     '                      rows=state.changed(rows), meta=meta)\n',
     '                      rows=list(rows), meta=meta)\n'),

    ("a requirement that leaves the corpus is never published as removed", MODULE,
     '            if state.hashes.get(key) != removed.hash:\n',
     '            if False:\n'),

    ("a round stopped halfway marks the rows it did not reach as removed", MODULE,
     '        if not left():\n            complete = False\n            break\n',
     '        if not left():\n            break\n'),

    ("the sink is asked only after the corpus is read", MODULE,
     '    if not publication.takes(sink, MODEL):\n'
     '        return RoundResult(project, said=f"the sink does not take {MODEL}")\n',
     '    if False:\n'
     '        return RoundResult(project, said=f"the sink does not take {MODEL}")\n'),

    ("a publication the sink did not take saves its state anyway", MODULE,
     '    if something and not publication.publish(sink, pub, state):\n'
     '        return RoundResult(project, pages=1, said="the sink did not take the publication")\n'
     '    state.data["last_read"] = now.isoformat()\n',
     '    if False and not publication.publish(sink, pub, state):\n'
     '        return RoundResult(project, pages=1, said="the sink did not take the publication")\n'
     '    state.data["last_read"] = now.isoformat()\n'),

    ("a held lock does not stop the read", MODULE,
     '        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)\n        return True\n',
     '        return True\n'),

    ("the scheduled round publishes no requirements", ACTIVITIES,
     '        parts.append("requirements: " + requirements_publication.publish_project(\n'
     '            project, sink=sink, clock=clock, until=until).said)\n',
     '        parts.append("requirements: none")\n'),

    ("the board's own publication after an action schedules no requirements", PORTS,
     '        schedule_for(self.project)\n',
     '        pass\n'),

    ("a corpus-writing row drops the publication", CATALOG,
     '@_publishes_requirements\nasync def _product_file_defect(',
     'async def _product_file_defect('),

    ("a refused action schedules a publication anyway", CATALOG,
     '        if getattr(outcome, "ok", False):\n'
     '            _schedule_requirements(str(kwargs.get("project") or ""))\n',
     '        if True:\n'
     '            _schedule_requirements(str(kwargs.get("project") or ""))\n'),
]
