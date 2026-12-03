"""Every bash step of every workflow is a script bash can read (#889), proven by breaking it.

Run:  .venv/bin/python tools/mutate.py tools/mutations/889_every_workflow_step_is_a_script_bash_can_read.py

The nightly release's steps that write a failure in the tracking issue could not be parsed: the
default of a `${…:-…}` held an apostrophe. Each row puts one back, or blinds the check.
"""

TEST = "tests/test_every_workflow_step_is_a_script_bash_can_read.py"
WORKFLOW = ".github/workflows/nightly-release.yml"

MUTATIONS = [
    ("THE DEFECT: the version job's failure is not written in the tracking issue", WORKFLOW,
     '              echo "${STOPPED:-The log of the run says where.}"\n'
     '              echo\n'
     '              echo "$RUN"\n'
     '            } > "$RUNNER_TEMP/comment.md"\n'
     '          fi\n'
     '          gh issue comment "$ISSUE"',
     '              echo "${STOPPED:-The run\'s log says where.}"\n'
     '              echo\n'
     '              echo "$RUN"\n'
     '            } > "$RUNNER_TEMP/comment.md"\n'
     '          fi\n'
     '          gh issue comment "$ISSUE"'),

    ("the tag job's failure is not written in the tracking issue", WORKFLOW,
     "The tag could not be pushed: the log of the run says why.",
     "The tag could not be pushed: the run's log says why."),

    ("the check reads nothing: every script is called readable", TEST,
     "    return done.stderr.strip() if done.returncode else \"\"\n",
     "    return \"\"\n"),

    ("the check reads no step", TEST,
     "                if \"run\" not in step:\n",
     "                if True:\n"),
]
