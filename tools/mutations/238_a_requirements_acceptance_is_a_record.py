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
 11. a deployment with no metrics store keeps reading the file's status line as before.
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
]
