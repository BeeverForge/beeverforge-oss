"""A .NET test that already fails on the main line is not blamed on the card, as it is not for
pytest: the failing names are read from what `dotnet test` printed, those alone are run on the base,
and where they cannot be read the stop says why.

The outputs under `fixtures/dotnet/` are the tool's own, recorded (three test frameworks, SDK
10.0.403). The runs go through the real job runner and a real git worktree, with a `dotnet` that
prints what the tool prints for the tests it finds in the checkout it stands in.
"""

from __future__ import annotations

import stat
import subprocess
import sys
from pathlib import Path

import pytest
import test_walking_skeleton as spine

from beeverforge.adapters.sandbox.worktree import WorktreeSandbox
from beeverforge.box_prove import _failing_ids
from beeverforge.contracts import (
    AcceptanceCriterion,
    AgentRunResult,
    JobState,
    Manifest,
    RunResult,
    Ticket,
)
from beeverforge.contracts.run import FailingTests, ValidationResult
from beeverforge.orchestrator import base_red, dotnet_tests, gate_on_base
from beeverforge.orchestrator.machine import _failing_by_name, _gates_brief

RECORDED = Path(__file__).parent / "fixtures" / "dotnet"

ALL = ["Ledger.MTests.AccountTests.Adds_rows (1,2,4)", "Ledger.MTests.AccountTests.Adds_two",
       "Ledger.NTests.AccountTests.Adds_rows(1,2,4)", "Ledger.NTests.AccountTests.Adds_two",
       "Ledger.Tests.AccountTests+Nested.Waits",
       "Ledger.Tests.AccountTests.Adds_rows(a: 1, b: 2, sum: 4)",
       "Ledger.Tests.AccountTests.Adds_rows(a: 5, b: 5, sum: 11)",
       "Ledger.Tests.AccountTests.Calls_the_crm",
       'Ledger.Tests.AccountTests.Reads_a_text(text: "a b, c=(d)|e&f")']


def _recorded(name: str) -> str:
    return (RECORDED / f"{name}.txt").read_text()


# ── the names, from the tool's own words ────────────────────────────────────────────────────────

@pytest.mark.parametrize(("name", "tests"), [
    ("one_at_a_time", ALL),
    ("talking", ALL),
    ("three_at_once", [ALL[0], ALL[1], ALL[2], ALL[3], ALL[5], ALL[6]]),
    ("narrowed", [ALL[2], ALL[5], ALL[6]]),
    ("two_frameworks", ["Ledger.Tests.AccountTests.Calls_the_crm [net10.0]",
                        "Ledger.Tests.AccountTests.Calls_the_crm [net8.0]",
                        "Ledger.Tests.AccountTests.Only_on_eight [net8.0]"]),
])
def test_every_failing_test_is_named_with_its_class(name, tests):
    assert dotnet_tests.read(_recorded(name)) == FailingTests(names=tests)


@pytest.mark.parametrize(("name", "why"), [
    ("quiet", dotnet_tests.QUIET), ("crashed", dotnet_tests.STOPPED),
    ("two_at_once", dotnet_tests.STOPPED), ("does_not_compile", dotnet_tests.STOPPED)])
def test_an_output_that_does_not_name_them_all_names_none(name, why):
    """In `crashed`, seven failures are named and counted: the project that died is in neither."""
    assert dotnet_tests.read(_recorded(name)) == FailingTests(unread=why)


def _changed(*pairs: tuple[str, str], source="one_at_a_time") -> str:
    text = _recorded(source)
    for old, new in pairs:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    return text


