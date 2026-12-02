# git output samples

Recorded git output the suite parses, one section per file. Each sample is checked against the
git the suite runs, on every run.

## `ls-files-others-z.txt`: what `git ls-files -z --others --exclude-standard` writes (#801)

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

## `log-name-only-added-requirements.txt` (#490)

What git prints for the one command `beeverforge/product/retired.py` (`numbers_in_history`) runs
over a context repository:

```sh
git -C <context> log --format= --name-only --no-renames --diff-filter=A HEAD -- requirements
```

The history it was taken over, oldest first: `requirements/0001-old-portal.md` added (the bed's
served copy of `tests/fixtures/490-context`), then `requirements/0000-template.md`, then
`requirements/0003-export-the-list.md` and `requirements/README.md` in one commit, then
`0001-old-portal.md` removed. `_the_sampled_history` in
`tests/test_a_removed_requirements_number_stays_retired.py` builds exactly that.

Recorded from git itself, not written by hand: git 2.43.0 (Ubuntu 24.04's package
`1:2.43.0-1ubuntu7.4`, `/usr/bin/git`) produced it.
`test_the_recorded_sample_is_what_git_prints_for_the_command` runs the command above with the
suite's own git over that history and asserts its output equals this file byte for byte. It runs
on every test run, so the sample is re-checked against whichever git version the suite has, and a
git that prints another layout fails that test rather than the parser. With `--format=` and these
commits, git prints the names newest commit first, with no blank line between commits.

`test_the_recorded_git_log_is_read_as_the_requirements_ever_added` feeds this file to
`numbers_in_history` as git's output and expects `{1, 3}`: the template's 0000 and the README are
not requirement numbers.
