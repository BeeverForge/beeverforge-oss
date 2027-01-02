"""The gate a criterion names is looked for by one rule where a card is written, where it starts and
where its end looks for the result: a card that starts never ends waiting for a person because its
proof names a gate that was never there."""

from __future__ import annotations

import itertools

import pytest

from beeverforge.adapters.tracker.parse import parse_ticket_body
from beeverforge.contracts.criteria import gates_named
from beeverforge.contracts.manifest import Manifest
from beeverforge.contracts.run import ValidationResult
from beeverforge.orchestrator.validation import applicable_validations, as_gate
from beeverforge.product import contract, readiness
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


def _ends(name: str, results: list[ValidationResult]):
    return verify([f"gate:{name}"], criteria=["Every declared gate passes"], review=None,
                  validations=results)


@pytest.mark.parametrize(("name", "gates"), list(itertools.product(NAMED, (PYTHON, BROWSER))))
def test_a_card_starts_on_a_named_gate_exactly_when_its_end_can_find_it(name, gates):
    plan = _ends(name, _ran(gates))
    assert _starts(name, gates) is bool(plan.proven)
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


@pytest.mark.parametrize("stack", ["python", "node", "dotnet"])
def test_every_blocking_gate_the_factory_runs_can_be_named(stack):
    """The checks a stack brings are run although the manifest does not list them."""
    manifest = Manifest.model_validate({
        "validate": {"own": "make own"},
        "components": {"app": {"path": "app/**", "stack": stack, "validate": {"more": "make x"}}}})
    runs = {name for name, gate in applicable_validations(["app"], manifest).items()
            if not as_gate(gate).advisory}
    assert len(runs) > 2
    assert {g.partition(":")[0] for g in readiness.gates_of(manifest)} == runs
