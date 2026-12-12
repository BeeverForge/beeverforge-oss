"""A card whose criteria name a path under `.github/workflows/` needs a person (the bot may not
push workflow files). Spec validation marks it, so the job record shows it before any gate runs.
A card that names no workflow path is not marked; and an unmarked card is still caught at the
first strip (`_note_stripped_workflows`)."""

from __future__ import annotations

from pathlib import Path

from beeverforge.contracts import Ticket
from beeverforge.contracts.ticket import AcceptanceCriterion
from beeverforge.orchestrator.machine import JobRunner, workflow_paths_named


class _Sink:
    def __init__(self) -> None:
        self.events: list = []

    def emit(self, event) -> None:
        self.events.append(event)


class _PorcelainSandbox:
    def __init__(self, porcelain: str) -> None:
        self.porcelain = porcelain
        self.calls: list[tuple[object, str, int]] = []

    def run(self, *, workspace, command: str, timeout: int):
        self.calls.append((workspace, command, timeout))
        return (0, self.porcelain if "status --porcelain" in command else "")


def _ticket(*criteria: str) -> Ticket:
    return Ticket(id="#9", title="t", objective="o", repo="o/r",
                  acceptance_criteria=[AcceptanceCriterion(text=c) for c in criteria])


def _runner(sandbox=None) -> tuple[JobRunner, _Sink]:
    from beeverforge.contracts import Manifest

    sink = _Sink()
    r = JobRunner.__new__(JobRunner)
    r.sandbox, r.events, r.manifest = sandbox, sink, Manifest()
    return r, sink


def test_the_paths_a_card_names_are_read_from_its_criteria():
    t = _ticket("The job in `.github/workflows/ci.yml` runs on push",
                "also (.github/workflows/nightly-release.yml), twice .github/workflows/ci.yml.")
    assert workflow_paths_named(t) == [
        ".github/workflows/ci.yml", ".github/workflows/nightly-release.yml"]


def test_a_card_that_names_no_workflow_path_has_none():
    t = _ticket("The CI job passes", "docs/github/workflows.md is updated")
    assert workflow_paths_named(t) == []


def test_validation_marks_a_card_naming_a_workflow_and_the_record_says_so():
    r, sink = _runner()
    r._spec_validation(_ticket("Add a job to .github/workflows/e2e.yml"))

    warn = [e for e in sink.events if e.kind == "warning"]
    assert len(warn) == 1
    assert ".github/workflows/e2e.yml" in warn[0].message
    assert "person" in warn[0].message
    assert r._workflow_named == [".github/workflows/e2e.yml"]


def test_validation_does_not_mark_a_card_that_names_no_workflow():
    r, sink = _runner()
    r._spec_validation(_ticket("The panel shows the state"))
    assert sink.events == []
    assert not getattr(r, "_workflow_named", [])


def test_an_unmarked_card_is_still_caught_at_the_first_strip():
    from beeverforge.adapters.sandbox.base import Workspace

    r, sink = _runner(_PorcelainSandbox(" M .github/workflows/ci.yml\n"))
    r._spec_validation(_ticket("The panel shows the state"))
    r._note_stripped_workflows(
        Workspace(path=Path("/tmp/x"), branch="b", base_branch="main"), _ticket("x"))
    assert [e for e in sink.events if e.kind == "warning"
            and ".github/workflows/ci.yml" in e.message]
    assert r._stripped_workflows == {".github/workflows/ci.yml"}


def test_a_glob_or_a_directory_form_names_the_workflows_too():
    t = _ticket("Edit `.github/workflows/*.yml` so each job pins its action",
                "Nothing else under .github/workflows/** changes",
                "the directory .github/workflows/ is reviewed",
                "and (.github/workflows).")
    assert workflow_paths_named(t) == sorted([
        ".github/workflows", ".github/workflows/", ".github/workflows/*.yml",
        ".github/workflows/**"])


def test_a_glob_form_marks_the_card_at_validation():
    r, sink = _runner()
    r._spec_validation(_ticket("Pin every action in .github/workflows/*.yml"))
    assert [e for e in sink.events if e.kind == "warning"
            and ".github/workflows/*.yml" in e.message]


def test_a_path_that_only_contains_the_directory_is_not_a_workflow_path():
    t = _ticket("docs/.github/workflows/x.yml is explained", "see foo.github/workflows/y.yml",
                "vendor/.github/workflows/z.yml")
    assert workflow_paths_named(t) == []


def test_a_path_ends_without_the_sentence_dot_and_a_name_keeps_its_own_dots():
    t = _ticket("Change .github/workflows/ci.yml. Then .github/workflows/a.b.yml, done")
    assert workflow_paths_named(t) == [".github/workflows/a.b.yml", ".github/workflows/ci.yml"]


def test_the_validation_called_unbound_does_not_touch_self():
    # Several tests call `JobRunner._spec_validation(None, ticket)`; a card naming a workflow
    # must not make that an AttributeError on None.
    JobRunner._spec_validation(None, _ticket("Edit .github/workflows/ci.yml"))


def test_a_runner_starts_with_no_workflow_named_and_a_second_run_forgets_the_first():
    r, _ = _runner()
    r._spec_validation(_ticket("Edit .github/workflows/ci.yml"))
    assert r._workflow_named == [".github/workflows/ci.yml"]
    r._spec_validation(_ticket("The panel shows the state"))
    assert r._workflow_named == []


def test_a_constructed_runner_has_the_field_before_any_validation():
    import dataclasses

    assert "_workflow_named" in {f.name for f in dataclasses.fields(JobRunner)}


def test_criterion_three_only_the_strip_catches_what_validation_missed():
    # The strip (`_note_stripped_workflows`, from the first child) is on main already, so an
    # unmarked card's dropped workflow file is named at the first strip: the record says so, and
    # the second strip adds nothing twice.
    from beeverforge.adapters.sandbox.base import Workspace

    ws = Workspace(path=Path("/tmp/x"), branch="b", base_branch="main")
    r, sink = _runner(_PorcelainSandbox(" M .github/workflows/ci.yml\n"))
    r._spec_validation(_ticket("The panel shows the state"))
    assert r._workflow_named == []
    r._note_stripped_workflows(ws, _ticket("x"))
    r._note_stripped_workflows(ws, _ticket("x"))
    warn = [e for e in sink.events if e.kind == "warning"]
    assert len(warn) == 1 and ".github/workflows/ci.yml" in warn[0].message