@pytest.mark.parametrize(("text", "why"), [
    # the tool's own garble when two projects wrote at once, as recorded in `two_at_once`
    (_changed(("  Failed Adds_two [< 1 ms]\n", "  Failed   Failed Adds_two [< 1 ms]\n")),
     dotnet_tests.MIXED),
    (_changed(("  Failed Adds_two [< 1 ms]\n", "Failed Adds_two\n")), dotnet_tests.MIXED),
    (_changed(("   no\n", "   no\n  Failed Ledger.Tests.Fake [1 ms]\n")), dotnet_tests.MIXED),
    (_changed(("   no\n", "   no\nX.cs(1,1): error CS0103: no such name [/work/X.csproj]\n")),
     dotnet_tests.STOPPED),
    (_recorded("one_at_a_time").replace("Ledger.NTests.AccountTests.Adds_two()", "Ledger.Y.Z()"),
     dotnet_tests.CLASSLESS),
    (_recorded("one_at_a_time").replace(
        "1)    at Ledger.NTests.AccountTests.Adds_two()", "1)    at Ledger.Other.Adds_two()"),
     dotnet_tests.CLASSLESS),
    ("", dotnet_tests.STOPPED),
    (_recorded("one_at_a_time") + "Test run for /work/X.dll (.NETCoreApp,Version=v10.0)\n",
     dotnet_tests.STOPPED),
    (_changed(("- Ledger.MTests.dll (net10.0)", "- Ledger.NTests.dll (net10.0)")),
     dotnet_tests.STOPPED),
    ("Test run for /w/A.dll (.NETCoreApp,Version=v10.0)\n"
     "Passed!  - Failed:     0, Passed:     2, Skipped:     0, Total:     2, Duration: 9 ms - "
     "A.dll (net10.0)\nthe coverage is below the limit\n", dotnet_tests.NONE_FAILED),
])
def test_a_reading_that_might_be_partial_is_no_reading(text, why):
    assert dotnet_tests.read(text) == FailingTests(unread=why)


def test_a_suite_red_from_end_to_end_is_not_run_again_test_by_test(monkeypatch):
    monkeypatch.setattr(dotnet_tests, "_MOST", 8)

    assert dotnet_tests.read(_recorded("one_at_a_time")).unread == dotnet_tests.MANY


def test_one_name_that_fails_twice_is_two_failures():
    """Two projects may hold one class: red in one of them on the base excuses one, not both."""
    once = ("Test run for /w/{0}.dll (.NETCoreApp,Version=v10.0)\n  Failed Ledger.C.M [1 ms]\n"
            "Failed!  - Failed:     1, Passed:     0, Skipped:     0, Total:     1, "
            "Duration: 1 ms - {0}.dll (net10.0)\n")

    assert dotnet_tests.read(once.format("A") + once.format("B")).names == ["Ledger.C.M", "Ledger.C.M #2"]


def test_the_frameworks_of_one_project_are_told_apart_only_when_each_closes_its_own():
    swapped = _changed(("Failed:     2, Passed:     1", "Failed:     1, Passed:     2"),
                       ("Failed:     1, Passed:     1", "Failed:     2, Passed:     0"),
                       source="two_frameworks")

    assert dotnet_tests.read(swapped).unread == dotnet_tests.MIXED


@pytest.mark.parametrize(("command", "output", "is_one"), [
    ("dotnet test", "", True), ("bash db.sh && /opt/dotnet test -c Release", "", True),
    ("make test", _recorded("quiet"), True), ("make test", "FAILED tests/a.py::b", False),
    ("dotnet build", "error CS1002", False), ("mydotnet test", "", False)])
def test_a_gate_is_this_tools_by_its_command_or_by_what_it_printed(command, output, is_one):
    assert (dotnet_tests.of_a_gate(command, output) is not None) is is_one


# ── the gate's own command, narrowed ────────────────────────────────────────────────────────────

ONE = ["Ledger.B.C(x: 1)", "Ledger.B.C(x: 2)"]
F = "FullyQualifiedName=Ledger.B.C"


