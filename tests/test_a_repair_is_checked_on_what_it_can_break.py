"""#1124, parts b and c — a repair is checked on few tests, and the whole suite says the last word.

WHAT HAPPENED. A repair took about two minutes and every one was followed by the whole suite, half
an hour of it, so a repair that missed cost as much to learn of as one that did not.

The project, its git, its pytest and the box are real; the agent is a script of edits. What ran is
read from the box: every command whose pytest the project declared, in order.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from beeverforge.adapters.sandbox.worktree import WorktreeSandbox
from beeverforge.contracts import (
    AcceptanceCriterion,
    AgentRunResult,
    JobState,
    Manifest,
    Ticket,
    ValidationResult,
)
from beeverforge.observability import InMemoryEventSink
from beeverforge.orchestrator import machine
from beeverforge.orchestrator.machine import _failing_gates_said
from beeverforge.orchestrator.scoped_gate import scoped
from tests.test_walking_skeleton import (
    FakeForge,
    FakeTracker,
    _git,
    _runner,
    repo,  # noqa: F401 — the fixture `shop` is built on
)

# each compares a red gate with the base, in a checkout two workers would share (tests/conftest.py)
pytestmark = pytest.mark.usefixtures("a_temp_directory_of_its_own")

TICKET = Ticket(id="#1", title="add prices", objective="add prices", repo="o/app",
                acceptance_criteria=[AcceptanceCriterion(text="a price is right")])
#: With no bytecode kept: two edits of one length in one second would run the first of them twice.
GATE = f"{sys.executable} -B -m pytest -q -p no:cacheprovider -p no:randomly"
#: `pricing` and `stock` each have a test, and `test_far.py` reaches `stock` by no name the map sees.
SHOP = {
    "shop/__init__.py": "", "shop/pricing.py": "TOTAL = 1\n", "shop/stock.py": "LEFT = 1\n",
    "tests/test_pricing.py": "from shop import pricing\n\ndef test_total():\n"
                             "    assert pricing.TOTAL == 1\n",
    "tests/test_stock.py": "from shop import stock\n\ndef test_left():\n    assert stock.LEFT > 0\n",
    "tests/test_far.py": "import importlib\n\ndef test_far():\n"
                         "    assert importlib.import_module('shop' + '.stock').LEFT == 1\n",
    "conftest.py": "",
}


@pytest.fixture
def shop(repo):  # noqa: F811 — pytest's fixture name
    for name, text in SHOP.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
    _git(["add", "-A"], repo)
    _git(["commit", "-qm", "a shop"], repo)
    _git(["push", "-q", "origin", "main"], repo)
    return repo


class _Agent:
    """Writes what `first` says, then, on each repair, the next of `repairs`."""

    def __init__(self, first: dict[str, str], *repairs: dict[str, str]) -> None:
        self.first, self.repairs, self.handed = first, list(repairs), []

    def _write(self, workspace, files: dict[str, str]) -> AgentRunResult:
        for name, text in files.items():
            (Path(workspace.path) / name).write_text(text)
        return AgentRunResult(ok=True)

    def execute(self, *, sandbox, workspace, context):
        return self._write(workspace, self.first)

    def repair(self, *, sandbox, workspace, context, failure_log):
        self.handed.append(failure_log)
        return self._write(workspace, self.repairs.pop(0) if self.repairs else {})


class _Watched(WorktreeSandbox):
    """The real box, and what each of its gate commands was asked to run: "whole" or the tests."""

    gate = GATE
    breaks = False  # whether a command for few tests is one the box cannot run
    no_base = 0     # how many times the base cannot be checked out

    def run(self, *, workspace, command, timeout=None, **kw):
        if "worktree add" in command and self.no_base:
            self.no_base -= 1
            return 128, "fatal: invalid reference"
        if command.startswith(self.gate) and "git " not in command:
            rest = command[len(self.gate):].split()
            self.ran.append(sorted(w for w in rest if not w.startswith("-")) or "whole")
            if self.breaks and self.ran[-1] != "whole":
                raise TimeoutError("the box did not answer")
        return super().run(workspace=workspace, command=command, timeout=timeout, **kw)


def _job(shop: Path, tmp_path: Path, agent, gates=None, **manifest):
    box = _Watched(root=tmp_path / "wt")
    box.ran = []
    forge, sink = FakeForge(), InMemoryEventSink()
    result = _runner(shop, FakeTracker(TICKET),
                     Manifest(validate=gates or {"test": GATE}, **manifest), tmp_path,
                     agent=agent, sandbox=box, forge=forge, events=sink).run("#1")
    return result, box.ran, forge, sink


def _said(sink) -> list[str]:
    """What the journal says of the project's own gates (the box adds an advisory one)."""
    return [e.message for e in sink.events
            if e.kind == "validation" and e.message.startswith(("done:", "test:"))]


