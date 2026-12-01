# `gh` samples (#743)

`run_view_log_failed_error.txt` is NOT a recording. It was written by hand in the shape
`gh run view <run-id> --log-failed` prints: one line per log line, `<job>\t<step>\t<timestamp> <text>`,
with `UNKNOWN STEP` where gh cannot name the step. No `gh` version produced it. The timestamps
(a fixed 1.1234567 s step) and the paths are placeholders.

What the tests rely on is only that a failing step's line carries `##[error]` somewhere in it,
after gh's prefix. `error_anchored_excerpt` matches the token anywhere in a line, so ANSI colour
codes before or after it do not stop the match; one that split the token itself would. How the
colour codes sit around `##[error]` in real `--log-failed` output is not confirmed here: replace
this file with a recorded one, naming the gh version and the command, when one is at hand.

The colour codes are stored as the four characters `\x1b` (not the ESC byte), and the test turns them
back into ESC when it reads the file: a raw ESC byte in a diff makes `gh pr diff` refuse to print it,
which the repository's own review reads.
\nThe colour codes are written the way `gh run view --log-failed` prints them: as the text `^[`, not\nthe ESC byte (measured, see `runtime/repairable.py`'s `_COLOUR`). A raw ESC byte would also stop\n`gh pr diff` printing the pull request's diff, which the repository's review reads.\n