@pytest.mark.parametrize(("command", "asked"), [
    ("dotnet test", f"dotnet test --filter {F} -m:1"),
    ("bash scripts/db.sh >/dev/null && dotnet test --nologo",
     f"bash scripts/db.sh >/dev/null && dotnet test --filter {F} -m:1 --nologo"),
    ("cd src && TZ=UTC dotnet test L.sln -m:4", f"cd src && TZ=UTC dotnet test --filter {F} L.sln "
                                                "-m:4"),
    ("dotnet build && dotnet test --no-build 2>&1",
     f"dotnet build && dotnet test --filter {F} -m:1  2>&1"),
    ('dotnet test --filter "Category!=Slow" --no-restore',
     "dotnet test --filter '(Category!=Slow)&(FullyQualifiedName=Ledger.B.C)' -m:1  "),
    ("dotnet test --filter=Category!=Slow",
     "dotnet test --filter '(Category!=Slow)&(FullyQualifiedName=Ledger.B.C)' -m:1 "),
    ("dotnet test -- --filter x", f"dotnet test --filter {F} -m:1 -- --filter x"),
    ("export A=1; dotnet test", f"{{ export A=1; dotnet test --filter {F} -m:1\n}}"),
    ("dotnet test | tee log", ""), ("dotnet test || true", ""), ("(dotnet test)", ""),
    ("dotnet test --filter \"$WHICH\"", ""), ("dotnet test --filter", ""), ("make test", ""),
    ("echo dotnet test", ""),
])
def test_the_command_is_asked_for_those_tests_alone_or_not_at_all(command, asked):
    assert dotnet_tests.narrowed(command, ONE) == asked


def test_a_framework_s_mark_and_a_row_s_values_are_no_part_of_the_filter():
    assert dotnet_tests.narrowed("dotnet test", ["A.B+C.D(1) [net8.0]", "A.B+C.D(1) #2"]) == (
        "dotnet test --filter FullyQualifiedName=A.B+C.D -m:1")


@pytest.mark.parametrize(("criteria", "named"), [
    ("Calls_the_crm passes", True), ("the tests of `AccountTests` pass", True),
    ("Ledger.Tests is green", False), ("Calls_the_crm_twice passes", False), ("", False)])
def test_a_card_that_is_about_the_test_owes_it(criteria, named):
    assert dotnet_tests.is_named("Ledger.Tests.AccountTests.Calls_the_crm", criteria) is named


def test_a_brief_holds_the_lines_of_the_cards_failures_and_not_of_the_bases():
    text = _recorded("one_at_a_time")

    left = dotnet_tests.without(text, {ALL[1], ALL[7]})

    assert "Calls_the_crm" not in left and "crm.invalid" not in left
    assert "Ledger.MTests.AccountTests.Adds_two" not in left, "the bare name is the same test"
    assert "Ledger.NTests.AccountTests.Adds_two" in left, "and the other framework's is not"
    assert left.count("Failed!  - ") == 3 and left.endswith("\n")
    assert dotnet_tests.without(text, set()) == text
    tail = "$ dotnet test  (exit 1)\n     at {}() in x.cs:line 9\n   at System.Run()\n"
    for name, stays in (("Ledger.Tests.AccountTests.Nested.Waits", False), ("Ledger.B.C", True)):
        left = dotnet_tests.without(tail.format(name), {ALL[4]})
        assert ("System.Run" in left) is stays, "the end of a trace is its test's"
    assert dotnet_tests.without(_recorded("quiet"), {ALL[7]}).count("[FAIL]") == 4


# ── the job ─────────────────────────────────────────────────────────────────────────────────────

TOOL = '''#!{python}
import pathlib, re, sys
args = sys.argv[1:]
if args[:1] != ["test"]:
    sys.exit(0)
here = pathlib.Path.cwd()
print("Test run for %s/bin/Ledger.Tests.dll (.NETCoreApp,Version=v10.0)" % here)
asked = None
if "--filter" in args:
    asked = set(re.findall(r"FullyQualifiedName=([\\w.+]+)", args[args.index("--filter") + 1]))
ran = {{f"Ledger.Tests.AccountTests.{{p.stem}}": p.read_text() for p in sorted(here.glob("t/*.cs"))}}
ran = {{n: t for n, t in ran.items() if asked is None or n in asked}}
if not ran:
    print("No test matches the given testcase filter `x` in %s/bin/Ledger.Tests.dll" % here)
    sys.exit(0)
red = [n for n, t in ran.items() if "RED" in t]
for n in red:
    print("  Failed %s [1 ms]\\n  Error Message:\\n   red\\n  Stack Trace:" % n)
    print("\\n".join("     at %s() in x.cs:line %d" % (n, i) for i in range({deep})))
print("\\n%s!  - Failed:     %d, Passed:     %d, Skipped:     0, Total:     %d, Duration: 1 ms - "
      "Ledger.Tests.dll (net10.0)" % ("Failed" if red else "Passed", len(red),
                                      len(ran) - len(red), len(ran)))
sys.exit(1 if red else 0)
'''


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return spine.repo.__wrapped__(tmp_path)


