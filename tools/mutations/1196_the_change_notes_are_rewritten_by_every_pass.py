"""The change notes (#1196) are published by every pass that pushes, proven by cutting each part.

Run:  .venv/bin/python tools/mutate.py tools/mutations/1196_the_change_notes_are_rewritten_by_every_pass.py

Each row breaks one claim of `tests/test_the_change_notes_are_rewritten_by_every_pass_that_pushes.py`:

  1. a pass that leaves no file does not say it did not update the section;
  2. an old pull request's section goes below the account, not above it;
  3. a symlink at the notes path is read;
  4. a credential is withheld AFTER the read cut, so a cut that splits it leaves a head no shape finds;
  5. the commit adds the notes file;
  6. a refused body write is not said on the card;
  7. the first pass does not remove an earlier pass's notes file before it starts;
  8. a later pass does not remove it either;
  9. the removal itself removes nothing;
 10. a body the forge cannot read is not said on the card;
 11. a card of documents counts the notes file as a change to the code repository;
 12. a CI repair held for silencing a gate does not rewrite the notes;
 13. a CI repair that pushes does not rewrite the notes;
 14. a stop the engine reports is not heard, so the stopped pass publishes;
 15. the `Cost:` row does not grow by the later pass's cost.
"""

TEST = "tests/test_the_change_notes_are_rewritten_by_every_pass_that_pushes.py"
M = "beeverforge/orchestrator/machine.py"
DOCS = "tests/test_a_document_card_is_delivered_into_the_context_repository.py"

MUTATIONS = [
    ("the 'Not updated by' mark is not written", M,
     '        out += ["", f"Not updated by {notes.stale}: it left no notes file."]\n',
     '        out += []\n',
     TEST + "::test_a_pass_that_leaves_no_notes_file_keeps_the_section_and_says_which_pass_did_not_update_it"),

    ("the section goes below the account, not above it", M,
     "    at = next((floor + i for i, row in reversed(list(enumerate(rows[floor:])))\n"
     "               if row == AGENT_ACCOUNT_HEADING), None)\n",
     "    at = next((floor + i for i, row in reversed(list(enumerate(rows[floor:])))\n"
     "               if row == '## never a heading'), None)\n",
     TEST + "::test_a_pull_request_opened_before_this_change_gets_the_section_above_the_account_and_nothing_else_moves"),

    ("a symlink at the notes path is read", M,
     "        if path.is_symlink() or not path.is_file():\n",
     "        if not path.is_file():\n",
     TEST + "::test_a_notes_file_that_is_a_symlink_or_not_a_plain_file_is_not_read"),

    ("credentials are withheld after the read cut, not before", M,
     '    text = _without_credentials(raw.decode("utf-8", errors="replace")).strip()\n'
     '    return (text[:_NOTES_READ_MAX], len(text)) if text else None\n',
     '    whole = raw.decode("utf-8", errors="replace").strip()\n'
     '    text = _without_credentials(whole[:_NOTES_READ_MAX])\n'
     '    return (text, len(whole)) if text else None\n',
     TEST + "::test_a_credential_the_read_ceiling_would_split_is_withheld_before_the_cut"),

    ("the commit's add no longer excludes the notes file", M,
     "for name in [*left_out, PR_NOTES_FILE])",
     "for name in [*left_out])",
     TEST + "::test_the_first_pass_publishes_its_notes_and_never_commits_the_file"),

    ("a refused body write does not say the notes were not published", M,
     "            self._notes_not_published(notes, ticket, \"the forge refused the pull request's \"",
     "            self._notes_not_published(None, ticket, \"the forge refused the pull request's \"",
     TEST + "::test_a_forge_that_refuses_the_body_write_does_not_stop_the_job_and_the_card_says_so"),

    ("the first pass does not clear an earlier pass's notes file", M,
     "            if not resuming and not old_landing:\n"
     "                _clear_pr_notes(ws)\n",
     "            if False:\n"
     "                _clear_pr_notes(ws)\n",
     TEST + "::test_an_earlier_pass_notes_file_left_on_disk_is_not_the_first_pass_notes"),

    ("a later pass does not clear an earlier pass's notes file", M,
     "            # THE NOTES READ AFTER THIS PASS ARE ITS OWN, or none: never an earlier pass's file\n"
     "            _clear_pr_notes(ws)\n",
     "            # THE NOTES READ AFTER THIS PASS ARE ITS OWN, or none: never an earlier pass's file\n",
     TEST + "::test_an_earlier_pass_notes_file_left_on_disk_is_marked_not_updated_not_republished"),

    ("the removal removes nothing", M,
     "        (root / PR_NOTES_FILE).unlink(missing_ok=True)\n",
     "        pass\n",
     TEST + "::test_an_earlier_pass_notes_file_left_on_disk_is_marked_not_updated_not_republished"),

    ("a body the forge cannot read is not said on the card", M,
     "            self._notes_not_published(notes, ticket, \"the pull request's description could not \"",
     "            self._notes_not_published(None, ticket, \"the pull request's description could not \"",
     TEST + "::test_a_forge_that_cannot_read_the_body_does_not_stop_the_job_and_the_card_says_so"),

    ("a card of documents counts the notes file as a code change", M,
     'f":(exclude){OUTBOX}", f":(exclude,literal){PR_NOTES_FILE}"))',
     'f":(exclude){OUTBOX}",))',
     DOCS + "::test_a_card_of_documents_that_wrote_only_its_change_notes_delivered_nothing"),

    ("a CI repair held for silencing a gate does not rewrite the notes", M,
     "                                           notes=self._notes_of(ws, passes[0]), ticket=ticket)",
     "                                           ticket=ticket)",
     TEST + "::test_a_ci_repair_held_for_silencing_a_gate_still_rewrites_the_notes"),

    ("a CI repair that pushes does not rewrite the notes", M,
     "                                       notes=self._notes_of(ws, passes[0]) if pushed else None,",
     "                                       notes=None,",
     TEST + "::test_a_ci_repair_rewrites_the_notes"),

    ("a stop the engine reports is not heard", M,
     "        if stop is not None and not stop.still_keeping() and stop.confirm():\n",
     "        if False:\n",
     TEST + "::test_a_pass_stopped_after_it_changed_the_code_publishes_nothing_and_the_next_pass_rewrites"),

    ("the Cost row does not grow by the later pass's cost", M,
     '                rows[cost_at] = f"{_COST_LINE}{stood + owed:.4f}"',
     '                rows[cost_at] = f"{_COST_LINE}{stood:.4f}"',
     TEST + "::test_the_cost_row_grows_by_exactly_what_the_later_pass_cost"),
]
