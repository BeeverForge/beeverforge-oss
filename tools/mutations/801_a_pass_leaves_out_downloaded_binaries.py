"""#801: a job's pass leaves out binaries and archives it downloaded into the worktree.

`JobRunner._commit` lists the new, untracked files at the repository root, picks the archives
(`.whl`, `.tar.gz`, `.zip`) and the executable binaries the card does not name, excludes them from
its `git add`, and names them in the job's journal and the pull request. One row per check; each
row targets the single test that shows it red, since the left-out wheel makes several tests in the
file fail at once.

WHAT IS NOT A ROW HERE. The failed-listing path (a non-zero `ls-files` leaves nothing out and logs a
warning) restores today's behaviour, which every test of the base already holds.
"""

TEST = "tests/test_a_pass_leaves_out_downloaded_binaries.py"

MACHINE = "beeverforge/orchestrator/machine.py"

_T = TEST + "::"
WHEEL = _T + "test_a_wheel_left_at_the_root_is_not_committed"
EXECUTABLE = _T + "test_an_untracked_executable_binary_at_the_root_is_not_committed"
NOTES = _T + "test_the_left_out_files_are_in_the_journal_and_the_pr_body"
NAMED = _T + "test_a_wheel_the_card_names_is_committed"
SCRIPT = _T + "test_an_executable_text_script_is_committed"
NESTED = _T + "test_a_nested_wheel_is_committed"
NOT_EXECUTABLE = _T + "test_a_non_executable_binary_at_the_root_is_committed"
GLOB = _T + "test_a_name_with_glob_characters_leaves_out_only_itself"
TIMEOUT = _T + "test_a_check_that_times_out_does_not_stop_the_commit"
PROBE_FAILS = _T + "test_a_probe_that_fails_says_so"
REFUSED = _T + "test_a_commit_git_refuses_notes_nothing_as_left_out"

MUTATIONS = [
    ("a wheel in a directory is read as a root file, and left out of the commit", MACHINE,
     '    return [name for name in listing.split("\\0") if name and "/" not in name]',
     '    return [name for name in listing.split("\\0") if name]', NESTED),

    ("an archive is not recognised by its suffix, so a downloaded wheel is committed", MACHINE,
     "    archives = [n for n in root if n.endswith(_LEFT_OUT_SUFFIXES)]",
     "    archives = []", WHEEL),

    ("no executable is probed, so a downloaded binary tool is committed", MACHINE,
     "    binaries = _executable_binaries(sandbox, ws, [n for n in root if n not in archives])",
     "    binaries = set()", EXECUTABLE),

    ("every executable reads as binary, so a text script the pass wrote is left out", MACHINE,
     '\'if [ -f "$f" ] && [ -x "$f" ] && [ "$(head',
     '\'if [ -f "$f" ] && [ -x "$f" ] && [ 1 ] || [ "$(head', SCRIPT),

    ("a binary that is not executable is left out too, so a data file the pass wrote is lost",
     MACHINE,
     '\'if [ -f "$f" ] && [ -x "$f" ] && [ "$(head',
     '\'if [ -f "$f" ] && [ "$(head', NOT_EXECUTABLE),

    ("a left-out name is a glob, so a wheel the card names is left out with it", MACHINE,
     '        shlex.quote(f":(exclude,literal){name}") for name in [*left_out, PR_NOTES_FILE])',
     '        shlex.quote(f":(exclude){name}") for name in [*left_out, PR_NOTES_FILE])', GLOB),

    ("a binary the card names is left out all the same", MACHINE,
     "    return sorted(n for n in {*archives, *binaries} if n not in named)",
     "    return sorted(n for n in {*archives, *binaries})", NAMED),

    ("the left-out names never reach the add, so the wheel is committed anyway", MACHINE,
     '    return "git add -A -- . " + " ".join(',
     '    return "git add -A" or " ".join(', WHEEL),

    ("the left-out files are not journalled as a warning", MACHINE,
     '            ticket, "warning",\n            "Left out of the commit: "',
     '            ticket, "note",\n            "Left out of the commit: "', NOTES),

    ("a file already reported is reported again at every pass", MACHINE,
     "        fresh = [n for n in names if n not in known]",
     "        fresh = list(names)", NOTES),

    ("the pull request does not list the files left out of its commit", MACHINE,
     '        lines += [f"- `{n}`" for n in left_out]',
     "        pass", NOTES),

    ("a box that times out during the check stops the commit", MACHINE,
     "    except Exception as exc:  # the check is advisory; the commit goes on as before",
     "    except ValueError as exc:  # the check is advisory; the commit goes on as before",
     TIMEOUT),

    ("a probe that exits non-zero is read as no binary, and nobody is told", MACHINE,
     '    if rc != 0:\n        log.warning("could not %s (exit %s)',
     '    if False:\n        log.warning("could not %s (exit %s)', PROBE_FAILS),

    ("the files are noted as left out before git has taken the commit", MACHINE,
     "        add = _add_leaving_out(left_out)\n",
     "        add = _add_leaving_out(left_out)\n"
     "        self._note_left_out_binaries(ticket, left_out)\n", REFUSED),
]