@pytest.fixture
def dotnet(tmp_path: Path) -> str:
    """A `dotnet` whose every failure prints more lines than a gate keeps."""
    tool = tmp_path / "sdk" / "dotnet"
    tool.parent.mkdir()
    tool.write_text(TOOL.format(python=sys.executable, deep=45))
    tool.chmod(tool.stat().st_mode | stat.S_IEXEC)
    return str(tool)


def _git(args: list[str], cwd: Path) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def _base_with(repo: Path, **tests: str) -> None:
    (repo / "t").mkdir()
    for name, body in tests.items():
        (repo / "t" / f"{name}.cs").write_text(body)
    _git(["add", "-A"], repo)
    _git(["commit", "-m", "tests on main"], repo)
    _git(["push", "origin", "main"], repo)


class _Agent:
    def __init__(self, **tests: str):
        self.tests, self.briefs = tests, []

    def execute(self, *, sandbox, workspace, context) -> AgentRunResult:
        (workspace.path / "feature.py").write_text("x = 1\n")
        for name, body in self.tests.items():
            (workspace.path / "t" / f"{name}.cs").write_text(body)
        return AgentRunResult(ok=True, cost_usd=0.01, actions=["Edit: feature.py"])

    def repair(self, *, sandbox, workspace, context, failure_log, **_) -> AgentRunResult:
        self.briefs.append(failure_log)
        return AgentRunResult(ok=True, cost_usd=0.01)


class _Watched(WorktreeSandbox):
    ran: list

    def run(self, *, workspace, command, timeout, on_output=None):
        self.ran.append(command)
        return super().run(workspace=workspace, command=command, timeout=timeout,
                           on_output=on_output)


def _run(repo, tmp_path, agent, gate, *, n, criteria="feature.py defines x", language=""):
    """`n` is the card, and names the base's checkout: two tests at once never share one."""
    ticket = Ticket(id=f"#{n}", title="feature", objective="add x", repo="o/app",
                    acceptance_criteria=[AcceptanceCriterion(text=criteria)])
    tracker = spine.FakeTracker(ticket, assignees=["someone"])
    box = _Watched(root=tmp_path / "boxes")
    box.ran = []
    runner = spine._runner(repo, tracker, Manifest(validate={"test": gate}, repair_max_attempts=1),
                           tmp_path, agent=agent, sandbox=box)
    if language:
        from types import SimpleNamespace

        runner.project = SimpleNamespace(name="", language=language)
    return runner, runner.run(f"#{n}"), box


def _t(name: str) -> str:
    return f"Ledger.Tests.AccountTests.{name}"


def test_failures_red_on_the_base_spend_no_repair_and_the_pull_request_names_them(
        repo, tmp_path, dotnet):
    """Two failures, the first of which is above the lines the gate keeps."""
    _base_with(repo, Calls_the_crm="RED", Reads_the_feed="RED", Adds_two="GREEN")
    agent = _Agent()

    runner, result, box = _run(repo, tmp_path, agent, f"{dotnet} test --nologo", n=2901)

    assert result.state is JobState.PR_OPEN, result.note
    assert agent.briefs == [] and result.repair_attempts == 0
    assert result.base_red == [_t("Calls_the_crm"), _t("Reads_the_feed")]
    assert f"`{_t('Calls_the_crm')}`" in runner.forge.opened["body"]
    assert not runner.forge.merged, "a red gate never merges itself"
    on_base = [c for c in box.ran if "--filter" in c]
    assert len(on_base) == 1 and on_base[0].endswith(
        f"{dotnet} test --filter 'FullyQualifiedName={_t('Calls_the_crm')}|"
        f"FullyQualifiedName={_t('Reads_the_feed')}' -m:1 --nologo")
    assert RunResult.model_validate_json(result.model_dump_json()) == result


