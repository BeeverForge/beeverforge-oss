"""A command a pipeline already told to fail softly is not a step the change makes non-blocking.

THE DEFECT. A change rewrote the wait of a pull-request pipeline. Before and after, the step ended
in `docker logs app-backend || true; exit 1`: the log is printed on the way out and the step fails.
The reading counted every added line holding `|| true`, so the change was held for a person four
times for a step it never made soft (`policy/loosened.py`).

A check really told to fail softly is still named, each way a pipeline writes it.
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
    ("the wait rewritten around the same log line", OLD_LOOP,
     [WAITS.format("docker logs app-backend || true; exit 1")]),
    ("a log printed before a failing exit, in a file that had none", [],
     [WAITS.format("docker logs app-backend || true; exit 1")]),
    ("a line only moved in", ["          docker logs app-backend || true"],
     ["            docker logs app-backend || true"]),
    ("a step's script moved, softened as it was", ["  - script: docker logs app || true"],
     ["      - script: docker logs app || true"]),
    ("two logs, both there before", ["    docker logs app || exit 0", "    docker logs db || :"],
     ["    docker logs db || :; docker logs app || exit 0"]),
    ("a line moved in, its command holding a variable", ["    rm -rf ${OUT_DIR} || true"],
     ["      rm -rf ${OUT_DIR} || true"]),
    ("a list of commands moved in, softened as it was",
     ["    mkdir -p out && docker logs app > out/app.log || true"],
     ["        mkdir -p out && docker logs app > out/app.log || true"]),
    ("a log printed before a failing exit, in a group of commands", [],
     ["          { docker logs app-backend || true; exit 1; }"]),
])
def test_a_softness_the_change_does_not_add_is_not_named(name, removed, added):
    assert _said(removed, added) == [], name


@pytest.mark.parametrize(("name", "removed", "added"), [
    ("a check told to fail softly", ["          pytest -q"], ["          pytest -q || true"]),
    ("a check told to end well", ["    - run: ruff check ."], ["    - run: ruff check . || exit 0"]),
    ("a step's own switch, Azure", [], ["        continueOnError: true"]),
    ("a step's own switch, GitHub", [], ["        continue-on-error: true"]),
    ("a step's own switch, GitLab", [], ["  allow_failure: true"]),
    ("a script that stops ending on an error", [], ["          set +e"]),
    ("a softness on another command than the one removed",
     ["          docker logs app-backend || true"], ["          pytest -q || true"]),
    ("a second softness of a command softened once before",
     ["          docker logs app || true"],
     ["          docker logs app || true", "          docker logs app || true"]),
    ("a check softened beside a log that already was",
     ["          docker logs app || true"], ["          pytest -q || true; docker logs app || true"]),
    ("a failing exit that only ends a subshell", [],
     ["          (pytest -q || true; exit 1)"]),
    ("an exit that ends well", [], ["          pytest -q || true; exit 0"]),
    ("a failing return, which ends a function and not the step", [],
     ["          run() { pytest -q || true; return 1; }"]),
    ("a failing exit that is not the next command", [],
     ["          pytest -q || true; echo done; exit 1"]),
    ("the failing exit taken away, the softness kept",
     ['          if [ "$i" = 60 ]; then docker logs app-backend || true; exit 1; fi'],
     ['          if [ "$i" = 60 ]; then docker logs app-backend || true; fi']),
    ("the failing exit after a softened check taken away",
     ["          pytest -q || true; exit 1"], ["          pytest -q || true"]),
    ("another command that ends in the same variable",
     ["    rm -rf ${OUT_DIR} || true"], ["    npm test --prefix ${OUT_DIR} || true"]),
    ("another command that ends in the same substitution",
     ["    rm $(cat list.txt) || true"], ["    pytest $(cat list.txt) || true"]),
    ("another command that ends in the same quoted words",
     ['    echo "ready; done" || true'], ['    pytest -k "slow; done" || true']),
    ("a softness alone on a line that carries on another command",
     ["    rm -rf out \\", "      || true"], ["    pytest -q \\", "      || true"]),
    ("the last words of a line that carries on another command",
     ["    rm -rf out \\", "      --verbose || true"], ["    pytest -q \\", "      --verbose || true"]),
    ("an option under another command, in a text YAML folds",
     ["      rm -rf out", "      --verbose || true"], ["      pytest -q", "      --verbose || true"]),
    ("another list of commands that ends in the same one",
     ["    rm -rf out && pytest -q || true"], ["    make lint && pytest -q || true"]),
    ("another test of the shell that ends in the same words",
     ["    [[ -f a.txt || -f keep ]] || true"], ["    [[ -d build || -f keep ]] || true"]),
    ("another block of commands that closes the same way",
     ["    if [ -d out ]; then rm -rf out; fi || true"], ["    if [ -d src ]; then pytest -q; fi || true"]),
    ("another subshell that closes the same way",
     ["    ( rm -rf out", "    ) || true"], ["    ( pytest -q", "    ) || true"]),
    ("a failing exit that ends one side of a pipe", [],
     ["          docker logs app || true; exit 1 | tee out.log"]),
    ("a failing exit inside a substitution", [],
     ["          seen=$(pytest -q || true; exit 1)"]),
])
def test_a_softness_the_change_adds_is_named(name, removed, added):
    [one] = _said(removed, added)
    assert one.startswith(f"`{PIPELINE}`: a step was made non-blocking ("), name


def test_the_line_named_is_the_one_that_adds_it():
    said = _said(["          docker logs app || true"],
                 ["            docker logs app || true", "          mypy src || true"])
    assert said == [f"`{PIPELINE}`: a step was made non-blocking (`mypy src || true`)"]
