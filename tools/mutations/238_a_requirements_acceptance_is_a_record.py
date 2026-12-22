"""A requirement's acceptance is a record the core keeps, and its file shows it, proven by breaking
it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/238_a_requirements_acceptance_is_a_record.py

The claims, each a row:

  1. a file that says `accepted` with no record is not accepted, and the disagreement is reported;
  2. a record's status is what the corpus reads, whatever the file's status line holds;
  3. a file status line that disagrees with the record is reported;
  4. the one-time migration carries existing accepted files into records, once per product;
  5. a legacy accepted file is migrated as accepted, not dropped by the migration;
  6. accepting writes the record beside the file's status line;
  7. a record that could not be written is reported as a failure, saying the file was written;
  8. dropping an accepted requirement records the drop;
  9. superseding an accepted requirement records the replacement;
 10. the product context loader reads the corpus against its product;
 11. a deployment with no metrics store keeps reading the file's status line as before;
 12. a record row without a status is skipped, never read as accepted;
 13. a record with no status passed to the parser does not accept a requirement;
 14. a second drop keeps who dropped it, and a drop reads the record over a stale file line;
 15. a drop whose record cannot be read changes nothing;
 16. supersession reads the record, not a hand-edited file line, for a twin or a stamp.
"""

TEST = "tests/test_a_requirements_acceptance_is_a_record.py"
CORPUS = "beeverforge/product/corpus.py"
AUTHORING = "beeverforge/product/authoring.py"
STORE = "beeverforge/product/requirement_acceptance.py"
LOADER = "beeverforge/product/loader.py"

MUTATIONS = [
    ("a file saying accepted with no record is trusted",
     CORPUS,
     "        if file_status == ACCEPTED:\n"
     "            status, superseded_by = PROPOSED, None\n",
     "        if False:\n"
     "            status, superseded_by = PROPOSED, None\n"),

    ("a record's status is ignored while the file still decides",
     CORPUS,
     "    if record_aware and record is not None:\n",
     "    if False:\n"),

    ("a disagreeing file status line is not reported",
     CORPUS,
     "        if not _record_agrees(status, superseded_by, file_status, file_superseded_by):\n"
     "            findings.append(Finding(\n",
     "        if False:\n"
     "            findings.append(Finding(\n"),

    ("the one-time migration does not run",
     CORPUS,
     "                if not migrated:\n"
     "                    legacy = []\n",
     "                if False:\n"
     "                    legacy = []\n"),

    ("the migration carries no accepted file into a record",
     CORPUS,
     "                        if req.status == ACCEPTED or (req.status == SUPERSEDED\n"
     "                                                      and req.was_accepted):\n",
     "                        if False:\n"),

    ("accepting writes the file line and no record",
     AUTHORING,
     "        if active and not requirement_acceptance.record(\n"
     "                product, number=number, status=requirement_acceptance.ACCEPTED,\n"
     "                revision=requirement_acceptance.revision_of(updated), by=accepted_by, on=day,\n",
     "        if False and not requirement_acceptance.record(\n"
     "                product, number=number, status=requirement_acceptance.ACCEPTED,\n"
     "                revision=requirement_acceptance.revision_of(updated), by=accepted_by, on=day,\n"),

    ("a record that could not be written is reported as success",
     AUTHORING,
     '                      "written and its record was not", docs_repo, path)\n'
     "            return WriteResult(ok=False, refusal=NOT_REFUSED, ref=path,\n"
     '                               detail=_w(language, "accept_unrecorded", number=number))\n',
     '                      "written and its record was not", docs_repo, path)\n'
     "            return WriteResult(ok=True, ref=path)\n"),

    ("dropping an accepted requirement does not record the drop",
     AUTHORING,
     "        if active and not requirement_acceptance.record(\n"
     "                product, number=number, status=requirement_acceptance.DROPPED,\n"
     "                revision=requirement_acceptance.revision_of(updated), by=dropped_by, on=day,\n",
     "        if False and not requirement_acceptance.record(\n"
     "                product, number=number, status=requirement_acceptance.DROPPED,\n"
     "                revision=requirement_acceptance.revision_of(updated), by=dropped_by, on=day,\n"),

    ("a supersession is never recorded",
     AUTHORING,
     "    if not rows:\n"
     "        return True\n",
     "    if True:\n"
     "        return True\n"),

    ("the product context loader does not read the corpus against its product",
     LOADER,
     "    corpus = load_corpus(path / docs.requirements_dir, product=product_key(project))\n",
     "    corpus = load_corpus(path / docs.requirements_dir)\n"),

    ("a deployment with no metrics store takes the record path",
     STORE,
     '        return metrics_sink_kind() != "null"\n',
     "        return True\n"),

    ("a record row without a status is read as accepted",
     STORE,
     '        status = str(extra.get("status") or "").strip().lower()\n',
     '        status = str(extra.get("status") or ACCEPTED).strip().lower()\n'),

    ("a record with no status passed to the parser is read as accepted",
     CORPUS,
     '        status = str(getattr(record, "status", "") or "")\n',
     '        status = str(getattr(record, "status", ACCEPTED) or ACCEPTED)\n'),

    ("a second drop writes a new record and rewrites who dropped it",
     AUTHORING,
     "            if existing.status == requirement_acceptance.DROPPED:\n",
     "            if False:\n"),

    ("dropping trusts a stale file status line over the record",
     AUTHORING,
     "            if existing.status == requirement_acceptance.SUPERSEDED:\n",
     "            if False:\n"),

    ("a drop whose record cannot be read still edits the file",
     AUTHORING,
     "    if active:\n"
     "        try:\n"
     "            existing = requirement_acceptance.snapshot(product)[0].get(int(number))\n"
     "        except Exception as exc:  # noqa: BLE001 — an unread record is not an empty one\n"
     '            log.error("BEEVERFORGE_PRODUCT_DROP_RECORD_UNREADABLE repo=%s path=%s (%s) — "\n',
     "    if False:\n"
     "        try:\n"
     "            existing = requirement_acceptance.snapshot(product)[0].get(int(number))\n"
     "        except Exception as exc:  # noqa: BLE001 — an unread record is not an empty one\n"
     '            log.error("BEEVERFORGE_PRODUCT_DROP_RECORD_UNREADABLE repo=%s path=%s (%s) — "\n'),

    ("a supersession twin is read from the file's line, not the record",
     AUTHORING,
     "    return sorted((r.number, r.status) for r in\n"
     "                  load_corpus(folder, product=product).requirements\n"
     "                  if r.slug == slug and r.number != number and r.is_live)\n",
     "    return sorted((r.number, r.status) for r in\n"
     "                  load_corpus(folder).requirements\n"
     "                  if r.slug == slug and r.number != number and r.is_live)\n"),

    ("a stale file line drops the was-accepted stamp of a retired promise",
     AUTHORING,
     "    if was_accepted or _status_of(text, name)[0] == ACCEPTED:\n",
     "    if _status_of(text, name)[0] == ACCEPTED:\n"),
]
