"""#934 — a project's work-item history is published through the sink, and every way it can go
back to republishing everything, overspending the tracker's budget or writing an absent field as a
value is red.

Run:  .venv/bin/python tools/mutate.py \\
          tools/mutations/934_a_projects_work_item_history_is_published_through_its_sink.py

The hash guard (rows 1-4): every item offered again, a landed hash forgotten, a comment-only update
republished, a publication the sink refused remembered as landed. The paging bound (rows 5-9): the
budget ignored, the jobs' cushion spent, a budget that could not be read spent blind, a round that
reads past its allowance, a backfill that says the wrong moment it is complete from. Absent versus
zero (rows 10-13): a missing field published as `null`, a blank one published as `""`, Jira never
saying done, Azure's page cost understated. The review of the first head (rows 14-19): Azure and the
file board paged by offset again, GitHub's page cost and page bound, Jira's query rebuilt per page,
one failing project ending the round. The rest: an unreadable
page published as a readable history, a sink that declined it given it anyway, a sink without the
capability read for, the SQLite store's marker never written, the schedule never reconciled and its
workflow never registered.
"""

TEST = "tests/test_a_projects_work_item_history_is_published_through_its_sink.py"
ADAPTERS = "tests/test_every_tracker_yields_the_same_work_item_fields.py"

PUB = "beeverforge/observability/publication.py"
HIST = "beeverforge/observability/work_history.py"
PORT = "beeverforge/adapters/tracker/base.py"
STORE = "beeverforge/observability/sqlite_metrics.py"

MUTATIONS = [
    # ── the hash guard ──────────────────────────────────────────────────────────────────────────
    ("every item read is offered again, changed or not", PUB,
     "        return [row for row in rows if self.hashes.get(row.key) != row.hash]\n",
     "        return list(rows)\n"),

    ("a publication that landed does not remember its rows' hashes", PUB,
     "            self.hashes[row.key] = row.hash\n",
     "            pass\n"),

    ("the hash covers the update stamp, so a comment republishes the item", PORT,
     '        return self.model_dump(exclude_none=True, exclude={"updated_at"})\n',
     "        return self.model_dump(exclude_none=True)\n"),

    # re-pinned (#935): the paged round moved into `publication.publish_round`
    ("a publication the sink did not take is remembered as published", PUB,
     "    if something and not publish(sink, pub, state):\n",
     "    if something and not (publish(sink, pub, state) or True):\n"),

    # ── the paging bound ────────────────────────────────────────────────────────────────────────
    # re-pinned (#935): the budget and the pass moved into `publication.py`
    ("the round reads its own bound whatever the budget says", PUB,
     "    return max(0, min(most, spare // cost))\n",
     "    return most\n"),

    ("the cushion above the vendor's floor is spent", PUB,
     "    spare = answer.remaining - 2 * max(0, answer.floor)\n",
     "    spare = answer.remaining\n"),

    ("a budget that could not be read is spent blind", PUB,
     "                    str(exc)[:160])\n        return 0\n",
     "                    str(exc)[:160])\n        return most\n"),

    ("a round reads past the pages it was allowed", PUB,
     "    while done < pages and time_left():\n",
     "    while time_left():\n"),

    ("a backfill says it is complete from the newest item it read, not the oldest", PUB,
     '                data["complete_from"] = min([*stamps,',
     '                data["complete_from"] = max([*stamps,'),

    # ── absent versus zero ──────────────────────────────────────────────────────────────────────
    ("a field the tracker did not give is published as null", PORT,
     '        return self.model_dump(exclude_none=True, exclude={"updated_at"})\n',
     '        return self.model_dump(exclude={"updated_at"})\n'),

    ("a blank field from an adapter is published as an empty string", PORT,
     "        if isinstance(value, str) and not value.strip():\n            return None\n",
     "        if False:\n            return None\n"),

    ("Jira never says done, so its delivered-per-week reads zero",
     "beeverforge/adapters/tracker/jira.py",
     '                             else "done") if closed else None),\n',
     "                             else None) if closed else None),\n",
     ADAPTERS),

    ("Azure Boards says a page costs one request, not two",
     "beeverforge/adapters/tracker/azure_devops.py",
     "    history_page_cost = 2\n",
     "    history_page_cost = 1\n",
     ADAPTERS),

    # ── the review of the first head: keyset paging, page cost, one query per pass, one activity
    # per project ────────────────────────────────────────────────────────────────────────────────
    ("Azure pages without its key, so a backfill re-reads its first page for ever and never "
     "passes the WIQL ceiling", "beeverforge/adapters/tracker/azure_devops.py",
     "            clauses.append(f\"([System.ChangedDate] < '{at}' OR ([System.ChangedDate] = '{at}' \"\n",
     "            clauses.append(f\"(1 = 1 OR ([System.ChangedDate] = '{at}' \"\n",
     ADAPTERS),

    ("the file board pages by an offset again, so a card removed mid-backfill hides another",
     "beeverforge/adapters/tracker/local.py",
     "                    \"AND (? = '' OR c.updated_at < ? OR (c.updated_at = ? AND c.ref < ?)) \"\n",
     "                    \"AND (? = '' OR ? = ? OR (? = '' AND 1 = ?)) \"\n",
     ADAPTERS),

    ("GitHub charges a history page as one request", "beeverforge/adapters/tracker/github.py",
     "    history_page_cost = math.ceil((1 + 2 * HISTORY_PAGE_MAX) / 100)\n",
     "    history_page_cost = 1\n",
     ADAPTERS),

    ("GitHub asks for pages larger than the one its cost is priced at",
     "beeverforge/adapters/tracker/github.py",
     '                "-F", f"first={max(1, min(int(page_size), HISTORY_PAGE_MAX))}"]\n',
     '                "-F", f"first={max(1, min(int(page_size), 100))}"]\n',
     ADAPTERS),

    ("Jira rebuilds its query on every page of a pass", "beeverforge/adapters/tracker/jira.py",
     "        jql, token = _history_cursor(cursor)\n",
     "        jql, token = \"\", _history_cursor(cursor)[1]\n",
     ADAPTERS),

    ("one project that fails ends the round of every project after it",
     "beeverforge/runtime/temporal/workflow.py",
     "            except ActivityError as exc:\n                cause = getattr(exc, \"cause\", None) or exc\n",
     "            except ZeroDivisionError as exc:\n                cause = getattr(exc, \"cause\", None) or exc\n"),

    # ── the marker, the capability, the store, the schedule ─────────────────────────────────────
    ("a page that could not be read is published as a readable history", PUB,
     "        if not isinstance(page, read.page_type):\n            return items, done, True\n",
     "        if not isinstance(page, read.page_type):\n            return items, done, False\n"),

    ("a sink that declined the model is given it anyway", PUB,
     "        return sink.takes(model) is True  # type: ignore[union-attr]\n",
     "        return True\n"),

    ("the tracker is read for a sink that does not take the history", PUB,
     "    if not takes(sink, model):\n",
     "    if False:\n"),

    ("the SQLite store never writes the header that carries the marker", STORE,
     '        rows.append(("", content_hash(header), header))\n',
     ""),

    ("the worker never reconciles the history's schedule at boot",
     "beeverforge/runtime/temporal/schedule.py",
     "    out.append(await ensure_work_history())\n",
     ""),

    ("the worker never registers the history's workflow", "beeverforge/runtime/temporal/worker.py",
     "                   WorkHistoryWorkflow,\n",
     ""),
]
