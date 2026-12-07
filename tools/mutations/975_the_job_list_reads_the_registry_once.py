"""The job list reads the project registry once for a scan, not once per row (#975).

Run:  .venv/bin/python tools/mutate.py tools/mutations/975_the_job_list_reads_the_registry_once.py

Rows 1 to 4 each cut one link of the chain that hands the scan's names down to the row (`_listed`
to `_enriched_in_order` to `_enriched` to `_row` to `parse_job_id`): drop any one and the rows read
the registry again, one parse each, which is the defect as it shipped. Row 5 reads the names once
for each BATCH of eight instead of once for the scan: it is no longer one parse per row, and the
guard still goes red, because it holds ONE. Row 6 stops degrading: an unreadable registry fails
the whole list, where the rule is that a job list never refuses for that. Row 7 degrades into the
old per-row read: the failure is swallowed, but the rows are handed no names, so each one reads the
unreadable registry again and says so again, fifty warnings for one read.
"""

TEST = "tests/test_the_job_list_reads_the_registry_once.py"

VIEW = "beeverforge/runtime/temporal/view.py"

MUTATIONS = [
    ("`_row` forgets the scan's names, so `parse_job_id` reads the registry for every row", VIEW,
     "    project, issue = parse_job_id(wf.id, known_projects=known_projects)\n",
     "    project, issue = parse_job_id(wf.id)\n"),

    ("`_enriched` does not hand the names to the row", VIEW,
     "    row = _row(wf, namespace, known_projects)\n",
     "    row = _row(wf, namespace)\n"),

    ("`_enriched_in_order` does not hand the names to the workflow's question", VIEW,
     "            return await _enriched(client, wf, namespace, known_projects)\n",
     "            return await _enriched(client, wf, namespace)\n"),

    ("`_listed` reads the names and hands them to nobody", VIEW,
     "await _enriched_in_order(client, asked, namespace, room, known):",
     "await _enriched_in_order(client, asked, namespace, room):"),

    ("THE READ MOVES INTO THE BATCH: one parse for each eight rows, not one for the scan", VIEW,
     "await _enriched_in_order(client, asked, namespace, room, known):",
     "await _enriched_in_order(client, asked, namespace, room,\n"
     "                                       _the_names_a_scan_files_its_rows_by()):"),

    ("an unreadable registry fails the whole list instead of degrading", VIEW,
     "    except Exception as exc:  # noqa: BLE001 — a convenience here, not a dependency\n"
     "        log.warning(\"could not read the project registry (%s) — parsing this job",
     "    except ZeroDivisionError as exc:  # noqa: BLE001 — not a dependency\n"
     "        log.warning(\"could not read the project registry (%s) — parsing this job"),

    ("the failure is swallowed but the rows get no names, so each reads the registry again", VIEW,
     "                    \"their last hyphen, which is wrong for a ref that contains one\", exc)\n"
     "        return []\n",
     "                    \"their last hyphen, which is wrong for a ref that contains one\", exc)\n"
     "        return None\n"),
]
