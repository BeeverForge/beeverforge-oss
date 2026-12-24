"""A command that reads what the lines above it set is written whole or asked about, and the `env:`
of its step goes with it. Files are read and nothing of them is run."""

from __future__ import annotations

from pathlib import Path

import pytest

from beeverforge import box_prove
from beeverforge.onboarding import script_lines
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
def test_the_lines_above_are_followed_and_the_steps_env_goes_with_the_command(
        tmp_path, leave_out, tail):
    test = _extends(tmp_path, leave_out).fields["validate.test"]

    assert test.value == ('DOTNET_ROLL_FORWARD=Major dotnet test "Acme.sln" '
                          f'--results-directory "/tmp/t"{tail}')
    assert test.confidence == OBSERVED
    assert "followed as written" in test.note and "`filter`" in test.note
    first = TEMPLATE.splitlines().index("      filter=()") + 1
    assert f"service.yml:{first}`" in test.note and f"service.yml:{first + 2}`" in test.note
    assert "`DOTNET_ROLL_FORWARD`" in test.note
    assert "will not have: `FEED_AUTH`" in test.note and "AccessToken" not in test.value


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


def test_a_setup_line_that_cannot_be_written_is_asked_about_with_no_test_beside_it(tmp_path):
    alone = _script(tmp_path / "alone", "extra=$(cat extras)", "pip install $extra")

    assert alone.fields["setup"].value is None
    assert any("`extra`" in q and "`pip install $extra`" in q for q in alone.questions)
    assert not any("nothing in this repository installs" in q for q in alone.questions)

    beside = _script(tmp_path / "beside", "pip install -e .", "extra=$(cat extras)",
                     "pip install $extra")

    assert beside.fields["setup"].value == ["pip install -e ."]
    assert any("`pip install $extra`" in q for q in beside.questions)


@pytest.mark.parametrize(("line", "shown"), [
    ("npm config set //registry/:_authToken abc123", "npm …"),
    ('curl -H "token: abc123" https://x/?a=1', "curl …"),
    ("export API_KEY=abc123", "export API_KEY=…"),
])
def test_a_line_that_may_hold_a_secret_is_shown_without_it(line, shown):
    assert script_lines.without_its_value(line) == shown


@pytest.mark.parametrize("command", [
    'FOO="a b" cargo test', "FOO='a b' cargo test", 'A=1 B="x \\" y" cargo test', "cargo test"])
def test_the_program_of_a_gate_is_found_past_a_quoted_variable(command):
    assert box_prove._head_of(command) == "cargo"


def test_the_literal_env_of_a_step_is_written_before_its_command(tmp_path):
    workflow = ("on: [pull_request]\njobs:\n  t:\n    steps:\n    - run: pytest -q\n"
                "      env:\n        MODE: two words\n        STRICT: true\n"
                "        API_TOKEN: abc\n        URL: ${{ secrets.URL }}\n")
    proposal = infer(_write(tmp_path / "py", {".github/workflows/ci.yml": workflow}))

    test = proposal.fields["validate.test"]

    assert test.value == "MODE='two words' STRICT=true pytest -q"
    assert "will not have: `API_TOKEN`, `URL`" in test.note
    assert to_manifest_dict(proposal)["validate"]["test"] == test.value
