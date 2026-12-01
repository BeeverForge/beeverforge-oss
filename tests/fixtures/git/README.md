# `ls-files-others-z.txt`: what `git ls-files -z --others --exclude-standard` writes

The external contract #801 reads in `beeverforge/orchestrator/machine.py`
(`_untracked_root_names`): the raw stdout of

    git ls-files -z --others --exclude-standard

run at the root of a repository with one commit and a clean tree, after these three untracked
files were added: `x-1.0-py3-none-any.whl` (a root wheel), `a name.tar.gz` (a root name with a
space) and `pkg/nested.py` (a nested file). Git writes each name verbatim, sorted, each one
followed by a NUL byte, with no newline anywhere.

The file was written by hand in that format, not captured: the agent that wrote it could not run
git, so no git version was recorded with it. Instead, it is checked against the git the suite
runs on every run:
`tests/test_a_pass_leaves_out_downloaded_binaries.py::test_the_recorded_sample_is_what_git_writes`
makes those three files in a fresh copy of the test bed's repository, runs the command above
there, and asserts the bytes equal this file. A git whose output differs fails that test.
