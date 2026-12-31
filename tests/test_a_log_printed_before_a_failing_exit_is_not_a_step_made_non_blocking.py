"""A log printed on the way out of a failing step is not a step the change makes non-blocking.

THE DEFECT. A change rewrote the wait of a pull-request pipeline as
`if ! bash scripts/wait-ready.sh …; then docker logs app-backend || true; exit 1; fi`: the log is
printed and the step fails. The reading counted every added line holding `|| true`, so the change
was held for a person four times for a step it never made soft (`policy/loosened.py`).

ONE LINE IS NOT COUNTED, AND ONLY THIS ONE: a command told to go on, followed at once by a failing
exit that ends the step. Every other softness a change writes is named as it was, also on a line
the change only moves: what the file had before excuses nothing.
"""

from __future__ import annotations

import pytest

from beeverforge.policy import loosened

PIPELINE = "infra/pipelines/pr-integration.yml"
WAITS = "          if ! bash scripts/wait-ready.sh http://127.0.0.1:8000 60; then {}; fi"
OLD_LOOP = ["          for i in $(seq 1 60); do",
            "            if curl -fsS http://127.0.0.1:8000/health | grep -q ok; then break; fi",
            '            if [ "$i" = 60 ]; then docker logs app-backend || true; exit 1; fi',
            "            sleep 1",
            "          done"]


def _said(removed: list[str], added: list[str], path: str = PIPELINE) -> list[str]:
    lines = "".join(f"-{x}\n" for x in removed) + "".join(f"+{x}\n" for x in added)
    return loosened.said(f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n"
                         f"@@ -1,{len(removed)} +1,{len(added)} @@\n{lines}")


@pytest.mark.parametrize(("name", "removed", "added"), [
    ("the wait rewritten, as it was seen", OLD_LOOP,
     [WAITS.format("docker logs app-backend || true; exit 1")]),
    ("the same line in a file that had none", [],
     [WAITS.format("docker logs app-backend || true; exit 1")]),
    ("on a line of its own", [], ["          docker logs app-backend || true; exit 1"]),
    ("in a group of commands", [], ["          { docker logs app-backend || true; exit 1; }"]),
    ("in a loop", [], ["    for c in app db; do docker logs $c || true; exit 1; done"]),
    ("the other way to write it, and another code", [],
     ["          docker logs app-backend || :; exit 2"]),
    ("after a substitution that is closed", [],
     ["          docker logs $(cat name.txt) || true; exit 1"]),
    ("with the last code a shell keeps", [], ["          docker logs app-backend || true; exit 255"]),
])
def test_a_command_told_to_go_on_before_a_failing_exit_is_not_named(name, removed, added):
    assert _said(removed, added) == [], name


@pytest.mark.parametrize(("name", "removed", "added"), [
    # what was named before any of this
    ("a check told to go on", ["          pytest -q"], ["          pytest -q || true"]),
    ("a check told to end well", ["    - run: ruff check ."], ["    - run: ruff check . || exit 0"]),
    ("a step's own switch, Azure", [], ["        continueOnError: true"]),
    ("a step's own switch, GitHub", [], ["        continue-on-error: true"]),
    ("a step's own switch, GitLab", [], ["  allow_failure: true"]),
    ("a script that stops ending on an error", [], ["          set +e"]),
    # what the file had before excuses nothing
    ("a softened line only moved in", ["          docker logs app-backend || true"],
     ["            docker logs app-backend || true"]),
    ("the failing exit taken away, the softness kept",
     ['          if [ "$i" = 60 ]; then docker logs app-backend || true; exit 1; fi'],
     ['          if [ "$i" = 60 ]; then docker logs app-backend || true; fi']),
    ("a failing exit further along the line taken away",
     ['    if ! curl -f $URL; then docker logs app || true; echo "not ready"; exit 1; fi'],
     ["    if ! curl -f $URL; then docker logs app || true; fi"]),
    ("the failing exit on the line after it taken away",
     ["    pytest -q || true", "    exit 1"], ["    pytest -q || true"]),
    ("told to end the step well where it was told to go on",
     ["    make build || true"], ["    make build || exit 0"]),
    # the exit does not end the step
    ("a failing exit that only ends a subshell", [], ["          (pytest -q || true; exit 1)"]),
    ("a failing exit inside a substitution", [], ["          seen=$(pytest -q || true; exit 1)"]),
    ("a failing exit inside a quoted script", [],
     ['          bash -c "pytest -q || true; exit 1" > out.log'],),
    ("a failing exit that ends one side of a pipe", [],
     ["          docker logs app || true; exit 1 | tee out.log"]),
    ("a failing exit sent to the background", [], ["          docker logs app || true; exit 1 &"]),
    ("a failing return, which ends a function and not the step", [],
     ["          run() { pytest -q || true; return 1; }"]),
    ("an exit that ends well", [], ["          pytest -q || true; exit 0"]),
    ("an exit with a code the line does not show", [], ["          pytest -q || true; exit $rc"]),
    ("an exit with a code a shell wraps to a green end", [],
     ["          pytest -q || true; exit 256"]),
    ("an exit with a longer code that wraps the same way", [],
     ["          pytest -q || true; exit 1024"]),
    # the exit is not what comes next, or something comes after it
    ("a failing exit that is not the next command", [],
     ["          pytest -q || true; echo done; exit 1"]),
    ("a failing exit only when something else holds", [],
     ["          pytest -q || true; [ -f stop ] && exit 1"]),
    ("a failing exit with a softness of its own after it", [],
     ["          if [ -f go ]; then pytest -q || true; exit 1; fi || true"]),
    ("a command after the block the exit is in", [],
     ["          if [ -f go ]; then docker logs app || true; exit 1; fi; pytest -q || true"]),
    # the softness is not of a command told to go on, or not the only one
    ("told to end the step well before a failing exit", [],
     ["          docker logs app || exit 0; exit 1"]),
    ("a step's own switch on the same line", [],
     ["          set +e; docker logs app || true; exit 1"]),
    ("two commands told to go on, read strictly", [],
     ["          docker logs app || true; docker logs db || true; exit 1"]),
    # the line does not show what it is part of
    ("a line that carries on the one before it", ["          pytest -q"],
     ["          pytest -q \\", "            || true; exit 1"]),
])
def test_every_other_softness_a_change_writes_is_named(name, removed, added):
    [one] = _said(removed, added)
    assert one.startswith(f"`{PIPELINE}`: a step was made non-blocking ("), name


def test_the_line_named_is_the_one_that_softens():
    said = _said([], ["          docker logs app || true; exit 1", "          mypy src || true"])
    assert said == [f"`{PIPELINE}`: a step was made non-blocking (`mypy src || true`)"]


def test_a_pass_is_read_the_same_way():
    """`policy/a_pass.py` reads a correction pass's own difference with the same function."""
    from beeverforge.policy import a_pass

    path = "scripts/ci-checks.sh"
    diff = (f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -1,1 +1,2 @@\n"
            "+docker logs app || true; exit 1\n+pytest -q || true\n")
    named = [s for s in a_pass._checks(diff) if "non-blocking" in s]
    assert named == [f"`{path}`: a step was made non-blocking (`pytest -q || true`)"]
