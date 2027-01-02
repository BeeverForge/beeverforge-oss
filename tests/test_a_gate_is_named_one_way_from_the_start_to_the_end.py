"""The gate a criterion names is looked for by one rule where a card is written, where it starts and
where its end looks for the result: a card that starts never ends waiting for a person because its
proof names a gate that was never there."""

from __future__ import annotations

import itertools

import pytest

from beeverforge.adapters.tracker.parse import parse_ticket_body
from beeverforge.contracts import criteria
from beeverforge.contracts.criteria import gates_named, parse
from beeverforge.contracts.manifest import Manifest
from beeverforge.contracts.review import AcceptanceCheck, ReviewResult
from beeverforge.contracts.run import RunResult, ValidationResult
from beeverforge.orchestrator.validation import applicable_validations, as_gate
from beeverforge.policy.presets import available_stacks
from beeverforge.product import contract, readiness
from beeverforge.review.evidence import cited, settle
from beeverforge.review.plan import GATE_FAILED, GATE_NOT_RUN, verify

#: Gates whose commands are full of words that are no gate's name.
PYTHON = {"test": "bash scripts/database.sh && pytest -q -n 8",
          "lint": "ruff check app tests && ruff format --check app tests",
          "types": "mypy app", "web": "npm run lint && npm test && npm run build"}
BROWSER = {"Test": "pytest -q", "screens": "npx playwright test"}
NAMED = ("test", "TEST", "lint", "types", "web", "screens", "check", "ruff", "app", "build", "run",
         "e2e", "browser", "ui", "playwright", "format", "q")


def _card(proof: str):
    body = (f"---\nproves_with: [\"{proof}\"]\n---\n## Objective\n\nThe total is right.\n\n"
            "## Acceptance criteria\n\n- [ ] Every declared gate passes\n")
    return parse_ticket_body(id="#7", title="The total is right", body=body, repo="x/y")


def _starts(name: str, gates: dict[str, str]) -> bool:
    found = readiness.readiness(_card(f"gate:{name}"),
                                gates=[f"{n}: {c}" for n, c in gates.items()])
    return not any(p.kind == readiness.NO_CHECK for p in found)


def _ran(gates: dict[str, str], **red) -> list[ValidationResult]:
    return [ValidationResult(name=n, command=c, exit_code=0, passed=n not in red, output_tail="")
            for n, c in gates.items()]


def _ends(name: str, results: list[ValidationResult], declared: dict[str, str] | None = None):
    return verify([f"gate:{name}"], criteria=["Every declared gate passes"], review=None,
                  validations=results,
                  gates=None if declared is None else [f"{n}: {c}" for n, c in declared.items()])


def _settled(name: str, results: list[ValidationResult], declared: dict[str, str]) -> str | None:
    """The gate the review's check of the criterion is said to be executed by."""
    said = "Every declared gate passes"
    review = ReviewResult(decision="approved", score=90, summary="", acceptance=[
        AcceptanceCheck(criterion=said, status="passed", evidence="read")])
    [check] = settle(review, results, proofs=[f"gate:{name}"], criteria=[said],
                     gates=[f"{n}: {c}" for n, c in declared.items()]).acceptance
    return check.executed_by


@pytest.mark.parametrize(("name", "gates"), list(itertools.product(NAMED, (PYTHON, BROWSER))))
def test_a_card_starts_on_a_named_gate_exactly_when_its_end_can_find_it(name, gates):
    plan = _ends(name, _ran(gates), gates)
    assert _starts(name, gates) is bool(plan.proven)
    assert bool(_settled(name, _ran(gates), gates)) is bool(plan.proven)
    assert bool(plan.proven) is not bool(plan.not_proven)
    reach = contract.Reach(gates=tuple(f"{n}: {c}" for n, c in gates.items()))
    assert contract.executable(f"gate:{name}", _card(""), reach) is bool(plan.proven)


def test_a_word_of_a_command_is_no_gate():
    assert gates_named("check", [f"{n}: {c}" for n, c in PYTHON.items()]) == []
    [problem] = readiness.readiness(_card("gate:check"),
                                    gates=[f"{n}: {c}" for n, c in PYTHON.items()])
    assert problem.kind == readiness.NO_CHECK and readiness.stops_the_start(problem)
    assert all(name in problem.text for name in PYTHON), "its writer is told the ones there are"
    assert _ends("check", _ran(PYTHON)).not_proven == ((0, GATE_NOT_RUN),)


def test_a_browser_gate_is_found_by_what_it_does_and_its_result_decides():
    assert gates_named("e2e", [f"{n}: {c}" for n, c in BROWSER.items()]) == ["screens"]
    assert gates_named("e2e", ["e2e: make e2e", "screens: npx playwright test"]) == ["e2e"]
    assert _ends("e2e", _ran(BROWSER)).proven == ((0, "gate:screens"),)
    assert _ends("e2e", _ran(BROWSER, screens=False)).not_proven == ((0, GATE_FAILED),)


def test_an_advisory_gate_is_not_found_at_either_end():
    manifest = Manifest.model_validate({"validate": {
        "test": "pytest -q", "scan": {"command": "scanner .", "advisory": True}}})
    assert gates_named("scan", readiness.gates_of(manifest)) == []
    advisory = _ran({"scan": "scanner ."})[0].model_copy(update={"advisory": True})
    assert _ends("scan", [advisory, *_ran({"test": "pytest -q"})]).not_proven == (
        (0, GATE_NOT_RUN),)