def _pricing(total: int) -> dict[str, str]:
    """A change that is right for 1. It is a change even then: the base has no such comment."""
    return {"shop/pricing.py": f"TOTAL = {total}  # in cents\n"}


def test_a_repair_runs_the_failed_tests_and_those_of_what_it_changed(shop, tmp_path):
    """The first repair misses and touches `stock`; the second mends. The suite runs whole when the
    work is first judged, and once more at the end."""
    agent = _Agent(_pricing(7), {**_pricing(8), "shop/stock.py": "LEFT = 1  # counted\n"},
                   _pricing(1))

    result, ran, forge, sink = _job(shop, tmp_path, agent)

    assert result.state is JobState.PR_OPEN, result.note
    assert ran == ["whole",
                   ["tests/test_pricing.py", "tests/test_stock.py"],
                   ["tests/test_pricing.py", "tests/test_stock.py"],
                   "whole"]
    assert "assert 7 == 1" in agent.handed[0]
    assert "assert 8 == 1" in agent.handed[1] and "on 2 of its tests" in agent.handed[1]
    assert not any(v.ran_only for v in result.validations), "the verdict is the whole gate's"
    assert _said(sink) == ["test: FAIL", "test: FAIL · only the tests the repair can have changed",
                           "test: PASS · only the tests the repair can have changed", "test: PASS"]


def test_a_failed_test_is_run_by_its_name_when_its_file_is_not_chosen(shop, tmp_path):
    """`test_far` is named by the gate; the repair touches a file it is not mapped to."""
    agent = _Agent({"shop/stock.py": "LEFT = 2\n"}, _pricing(1) | {"shop/stock.py": "LEFT = 1\n"})

    result, ran, _, _ = _job(shop, tmp_path, agent)

    assert result.state is JobState.PR_OPEN, result.note
    assert ran == ["whole", ["tests/test_far.py::test_far", "tests/test_pricing.py",
                             "tests/test_stock.py"], "whole"]


def test_a_scoped_pass_that_the_whole_suite_refuses_goes_back_to_repair(shop, tmp_path):
    """The repair breaks a test the map does not know about. No pull request on the scoped pass."""
    agent = _Agent(_pricing(7),
                   {**_pricing(1), "shop/stock.py": "LEFT = 2\n"},  # breaks test_far, unseen
                   {"shop/stock.py": "LEFT = 1\n"})

    result, ran, _, _ = _job(shop, tmp_path, agent)

    assert result.state is JobState.PR_OPEN, result.note
    assert ran == ["whole", ["tests/test_pricing.py", "tests/test_stock.py"], "whole",
                   ["tests/test_far.py::test_far", "tests/test_stock.py"], "whole"]
    assert "test_far" in agent.handed[1] and "assert 2 == 1" in agent.handed[1]


def test_a_red_the_whole_suite_never_saw_is_settled_by_the_whole_suite(shop, tmp_path):
    """The change brings `test_order`, which passes in the suite and fails when run without the
    tests before it. Taken at its word, it would spend every repair and park a card with nothing
    wrong in it. The base has no such test, so the comparison with it says nothing."""
    agent = _Agent({
        **_pricing(7),
        "tests/test_first.py": "import shop\n\ndef test_first():\n    shop.READY = True\n",
        "tests/test_order.py": "import shop\nfrom shop import pricing\n\ndef test_order():\n"
                               "    assert shop.READY and pricing\n"}, _pricing(1))

    result, ran, _, _ = _job(shop, tmp_path, agent)

    assert result.state is JobState.PR_OPEN and result.repair_attempts == 1, result.note
    assert ran == ["whole", ["tests/test_order.py", "tests/test_pricing.py"], "whole"]


