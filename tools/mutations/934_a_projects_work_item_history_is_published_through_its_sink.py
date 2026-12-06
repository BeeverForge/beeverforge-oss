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
saying done, Azure's page cost understated. The first review (rows 14-18): Azure and the file
board paged by offset again, GitHub's page cost and page bound, one failing project ending the
round. The second review (rows 19-29): projects run one at a time, a round limit again, a
timed-out read running beside the next round, Jira's duplicate and its case, Jira's sliding
window, a failed round publishing part of itself, a header that forgets the backfill, the first
read of an item winning, GitHub's project scope and board items. The third review (rows 30-34):
labels lower-cased on Azure and the file board, Jira's several not-delivered names and their JSON
form, Jira's stable order. Row 35: an empty incremental Jira page from a project it cannot see.
The rest (rows 36-41): an
unreadable page published as a readable history, a sink that declined it given it anyway, a sink
without the capability read for, the SQLite store's marker never written, the schedule never
reconciled and its workflow never registered.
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
     '            return "duplicate"\n        return "done"\n',
     '            return "duplicate"\n        return None\n',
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

    # RETIRED 2026-12-06: "Jira rebuilds its query on every page of a pass". Since the window is
    # an absolute moment (row "Jira's window slides…" below), a query rebuilt from the same
    # watermark is the same query, so carrying it in the cursor guards nothing a test can see.

    ("one project that fails ends the round of every project after it",
     "beeverforge/runtime/temporal/workflow.py",
     "                except ActivityError as exc:\n                    cause = getattr(exc, \"cause\", None) or exc\n",
     "                except ZeroDivisionError as exc:\n                    cause = getattr(exc, \"cause\", None) or exc\n"),

    # ── the second review: concurrent rounds, Jira's reasons and window, all-or-nothing rounds ──
    ("the round's projects run one at a time", "beeverforge/runtime/temporal/workflow.py",
     "        gate = asyncio.Semaphore(WORK_HISTORY_AT_ONCE)\n",
     "        gate = asyncio.Semaphore(1)\n"),

    ("the round has a limit of its own again", "beeverforge/runtime/temporal/schedule.py",
     "            # NO ROUND LIMIT, on purpose: one activity per project, each under its own limit and\n",
     "            execution_timeout=timedelta(minutes=12),\n"),

    # re-pinned (#935): the lock and the all-or-nothing round live in the shared round
    ("a round that times out leaves its read running beside the next", PUB,
     "            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)\n",
     "            pass\n"),

    ("Jira never says duplicate", "beeverforge/adapters/tracker/jira.py",
     "        if resolution and resolution.casefold() == self.duplicate_resolution.casefold():\n",
     "        if False:\n",
     ADAPTERS),

    ("Jira's Duplicate is matched with its case", "beeverforge/adapters/tracker/jira.py",
     "        if resolution and resolution.casefold() == self.duplicate_resolution.casefold():\n",
     "        if resolution and resolution == self.duplicate_resolution:\n",
     ADAPTERS),

    ("Jira's window slides with the clock, page after page", "beeverforge/adapters/tracker/jira.py",
     "            since = _history_since(updated_since)\n",
     "            since = _jql_since(updated_since)\n",
     ADAPTERS),

    ("a round that failed a page publishes what it read before", PUB,
     "            items = []\n            for k in _PASS_KEYS:\n",
     "            for k in _PASS_KEYS:\n"),

    ("an unreadable round's header forgets the backfill", PUB,
     "                **pass_header(state.data)}\n",
     "                **({} if unreadable else pass_header(state.data))}\n"),

    ("the first read of an item in a round wins over its newest", PUB,
     "        seen[row.key] = row\n",
     "        seen.setdefault(row.key, row)\n"),

    ("a token without the project scope makes every GitHub page unreadable",
     "beeverforge/adapters/tracker/github.py",
     '        if answer == "scope":\n',
     "        if False:\n",
     ADAPTERS),

    ("GitHub asks for board items with no board to find them on",
     "beeverforge/adapters/tracker/github.py",
     "        boards = self.board is not None\n",
     "        boards = True\n",
     ADAPTERS),

    # ── the third review: labels as written, several not-delivered names, a stable Jira order ──
    ("Azure Boards lower-cases the labels it publishes", "beeverforge/adapters/tracker/azure_devops.py",
     '            labels=split_tags(fields.get("System.Tags")),\n',
     '            labels=[t.lower() for t in split_tags(fields.get("System.Tags"))],\n',
     ADAPTERS),

    ("the file board lower-cases the labels it publishes", "beeverforge/adapters/tracker/local.py",
     '                        held[lab["ref"]].append(lab["label"])   # as written (#934)\n',
     '                        held[lab["ref"]].append(lab["label"].lower())\n',
     ADAPTERS),

    ("Jira reads only the first not-delivered resolution", "beeverforge/adapters/tracker/jira.py",
     "        wanted = {name.casefold() for name in self.not_delivered_resolutions}\n",
     "        wanted = {self.not_delivered_resolution.casefold()}\n",
     ADAPTERS),

    ("Jira reads a declared JSON list as one name", "beeverforge/adapters/tracker/jira.py",
     "            if isinstance(loaded, list):\n                raw = loaded\n",
     "            if False:\n                raw = loaded\n",
     ADAPTERS),

    ("Jira's history has no stable order for its token to resume", "beeverforge/adapters/tracker/jira.py",
     '            jql = " AND ".join(clauses) + " ORDER BY updated DESC, key DESC"\n',
     '            jql = " AND ".join(clauses) + " ORDER BY updated DESC"\n',
     ADAPTERS),

    # ── the review of 86f01d7 ───────────────────────────────────────────────────────────────────
    ("an empty incremental Jira page from a project it cannot see reads as no change",
     "beeverforge/adapters/tracker/jira.py",
     "        if not issues and not token and not self._project_exists():\n",
     "        if not issues and not token and not updated_since and not self._project_exists():\n",
     ADAPTERS),

    # ── the marker, the capability, the store, the schedule ─────────────────────────────────────
    ("a page that could not be read is published as a readable history", PUB,
     "            return items, done, True\n",
     "            return items, done, False\n"),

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