def test_the_test_the_card_broke_is_repaired_and_the_brief_names_it_alone(
        repo, tmp_path, dotnet):
    _base_with(repo, Calls_the_crm="RED", Adds_two="GREEN", Zips="RED")
    agent = _Agent(Adds_two="RED", Brand_new="RED")

    _, result, _ = _run(repo, tmp_path, agent, f"{dotnet} test --nologo", n=2902)

    assert result.state is JobState.ON_HOLD and len(agent.briefs) == 1
    assert "Calls_the_crm" not in agent.briefs[0] and "Zips" not in agent.briefs[0]
    assert agent.briefs[0].endswith(
        f"The failing tests to fix:\n- {_t('Adds_two')}\n- {_t('Brand_new')}"), agent.briefs[0]
    assert "was not told apart" not in result.note, "it was"


def test_a_base_red_test_the_card_is_about_is_the_cards(repo, tmp_path, dotnet):
    _base_with(repo, Calls_the_crm="RED")
    agent = _Agent()

    _, result, _ = _run(repo, tmp_path, agent, f"{dotnet} test", n=2903,
                        criteria="feature.py defines x and Calls_the_crm passes")

    assert result.state is JobState.ON_HOLD and len(agent.briefs) == 1


def test_a_command_that_cannot_be_asked_for_some_tests_is_run_whole_on_the_base(
        repo, tmp_path, dotnet):
    _base_with(repo, Calls_the_crm="RED")
    (repo / "Makefile").write_text(f"test:\n\t{dotnet} test\n")
    _git(["add", "-A"], repo)
    _git(["commit", "-m", "make"], repo)
    _git(["push", "origin", "main"], repo)

    agent = _Agent(Is_the_cards="RED")
    _, result, _ = _run(repo, tmp_path, agent, "make -s test", n=2904)

    assert result.state is JobState.ON_HOLD and len(agent.briefs) == 1
    listed = agent.briefs[0].partition("The failing tests to fix:")[2]
    assert "Is_the_cards" in listed and "Calls_the_crm" not in listed
    assert "`main`" in result.note and "Calls_the_crm" in result.note, "what is the base's is said"


def test_a_change_asked_for_at_the_merge_gate_stops_with_the_reason_too(
        repo, tmp_path, dotnet, monkeypatch):
    """The second loop that runs the gates, on a change a person asked for."""
    from beeverforge.adapters.sandbox.base import Workspace

    runner = spine._runner(repo, spine.FakeTracker(None), Manifest(
        validate={"test": "true"}, repair_max_attempts=0), tmp_path, agent=_Agent())
    held: list[str] = []
    monkeypatch.setattr(runner, "_validate", lambda ws, ticket: (
        [], [_gate(unread=dotnet_tests.QUIET, command=f"{tmp_path}/no-sdk-here/dotnet test")]))
    monkeypatch.setattr(runner, "_hold", lambda ticket, owner, why, *a, **k: held.append(why))

    runner._the_adjusted_change_passes_its_gates(
        Ticket(id="#7", title="t", objective="o", repo="o/app", acceptance_criteria=[]), None,
        Workspace(path=repo, branch="b", base_branch="main"), "b", "main", AgentRunResult(ok=True))

    assert gate_on_base.said(dotnet_tests.QUIET, base="main") in held[0]
    runner._compare_with_base(Ticket(id="#7", title="t", objective="o", repo="o/app",
                                     acceptance_criteria=[]), None, "main", [], False)
    assert runner._not_compared_said("main") == "", "the reason was the earlier gate's"


def test_every_reason_is_a_sentence_in_both_languages():
    for why in dotnet_tests.WHY:
        for language in ("en", "pt-BR"):
            text = gate_on_base.said(why, base="main", language=language)
            assert "`main`" in text and text.endswith(".") and "{" not in text
    assert gate_on_base.said("", base="main") == ""


# ── the comparison ──────────────────────────────────────────────────────────────────────────────

def _gate(names=(), unread="", command="dotnet test", output="") -> ValidationResult:
    return ValidationResult(name="test", command=command, exit_code=1, passed=False,
                            output_tail=output,
                            failing=FailingTests(names=list(names), unread=unread))


