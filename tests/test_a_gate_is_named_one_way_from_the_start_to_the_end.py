"""The gate a criterion names is looked for by one rule where a card is written, where it starts and
where its end looks for the result: a card that starts never ends waiting for a person because its
proof names a gate that was never there."""

from __future__ import annotations

import itertools

import pytest

from beeverforge.adapters.tracker.parse import parse_ticket_body
from beeverforge.contracts.criteria import is_a_gate, parse
from beeverforge.contracts.manifest import Manifest
from beeverforge.contracts.review import AcceptanceCheck, ReviewResult
from beeverforge.contracts.run import ValidationResult
from beeverforge.orchestrator.validation import applicable_validations, as_gate
from beeverforge.policy.presets import available_stacks
from beeverforge.product import contract, readiness
from beeverforge.review.evidence import cited, settle
from beeverforge.review.plan import GATE_NOT_RUN, verify

#: Gates whose commands are full of words that are no gate's name.
PYTHON = {"test": "bash scripts/database.sh && pytest -q -n 8",
          "lint": "ruff check app tests && ruff format --check app tests",
          "types": "mypy app", "web": "npm run lint && npm test && npm run build"}
BROWSER = {"Test": "pytest -q", "screens": "npx playwright test"}
COLONS = {"test:web": "npx vitest", "lint:web": "npx eslint .", "test:web:unit": "npx vitest u",
          "test:web.slow-ones": "npx vitest s"}
NAMED = ("test", "TEST", "lint", "types", "web", "screens", "check", "ruff", "app", "build", "run",
         "e2e", "browser", "ui", "playwright", "format", "q", "test:web", "LINT:web",
         "test:web:unit", "test:web.slow-ones", "test:api", "test:web:api", "web:unit")
SAID = "Every declared gate passes"


def _card(proof: str):
    body = (f"---\nproves_with: [\"{proof}\"]\n---\n## Objective\n\nThe total is right.\n\n"
            f"## Acceptance criteria\n\n- [ ] {SAID}\n")
    return parse_ticket_body(id="#7", title="The total is right", body=body, repo="x/y")


def _listed(gates: dict[str, str]) -> list[str]:
    return [f"{n}: {c}" for n, c in gates.items()]


def _ran(gates: dict[str, str]) -> list[ValidationResult]:
    return [ValidationResult(name=n, command=c, exit_code=0, passed=True, output_tail="")
            for n, c in gates.items()]


def _settled(evidence: str, results, **plan) -> str | None:
    """The gate the review's check of the criterion is said to be executed by."""
    review = ReviewResult(decision="approved", score=90, summary="", acceptance=[
        AcceptanceCheck(criterion=SAID, status="passed", evidence=evidence)])
    [check] = settle(review, results, **plan).acceptance
    return check.executed_by


@pytest.mark.parametrize(("name", "gates"),
                         list(itertools.product(NAMED, (PYTHON, BROWSER, COLONS))))
def test_a_card_starts_on_a_named_gate_exactly_when_its_end_can_find_it(name, gates):
    proof, there = f"gate:{name}", name.lower() in {n.lower() for n in gates}
    stops = [p.kind for p in readiness.readiness(_card(proof), gates=_listed(gates))]
    plan = verify([proof], criteria=[SAID], review=None, validations=_ran(gates))
    assert (readiness.NO_CHECK not in stops) is there
    assert contract.executable(proof, _card(""), contract.Reach(gates=tuple(_listed(gates)))) is there
    assert bool(plan.proven) is there
    assert plan.not_proven == (() if there else ((0, GATE_NOT_RUN),))
    assert bool(_settled("read", _ran(gates), proofs=[proof], criteria=[SAID])) is there


@pytest.mark.parametrize(("name", "gates"), [("check", PYTHON), ("e2e", BROWSER)])
def test_a_name_no_gate_has_is_refused_with_the_names_there_are(name, gates):
    """A word of a command is no name, and what a gate does is none either."""
    [problem] = readiness.readiness(_card(f"gate:{name}"), gates=_listed(gates))
    assert problem.kind == readiness.NO_CHECK and readiness.stops_the_start(problem)
    assert all(called in problem.text for called in gates)


def test_an_advisory_gate_is_not_found_at_either_end():
    manifest = Manifest.model_validate({"validate": {
        "test": "pytest -q", "scan": {"command": "scanner .", "advisory": True}}})
    assert not is_a_gate("scan", readiness.gates_of(manifest))
    advisory = _ran({"scan": "scanner ."})[0].model_copy(update={"advisory": True})
    plan = verify(["gate:scan"], criteria=[SAID], review=None,
                  validations=[advisory, *_ran({"test": "pytest -q"})])
    assert plan.not_proven == ((0, GATE_NOT_RUN),)


@pytest.mark.parametrize("said", [
    "gate:test", "gate: `test`", "gate:test:tests/test_x.py", "gate:test:test_x.py::test_a",
    "gate:test:rates.py:12", "gate:test:src/rates", "gate:test::test_x", "gate:test: it passes",
    "gate:test:412 passed", "gate:test.", "gate:test, gate:lint"])
def test_what_follows_a_gates_name_is_not_read_into_it(said):
    assert parse(said).what == "test" == cited(f"Shown by {said}")[0]


@pytest.mark.parametrize(("says", "by"), [
    *((f"gate:{name}.", name) for name in COLONS), ("gate:test:test_rounds", "test"),
    ("gate:test:web:test_opens", "test:web"), ("gate:build:test_rounds", None)])
def test_a_review_cites_a_gate_by_its_whole_name_and_may_name_a_test_after_it(says, by):
    """A check the review tied to no criterion is executed by the gate its evidence cites."""
    assert _settled(f"Shown by {says}", _ran({"test": "pytest -q", **COLONS})) == by


def test_a_gate_that_failed_is_not_read_as_the_shorter_one_that_passed():
    red = _ran({"test:web": "npx vitest"})[0].model_copy(update={"passed": False})
    assert _settled("gate:test:web", [*_ran({"test": "pytest -q"}), red]) is None


@pytest.mark.parametrize("stack", sorted(available_stacks()))
def test_every_blocking_gate_the_factory_runs_can_be_named(stack):
    """The checks a stack brings are run although the manifest does not list them."""
    manifest = Manifest.model_validate({
        "validate": {"own": "make own"},
        "components": {"app": {"path": "app/**", "stack": stack, "validate": {"more": "make x"}}}})
    gates = {n: as_gate(g) for n, g in applicable_validations(["app"], manifest).items()}
    named = readiness.gates_of(manifest)
    assert all(is_a_gate(n, named) is not g.advisory for n, g in gates.items())


def test_two_components_of_one_stack_bring_its_gates_once():
    manifest = Manifest.model_validate({"validate": {"own": "make own"}, "components": {
        n: {"path": f"{n}/**", "stack": "python"} for n in ("api", "jobs")}})
    gates = readiness.gates_of(manifest)
    assert len(gates) == len(set(gates)) > 1