def test_what_a_scoped_check_found_is_run_again_at_the_next_one(shop, tmp_path):
    """The first repair leaves `test_total` red and breaks `test_left`; the second mends one."""
    agent = _Agent(_pricing(7), {**_pricing(8), "shop/stock.py": "LEFT = 0\n"},
                   {"shop/stock.py": "LEFT = 0 \n"},
                   {**_pricing(1), "shop/stock.py": "LEFT = 1  # counted\n"})

    result, ran, _, _ = _job(shop, tmp_path, agent)

    assert result.state is JobState.PR_OPEN and result.repair_attempts == 3, result.note
    assert ran == ["whole", *[["tests/test_pricing.py", "tests/test_stock.py"]] * 3, "whole"]


def test_no_pull_request_opens_on_a_scoped_pass_alone(shop, tmp_path):
    """The same, with no repair left when the whole suite says no."""
    agent = _Agent(_pricing(7), {**_pricing(1), "shop/stock.py": "LEFT = 2\n"})

    result, ran, forge, _ = _job(shop, tmp_path, agent, repair_max_attempts=1)

    assert ran[-1] == "whole"
    assert result.state is JobState.ON_HOLD and not result.pr_url
    assert "test_far" in result.note


def test_the_park_note_keeps_the_failed_test_when_pytest_prints_multiline_explanations():
    """pytest trusts CI and puts the whole assertion explanation in its short summary; the long
    `where` lines no longer push the FAILED line out of the note's tail."""
    where = " +  where 2 = <module 'shop.stock' from '/tmp/" + "x" * 120 + "/shop/stock.py'>.LEFT"
    output = "\n".join([
        "=========================== short test summary info ============================",
        "FAILED tests/test_far.py::test_far - AssertionError: assert 2 == 1",
        where, where,
        " +      where <function import_module at 0x792c5cd1da80> = importlib.import_module",
        "1 failed, 2 passed in 0.03s",
    ])

    said = _failing_gates_said([ValidationResult(
        name="test", command="pytest -q", exit_code=1, passed=False, output_tail=output)])

    assert "FAILED tests/test_far.py::test_far" in said, said
    assert "1 failed, 2 passed in 0.03s" in said, said
    lines = said.splitlines()
    tail = [line[4:] for line in lines[lines.index("    $ pytest -q") + 1:]]
    assert len(tail) == 5 and all(len(line) <= 160 for line in tail), said
    assert sum(len(line) + 1 for line in tail) <= 400, said


@pytest.mark.parametrize("also", [
    {"README.md": "prices\n"}, {"conftest.py": "# changed\n"}, {"shop/new.py": "A = 1\n"}])
def test_a_repair_that_changes_a_file_the_map_cannot_place_runs_everything(shop, tmp_path, also):
    agent = _Agent(_pricing(7), {**_pricing(1), **also})

    result, ran, _, _ = _job(shop, tmp_path, agent)

    assert result.state is JobState.PR_OPEN, result.note
    assert ran == ["whole", "whole"]


def test_the_first_files_of_the_change_do_not_decide_it(shop, tmp_path):
    """Only what changed since the whole run counts: that run judged the rest of the change."""
    agent = _Agent({**_pricing(7), "README.md": "prices\n"}, _pricing(1))

    _, ran, _, _ = _job(shop, tmp_path, agent)

    assert ran == ["whole", ["tests/test_pricing.py"], "whole"]


def test_a_gate_that_runs_no_pytest_is_run_whole_as_before(shop, tmp_path):
    """Any language: `npm test`, `make test`, a script."""
    agent = _Agent(_pricing(7), _pricing(1))
    _Watched.gate, declared = "grep -q 'TOTAL = 1'", _Watched.gate
    try:
        result, ran, _, sink = _job(shop, tmp_path, agent,
                                    gates={"test": "grep -q 'TOTAL = 1' shop/pricing.py"})
    finally:
        _Watched.gate = declared

    assert result.state is JobState.PR_OPEN, result.note
    assert ran == [["shop/pricing.py"]] * 2, "one run for the change, and one for its repair"
    assert _said(sink) == ["test: FAIL", "test: PASS"]