class _Box:
    def __init__(self, answer=None, checkout=0):
        self.answer, self.checkout, self.ran = answer, checkout, []

    def run(self, *, workspace, command, timeout):
        self.ran.append((command, timeout))
        if "worktree add" in command:
            return self.checkout, ""
        if "dotnet test" not in command:
            return 0, ""
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def _compare(box, gate, **more):
    from beeverforge.adapters.sandbox.base import Workspace

    said: list[str] = []
    got = base_red.compare(
        sandbox=box, ws=Workspace(path=Path("/w"), branch="b", base_branch="main"), ref="main",
        failing=[gate], parse=lambda _o: set(), criteria="", say=said.append, **more)
    return got, said


@pytest.mark.parametrize(("box", "why"), [
    (_Box((1, _recorded("does_not_compile"))), dotnet_tests.BASE),
    (_Box((1, _recorded("quiet"))), dotnet_tests.BASE),
    (_Box((124, "BEEVERFORGE_TIMEOUT: killed")), dotnet_tests.BASE),
    (_Box(RuntimeError("the box died")), dotnet_tests.BASE),
    (_Box((0, ""), checkout=128), dotnet_tests.BASE),
])
def test_a_base_that_did_not_answer_is_never_red(box, why):
    assert _compare(box, _gate([ALL[7]])) == (None, [why])


def test_names_that_could_not_be_read_are_what_is_said_when_the_base_cannot_be_asked_either():
    """The tool's own reason is the one somebody can mend."""
    box = _Box((0, ""))

    assert _compare(box, _gate(unread=dotnet_tests.QUIET)) == (None, [dotnet_tests.QUIET])
    assert not [c for c, _ in box.ran if "dotnet test" in c]


def test_what_the_base_does_not_fail_is_owed_and_the_budget_is_the_gates():
    box = _Box((1, _recorded("narrowed")))

    got, said = _compare(box, _gate([ALL[2], ALL[7]]), gate_seconds={"test": 101})

    assert (got.base_red, got.owed, said) == ((ALL[2],), (ALL[7],), [])
    assert [t for c, t in box.ran if "dotnet test" in c] == [50]
    green, _ = _compare(_Box((0, "")), _gate([ALL[7]]))
    assert (green.base_red, green.owed) == ((), (ALL[7],))


def test_what_the_proof_measured_at_this_base_is_not_run_again():
    box = _Box(RuntimeError("no run is needed"))
    stored = {base_red.gate_key("test", "dotnet test"): frozenset({ALL[2]})}

    got, _ = _compare(box, _gate([ALL[2], ALL[7]]), stored=stored)

    assert (got.base_red, got.owed) == ((ALL[2],), (ALL[7],))
    assert not [c for c, _ in box.ran if ALL[2] in c]
    assert got.base_red_gates == ((base_red.gate_key("test", "dotnet test"), ALL[2]),)


def test_a_gate_of_another_tool_is_written_as_it_always_was():
    """What a reviewer is shown and what a running job's history holds is this dump."""
    plain = ValidationResult(name="test", command="pytest", exit_code=1, passed=False)

    assert "failing" not in plain.model_dump() and "failing" not in plain.model_dump_json()
    assert _gate(["A.B"]).model_dump()["failing"] == {"names": ["A.B"], "unread": ""}


def test_the_proof_of_the_box_keeps_which_of_them_are_red():
    assert _failing_ids("dotnet test", _recorded("one_at_a_time")) == ALL
    assert _failing_ids("dotnet test", _recorded("quiet")) == []
    assert _failing_ids("make test", "nothing is named") == []


def test_the_credential_of_the_feeds_is_there_for_the_base_as_for_the_gate():
    class Handed(_Box):
        feeds, hands_feeds, seen = object(), False, None

        def run(self, *, workspace, command, timeout):
            if "dotnet test" in command:
                self.seen = self.hands_feeds
            return super().run(workspace=workspace, command=command, timeout=timeout)

    box = Handed((0, ""))
    _compare(box, _gate([ALL[7]]))

    assert box.seen is True and box.hands_feeds is False


def test_a_brief_lists_every_failing_test_when_nothing_was_compared_and_no_more_than_fit():
    gate = _gate([f"Ledger.C.M{i:02d}" for i in range(60)], output="the last lines")

    words = _gates_brief([gate]).words

    assert "- Ledger.C.M00\n" in words and "Ledger.C.M50" not in words and words.endswith("- and 10 more")
    assert _failing_by_name([_gate(unread=dotnet_tests.QUIET)], None) == ""
