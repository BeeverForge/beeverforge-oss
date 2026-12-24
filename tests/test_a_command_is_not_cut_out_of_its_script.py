"""A command that reads what the lines above it set is written whole or asked about. Files are read and nothing of them is run."""

from __future__ import annotations

from pathlib import Path

import pytest

from beeverforge.onboarding.infer import OBSERVED, infer, to_manifest_dict

PIPELINE = """trigger: [main]
resources:
  repositories:
    - repository: ci
      type: git
      name: Acme/ci
extends:
  template: service.yml@ci
  parameters:
    solution: Acme.sln
"""
TEMPLATE = """parameters:
  - name: solution
    type: string
  - name: leaveOut
    type: string
    default: ''
steps:
  - bash: |
      set -euo pipefail
      filter=()
      if [ -n "${{ parameters.leaveOut }}" ]; then
        filter=(--filter "Category!=${{ parameters.leaveOut }}")
      fi
      dotnet test "${{ parameters.solution }}" --no-build --results-directory "$(Agent.TempDirectory)/t" "${filter[@]}"
    displayName: Test
    env:
      # built for a framework the agent lacks
      DOTNET_ROLL_FORWARD: Major
      FEED_AUTH: Password=$(System.AccessToken)
"""


def _write(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    return root


def _extends(tmp_path: Path, leave_out: str = ""):
    pipeline = PIPELINE + (f"    leaveOut: {leave_out}\n" if leave_out else "")
    repo = _write(tmp_path / "svc", {"azure-pipelines.yml": pipeline, "Acme.sln": "",
                                     "src/Acme.csproj": "<Project></Project>"})
    ci = _write(tmp_path / "ci", {"service.yml": TEMPLATE})
    return infer(repo, elsewhere=lambda name, ref: (ci, ""))


@pytest.mark.parametrize(("leave_out", "tail"), [("Slow", " --filter 'Category!=Slow'"), ("", "")])
def test_the_lines_above_are_followed_into_the_command(
        tmp_path, leave_out, tail):
    test = _extends(tmp_path, leave_out).fields["validate.test"]

    assert test.value == ('dotnet test "Acme.sln" '
                          f'--results-directory "/tmp/t"{tail}')
    assert test.confidence == OBSERVED
    assert "followed as written" in test.note and "`filter`" in test.note


def _script(tmp_path: Path, *lines: str):
    body = "".join(f"        {line}\n" for line in lines)
    workflow = f"on: [pull_request]\njobs:\n  t:\n    steps:\n    - run: |\n{body}"
    return infer(_write(tmp_path / "py", {".github/workflows/ci.yml": workflow,
                                          "pyproject.toml": "[tool.pytest.ini_options]\n",
                                          "tests/test_a.py": ""}))


@pytest.mark.parametrize(("lines", "command"), [
    (["out=reports", 'pytest --junitxml "$out"'], "pytest --junitxml reports"),
    (["args=(-q)", "args+=('-k' \"a b\")  # more", "pytest ${args[@]}"], None),
    (["args=(-q)", "args+=(-x)", "pytest ${args[*]}"], "pytest -q -x"),
    (['mode="fast"', "mark=all", 'if [[ "a" == "b" ]]; then', "  mark=none", "else",
      "  mark=unit", "fi", "pytest -m ${mark}"], "pytest -m unit"),
    (["n=", "pytest $n -q"], "pytest -q"),
    (["x=1", "echo '$x'", "pytest -k '$x'"], "pytest -k '$x'"),
    (["pytest $FROM_THE_ENVIRONMENT"], "pytest $FROM_THE_ENVIRONMENT"),
])
def test_a_variable_of_plain_words_is_written_into_the_command(tmp_path, lines, command):
    test = _script(tmp_path, *lines).fields["validate.test"]

    if command is None:  # an unquoted word with a space would be two
        assert not test.known
    else:
        assert test.value == command


@pytest.mark.parametrize("lines", [
    ["marks=$(./pick.sh)", "pytest -m $marks"],
    ["for marks in a b; do", "  pytest -m $marks", "done"],
    ["marks=a", 'if [ -n "$CI" ]; then', "  marks=b", "fi", "pytest -m $marks"],
    ["read marks", "pytest -m \"${marks}\""],
    ["export marks=a", "pytest -m $marks"],
    ["marks=a", "pytest -m ${marks:-b}"],
    ["marks=a", 'pytest --junitxml "$marks/out.xml"'],
    ["marks=a", 'if [ -n "" ]; then', "  pytest -m $marks", "fi"],
    ["marks=a; pytest -m $marks"],
    ["marks=$(./pick.sh)", "pytest \\", "  -m $marks"],
])
def test_anything_else_above_it_makes_the_field_a_question(tmp_path, lines):
    proposal = _script(tmp_path, *lines)

    test = proposal.fields["validate.test"]
    assert not test.known and test.value is None, test.value
    assert "`.github/workflows/ci.yml:" in test.note and "`marks`" in test.note
    assert test.note in proposal.questions
    assert "test" not in to_manifest_dict(proposal).get("validate", {})


def test_a_setup_line_that_cannot_be_written_is_asked_about_and_left_out(tmp_path):
    proposal = _script(tmp_path, "pip install -e .", "extra=$(cat extras)",
                       "pip install $extra", "pytest -q")

    assert proposal.fields["setup"].value == ["pip install -e ."]
    assert any("`extra`" in q and "`pip install $extra`" in q for q in proposal.questions)