def test_a_gate_that_cannot_be_narrowed_is_run_whole_and_once(shop, tmp_path):
    result, ran, _, _ = _job(shop, tmp_path, _Agent(_pricing(7), _pricing(1)),
                             gates={"test": f"{GATE} && true"})

    assert result.state is JobState.PR_OPEN, result.note
    assert ran == [["&&", "true"]] * 2, "one run for the change, and one for its repair"


def test_the_other_red_gate_is_checked_before_the_whole_suite_is_paid_for(shop, tmp_path):
    """Two red gates: the repair mends the tests and not the other one."""
    agent = _Agent({**_pricing(7), "todo.txt": "x"}, _pricing(1), {"todo.txt": ""})

    result, ran, _, sink = _job(shop, tmp_path, agent,
                                gates={"done": "test ! -s todo.txt", "test": GATE})

    assert result.state is JobState.PR_OPEN, result.note
    assert _said(sink)[:4] == ["done: FAIL", "test: FAIL", "done: FAIL",
                        "test: PASS · only the tests the repair can have changed"]
    assert ran.count("whole") == 2


def test_a_gate_that_stayed_green_waits_for_the_whole_run(shop, tmp_path):
    result, _, _, sink = _job(shop, tmp_path, _Agent(_pricing(7), _pricing(1)),
                              gates={"done": "true", "test": GATE})

    assert result.state is JobState.PR_OPEN, result.note
    assert _said(sink) == ["done: PASS", "test: FAIL",
                           "test: PASS · only the tests the repair can have changed",
                           "done: PASS", "test: PASS"]


def test_a_park_after_a_scoped_check_says_what_was_run(shop, tmp_path):
    agent = _Agent(_pricing(7), _pricing(8))

    result, ran, _, sink = _job(shop, tmp_path, agent, repair_max_attempts=1)

    assert ran == ["whole", ["tests/test_pricing.py"]], "a red on its own tests needs no more"
    assert result.state is JobState.ON_HOLD
    assert "`test` exited 1, 1 failing test:\n\n" in result.note, result.note
    assert ", on " not in result.note, result.note
    assert result.validations[0].ran_only == ["tests/test_pricing.py"]
    assert "only the tests the repair can have changed" in _said(sink)[-1]


def test_a_job_gives_a_repair_five_tries_unless_the_project_says_otherwise(shop, tmp_path):
    wrong = [_pricing(n) for n in range(10, 30)]
    by_default, _, _, _ = _job(shop, tmp_path, _Agent(_pricing(7), *wrong))

    assert by_default.repair_attempts == 5
    assert Manifest(repair_max_attempts=0).repair_max_attempts == 0
    assert Manifest(repair_max_attempts=2).repair_max_attempts == 2
    for refused in (-1, 11):
        with pytest.raises(ValueError):
            Manifest(repair_max_attempts=refused)


def test_the_cost_ceiling_still_ends_the_repairs(shop, tmp_path):
    agent = _Agent(_pricing(7), *[_pricing(n) for n in range(10, 30)])
    write = agent._write
    agent._write = lambda *a: write(*a).model_copy(update={"cost_usd": 1.0})

    result, _, _, _ = _job(shop, tmp_path, agent, max_cost_usd=3.0)

    assert result.state is JobState.ON_HOLD and len(agent.handed) == 3, result.note
    assert "cost ceiling" in result.note


@pytest.fixture
def red_base(shop):
    (shop / "tests/test_old.py").write_text("def test_old():\n    assert 0\n")
    _git(["add", "-A"], shop)
    _git(["commit", "-qm", "red on the base"], shop)
    _git(["push", "-q", "origin", "main"], shop)
    return shop


