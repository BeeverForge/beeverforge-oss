"""The change notes (#1196) are published by every pass that pushes, proven by cutting each part.

Run:  .venv/bin/python tools/mutate.py tools/mutations/1196_the_change_notes_are_rewritten_by_every_pass.py

Each row breaks one claim of `tests/test_the_change_notes_are_rewritten_by_every_pass_that_pushes.py`:

  1. a pass that leaves no file does not say it did not update the section;
  2. an old pull request's section goes below the account, not above it;
  3. a symlink at the notes path is read;
  4. a credential is withheld AFTER the read cut, so a cut that splits it leaves a head no shape finds;
  5. the commit adds the notes file;
  6. a refused body write is not said on the card.
"""

TEST = "tests/test_the_change_notes_are_rewritten_by_every_pass_that_pushes.py"
M = "beeverforge/orchestrator/machine.py"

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
     "            if notes is not None and ticket is not None:\n"
     '                self._emit(ticket, "note",\n'
     '                           "the change notes were not published',
     "            if False:\n"
     '                self._emit(ticket, "note",\n'
     '                           "the change notes were not published',
     TEST + "::test_a_forge_that_refuses_the_body_write_does_not_stop_the_job_and_the_card_says_so"),
]