def test_another_browser_gate_proves_nothing_of_the_one_the_project_calls_so():
    """A component's own `e2e` did not run, because the change touches nothing of it; the
    repository's visual check did, and is not what the card named."""
    declared = {"visual": "npx chromatic", "e2e": "npx playwright test"}
    ran = _ran({"visual": "npx chromatic"})
    assert _ends("e2e", ran, declared).not_proven == ((0, GATE_NOT_RUN),)
    assert _settled("e2e", ran, declared) is None
    assert _ends("ui", ran, declared).proven == ((0, "gate:visual"),), "it is one of the two"


def test_another_browser_gate_does_not_stand_in_for_an_advisory_one_called_so():
    """The project's own `e2e` only reports, and it was red: the card named that one."""
    declared = {"visual": "npx chromatic"}
    e2e = _ran({"e2e": "npx playwright test"}, e2e=False)[0].model_copy(update={"advisory": True})
    ran = [*_ran(declared), e2e]
    assert _ends("e2e", ran, declared).not_proven == ((0, GATE_NOT_RUN),)
    assert _settled("e2e", ran, declared) is None
    assert _ends("ui", ran, declared).proven == ((0, "gate:visual"),)


def test_what_a_finished_job_hands_on_still_says_which_gates_the_project_has():
    """The merge decided again, elsewhere, answers as the first one did."""
    from beeverforge.orchestrator.merge_policy import plan_of

    result = RunResult(ticket_id="#7", state="pr_open", proofs=["gate:e2e"],
                       criteria=["It opens"], validations=_ran({"visual": "npx chromatic"}),
                       gates=["visual: npx chromatic", "e2e: npx playwright test"])
    again = RunResult.model_validate(result.what_the_policy_reads())
    assert plan_of(result).not_proven == plan_of(again).not_proven == ((0, GATE_NOT_RUN),)


COLONS = {"test:web": "npx vitest", "lint:web": "npx eslint .", "test:web:unit": "npx vitest u",
          "test:web.slow-ones": "npx vitest s"}


@pytest.mark.parametrize(("name", "there"), [
    ("test:web", True), ("LINT:web", True), ("test:web:unit", True), ("test:web.slow-ones", True),
    ("test", False), ("lint", False), ("web", False), ("test:api", False),
    ("test:web:api", False), ("web:unit", False)])
def test_a_gate_with_a_colon_in_its_name_is_named_by_the_whole_of_it(name, there):
    for gates in (COLONS, {**COLONS, "web:test": "npm test"}):
        plan = _ends(name, _ran(gates), gates)
        assert _starts(name, gates) is bool(plan.proven) is there
        assert contract.executable(f"gate:{name}", _card(""), contract.Reach(
            gates=tuple(f"{n}: {c}" for n, c in gates.items()))) is there
    assert criteria.test_gates([f"{n}: {c}" for n, c in COLONS.items()]) == [
        "test:web", "test:web:unit", "test:web.slow-ones"]


@pytest.mark.parametrize("said", [
    "gate:test", "gate: `test`", "gate:test:tests/test_x.py", "gate:test:test_x.py::test_a",
    "gate:test:test_rounds", "gate:test:rates.py:12", "gate:test:src/rates", "gate:test::test_x", "gate:test: it passes",
    "gate:test:412 passed", "gate:test.", "gate:test, gate:lint"])
def test_what_follows_a_gates_name_is_not_read_into_it(said):
    assert parse(said).what == "test" == cited(f"Shown by {said}")[0]


@pytest.mark.parametrize("name", list(COLONS))
def test_a_review_that_cites_a_gate_is_read_as_the_card_is(name):
    """A check the review tied to no criterion is executed by the gate its evidence cites."""
    review = ReviewResult(decision="approved", score=90, summary="", acceptance=[
        AcceptanceCheck(criterion="It opens", status="passed", evidence=f"Shown by gate:{name}.")])
    [check] = settle(review, _ran({"test": "pytest -q", **COLONS})).acceptance
    assert check.executed_by == name


@pytest.mark.parametrize("stack", sorted(available_stacks()))
def test_every_blocking_gate_the_factory_runs_can_be_named(stack):
    """The checks a stack brings are run although the manifest does not list them."""
    manifest = Manifest.model_validate({
        "validate": {"own": "make own"},
        "components": {"app": {"path": "app/**", "stack": stack, "validate": {"more": "make x"}}}})
    runs = {name for name, gate in applicable_validations(["app"], manifest).items()
            if not as_gate(gate).advisory}
    assert runs
    named = {g.partition(": ")[0] for g in readiness.gates_of(manifest)}
    # the repository's own floor and the component's are both the project's; nothing advisory is
    assert runs <= named and not named & {
        n for n, g in applicable_validations(["app"], manifest).items() if as_gate(g).advisory}


def test_two_components_of_one_stack_bring_its_gates_once():
    manifest = Manifest.model_validate({"validate": {"own": "make own"}, "components": {
        n: {"path": f"{n}/**", "stack": "python"} for n in ("api", "jobs")}})
    gates = readiness.gates_of(manifest)
    assert len(gates) == len(set(gates)) > 1