def test_what_the_base_fails_too_is_known_late_and_still_settled_by_the_whole_suite(
        red_base, tmp_path, monkeypatch):
    """The base could not be read when the change was judged, and could after its repair: all that
    is red then is the base's. The pull request still waits for the whole suite."""
    monkeypatch.setattr(_Watched, "no_base", 1)

    result, ran, _, _ = _job(red_base, tmp_path, _Agent(_pricing(7), _pricing(1)))

    assert result.state is JobState.PR_OPEN, result.note
    assert ["tests/test_old.py::test_old", "tests/test_pricing.py"] in ran, ran
    assert ran.count("whole") == 2, ran


def test_what_the_base_fails_too_is_settled_by_the_whole_suite(red_base, tmp_path):
    """A test red on the base is left out of the scoped check, and the whole run still decides."""
    result, ran, _, _ = _job(red_base, tmp_path, _Agent(_pricing(7), _pricing(1)))

    assert result.state is JobState.PR_OPEN, result.note
    assert [r for r in ran if r != ["tests/test_old.py::test_old"]
            and r != ["tests/test_old.py::test_old", "tests/test_pricing.py::test_total"]] == [
        "whole", ["tests/test_pricing.py"], "whole"]
    assert result.base_red == ["tests/test_old.py::test_old"]


def test_a_scoped_check_the_box_cannot_run_is_settled_by_the_whole_suite(
        shop, tmp_path, monkeypatch):
    monkeypatch.setattr(_Watched, "breaks", True)

    result, ran, _, _ = _job(shop, tmp_path, _Agent(_pricing(7), _pricing(1)))

    assert result.state is JobState.PR_OPEN, result.note
    assert ran == ["whole", ["tests/test_pricing.py"], "whole"]


def test_a_map_that_cannot_be_read_runs_everything(shop, tmp_path, monkeypatch):
    def broken(*_):
        raise OSError("the tree is gone")
    monkeypatch.setattr(machine, "tests_covering", broken)

    result, ran, _, _ = _job(shop, tmp_path, _Agent(_pricing(7), _pricing(1)))

    assert result.state is JobState.PR_OPEN and ran == ["whole", "whole"]


# ═══ the command ════════════════════════════════════════════════════════════════════════════════

@pytest.fixture
def tree(tmp_path):
    for name in ("tests/test_a.py", "tests/unit/test_b.py", "api/tests/test_c.py"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("")
    return tmp_path


def _for(tree: Path, command: str, **kw) -> str | None:
    made = scoped(command, **{"root": tree, "failed": [("tests/test_a.py", "test_x[1 - 2]")],
                              "covering": ["tests/unit/test_b.py", "api/tests/test_c.py"], **kw})
    return made and made.command


@pytest.mark.parametrize("gate, becomes", [
    ("pytest -q -n 1", "pytest -q -n 1 api/tests/test_c.py tests/test_a.py::test_x "
                       "tests/unit/test_b.py"),
    ("ruff check . && .venv/bin/python -m pytest -xvs tests -m 'not slow'",
     "ruff check . && .venv/bin/python -m pytest -xvs -m 'not slow' tests/test_a.py::test_x "
     "tests/unit/test_b.py"),
    ("pytest tests/unit --maxfail=3 -p no:cacheprovider",
     "pytest --maxfail=3 -p no:cacheprovider tests/test_a.py::test_x tests/unit/test_b.py"),
    ("pytest --cov src --cov-fail-under=80 --cov-report term -q tests/unit/",
     "pytest -q tests/test_a.py::test_x tests/unit/test_b.py"),
    (".venv/bin/pytest -q tests \\\n  -n 2",
     ".venv/bin/pytest -q -n 2 tests/test_a.py::test_x tests/unit/test_b.py")])
def test_the_gates_own_options_are_kept_and_its_paths_bound_the_tests(tree, gate, becomes):
    assert _for(tree, gate) == becomes


def test_a_gate_that_runs_in_a_folder_is_given_that_folders_tests(tree):
    got = _for(tree, "cd api && pytest -q", failed=[("tests/test_c.py", "test_y")])

    assert got == "cd api && pytest -q tests/test_c.py"


def test_a_config_in_a_parent_of_the_gates_folder_bounds_the_tests(tmp_path):
    """`cd packages/api` still reads the config at `packages/`, as pytest does."""
    for name in ("packages/pytest.ini", "packages/api/tests/test_a.py",
                 "packages/api/other/test_b.py"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("[pytest]\ntestpaths = tests\n" if name.endswith(".ini") else "")

    made = scoped("cd packages/api && pytest -q", root=tmp_path, failed=[],
                  covering=["packages/api/tests/test_a.py", "packages/api/other/test_b.py"])

    assert made is not None and made.command == "cd packages/api && pytest -q tests/test_a.py"


def test_a_config_that_is_not_a_plain_file_has_no_scoped_form(tree, tmp_path):
    (tmp_path / "elsewhere").mkdir()
    real = tmp_path / "elsewhere" / "pytest.ini"
    real.write_text("[pytest]\ntestpaths = tests\n")
    (tree / "pytest.ini").symlink_to(real)

    assert _for(tree, "pytest -q") is None


@pytest.mark.parametrize("gate", [
    "make test", "npm test", "pytest -q && npm test", "pytest -q | tee out", "pytest -q; true",
    "bash -c 'cd api && pytest -q'", "pytest -q $EXTRA", "pytest -q `cat paths`", "pytest tests/*",
    "pytest --unknown tests", "pytest tests/test_a.py::test_x", "cd /srv && pytest -q",
    "pytest -q 'tests", "pytest -q && pytest -q api",
    '"$HOME"/bin/pytest -q tests', "uv run --with pytest pytest -q"])
def test_a_command_that_cannot_be_rewritten_word_by_word_has_no_scoped_form(tree, gate):
    assert _for(tree, gate) is None


@pytest.mark.parametrize("name, text", [
    ("pyproject.toml", '[tool.pytest.ini_options]\ntestpaths = ["tests"]\n'),
    ("pyproject.toml", '[tool.pytest.ini_options]\ntestpaths = "tests other"\n'),
    ("pytest.toml", '[pytest]\ntestpaths = ["tests"]\n'),
    ("pytest.ini", "[pytest]\ntestpaths = tests\n"), ("tox.ini", "[pytest]\ntestpaths =\n  tests\n"),
    ("setup.cfg", "[tool:pytest]\ntestpaths = tests\n")])
def test_a_test_outside_the_projects_test_paths_is_no_part_of_the_gate(tree, name, text):
    """It may need a service the box has not, and its red would be nobody's to repair."""
    (tree / name).write_text(text)

    assert _for(tree, "pytest -q") == "pytest -q tests/test_a.py::test_x tests/unit/test_b.py"
    assert _for(tree, "pytest -q api") == "pytest -q api/tests/test_c.py tests/test_a.py::test_x"


@pytest.mark.parametrize("name, text", [
    ("pyproject.toml", "[tool.pytest.ini_options]\ntestpaths = [\n"),
    ("pytest.ini", "testpaths = tests\n"),
    ("pytest.ini", "[pytest]\ntestpaths = tests/*\n")])
def test_test_paths_that_cannot_be_read_leave_no_scoped_form(tree, name, text):
    (tree / name).write_text(text)

    assert _for(tree, "pytest -q") is None


def test_the_coverage_a_project_asks_of_every_run_is_not_asked_of_a_few_tests(tree):
    (tree / "pytest.ini").write_text("[pytest]\naddopts = --cov=src --cov-fail-under=80\n")

    assert _for(tree, "pytest -q", covering=[]) == "pytest -q --no-cov tests/test_a.py::test_x"


def test_a_test_that_is_gone_and_one_the_base_fails_are_left_out(tree):
    got = _for(tree, "pytest -q", covering=[], not_owed=[("tests/test_a.py", "test_old")],
               failed=[("tests/test_a.py", "test_x"), ("tests/test_a.py", "test_old"),
                       ("tests/test_gone.py", "test_x")])

    assert got == "pytest -q --deselect=tests/test_a.py::test_old tests/test_a.py::test_x"
    assert _for(tree, "pytest -q", covering=[], failed=[("tests/test_gone.py", "")]) is None


def test_a_command_too_long_for_one_process_has_no_scoped_form(tree):
    many = [f"tests/test_{'n' * 80}_{i}.py" for i in range(1200)]

    assert _for(tree, "pytest -q", covering=many) is None
