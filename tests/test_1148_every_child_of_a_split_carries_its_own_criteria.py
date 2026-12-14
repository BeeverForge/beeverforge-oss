"""Part c of #1131 (#1148): every child of an auto-split carries criteria for upgrade over existing
data, failure paths, real conditions proven by a named test, and its release note — each or
"n/a because ..." — and `_do_split` refuses a child without them.

Real conditions: the integration tests drive the REAL pre-flight and split loop of
`beeverforge/testing/local_flow.py` over a real git repository that declares a size rule; only the
tracker (in memory) and the model (scripted) are fakes."""
from __future__ import annotations

import pytest
from temporalio.exceptions import ApplicationError

from beeverforge.orchestrator import child_criteria
from beeverforge.testing.local_flow import run_flow

_RULE = "One pull request is about 500 changed lines or fewer, split by behaviour."
_DECLARES_A_RULE = "docs:\n  size_rule: docs/size.md\n  size_rule_max_lines: 500\n"


def _child(i: int, **over) -> dict:
    child = {"title": f"part {i + 1}", "objective": "about 450 changed lines",
             "criteria": [f"behaviour {i + 1} works"],
             "upgrade": "n/a because it writes no stored data",
             "failure_paths": f"a refused write of part {i + 1} leaves the card held with a reason",
             "real_conditions": "test_local_flow splits through local_flow; split_ticket, tracker "
                                "create-issue, board move to the queue",
             "release_note": f"changes/{i + 1}.behaviour.md"}
    child.update(over)
    return child


def _sizer(children):
    def fn(number, title, body):
        if "[auto-split of #" in title or "about 1,400" not in (body or ""):
            return {"verdict": "fit", "reasons": "within the rule"}
        return {"verdict": "split", "reasons": "over the rule of 500 lines", "children": children}
    return fn


def _flow(children, **kw):
    return run_flow(seed_title="Rework the importer", seed_body="about 1,400 changed lines.",
                    sizer=_sizer(children), manifest_extra=_DECLARES_A_RULE,
                    files={"docs/size.md": _RULE}, **kw)


# ---- the rule, pure ---------------------------------------------------------------------------

def test_a_child_with_all_four_criteria_or_an_n_a_with_its_reason_is_accepted():
    assert child_criteria.refusal([_child(0), _child(1, upgrade="n/a because nothing is stored")]) == ""


@pytest.mark.parametrize("key", [k for k, _ in child_criteria.REQUIRED])
@pytest.mark.parametrize("bad", [None, "", "   ", "n/a", "N/A because", "na"])
def test_a_child_missing_a_criterion_or_with_a_bare_n_a_is_refused_naming_it(key, bad):
    child = _child(0)
    if bad is None:
        del child[key]
    else:
        child[key] = bad
    why = child_criteria.refusal([child, _child(1)])
    label = dict(child_criteria.REQUIRED)[key]
    assert label in why and "part 1" in why and "part 2" not in why


def test_what_the_last_child_leaves_undone_is_kept_on_that_child_not_refused():
    kids = [_child(0), _child(1, leftovers=["x"])]
    assert child_criteria.refusal(kids) == ""
    assert any("x" in c for c in child_criteria.carried(kids)[-1]["criteria"])


def test_a_leftover_of_one_child_becomes_a_criterion_of_the_next():
    out = child_criteria.carried([_child(0, leftovers=["cleanup of the old column"]), _child(1)])
    assert any("cleanup of the old column" in c for c in out[1]["criteria"])
    assert not any("cleanup" in c for c in out[0]["criteria"])
    assert any(c.startswith("Release note: ") for c in out[0]["criteria"])


def test_a_child_without_these_keys_is_written_as_it_came():
    old = {"title": "t", "objective": "o", "criteria": ["c"]}
    assert child_criteria.carried([old]) == [old]


# ---- the integration: pre-flight + split loop, real, over a project that declares a rule ----------

def test_each_child_created_on_the_tracker_carries_all_required_criteria_and_the_leftover():
    kids = [_child(0, leftovers=["the old importer is removed in the next part"]), _child(1)]
    run = _flow(kids)
    detail = "\n".join(f"{t}: #{i} {v} ({d})" for t, i, v, d in run.trace)
    children = run.tracker.children_of("#101")
    assert len(children) == 2, detail
    bodies = [run.tracker._tickets[c.lstrip("#")]["body"] for c in children]
    for label, _ in [(lb, k) for k, lb in child_criteria.REQUIRED]:
        assert all(f"- {label}: " in b for b in bodies), (label, bodies)
    assert "the old importer is removed in the next part" in bodies[1]
    assert "the old importer is removed" not in bodies[0]
    assert run.queued_children == children
    assert run.tracker._tickets["101"]["open"] is False


def test_a_child_missing_one_is_refused_and_the_card_is_held_with_a_reason_not_looped():
    kids = [_child(0), _child(1, release_note="")]
    run = _flow(kids)
    detail = "\n".join(f"{t}: #{i} {v} ({d})" for t, i, v, d in run.trace)
    assert [v for _, _, v, _ in run.trace] == ["refused"], detail
    assert "Release note" in run.trace[0][3], detail
    assert run.tracker.children_of("#101") == [] and len(run.tracker._tickets) == 1
    # the loop stopped on the refusal instead of taking the card again; parking it is the
    # workflow's own path (tests/test_temporal_workflow.py)


def test_a_repeated_split_creates_no_duplicate_issue():
    run = _flow([_child(0), _child(1)], repeat_splits=True)
    assert run.repeated == ["101"] and len(run.tracker._tickets) == 3


# ---- upgrade: what is valid today still works ------------------------------------------------------

def test_a_project_with_no_rule_splits_children_without_these_criteria_as_before():
    from beeverforge.testing.local_flow import always_split

    run = run_flow(seed_title="Plan 92 — big bundle", sizer=always_split(3))
    assert len(run.tracker.children_of("#101")) == 3
    kids = [run.tracker._tickets[c.lstrip("#")] for c in run.tracker.children_of("#101")]
    assert not any("Release note" in k["body"] for k in kids)


def test_a_verdict_and_a_split_input_written_before_the_field_still_parse():
    from beeverforge.runtime.temporal.io import PreflightVerdict, SplitInput

    assert SplitInput.model_validate({"project": "p", "issue": "1", "children": []}
                                     ).child_criteria_required is False
    assert PreflightVerdict.model_validate({"verdict": "fit"}).child_criteria_required is False


def test_a_split_already_taken_keeps_its_children_whatever_a_repeat_proposes():
    """The decision is read first: a card whose children exist is not judged again, so a split that
    happened before this release is never refused after it."""
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import SplitInput

    run = _flow([_child(0), _child(1)])
    import copy
    before = copy.deepcopy(run.tracker._tickets)
    # the same card, a repeat that now proposes children with no criteria at all
    import unittest.mock as mock
    with mock.patch.object(acts, "_tracker_for", lambda p: run.tracker), \
            mock.patch.object(acts.ProjectRegistry, "get", lambda s, n: mock.Mock(name="p")):
        out = acts._do_split(SplitInput(project="testbed", issue="101", children=[{"title": "x"}] * 2,
                                        child_criteria_required=True))
    assert out.startswith("already split") and run.tracker._tickets == before


def test_a_refusal_is_not_retried_and_names_its_type():
    from beeverforge.runtime.temporal import activities as acts

    err = acts._split_refused("why")
    assert isinstance(err, ApplicationError) and err.non_retryable and err.type == "SplitRefused"


def test_the_sizer_prompt_asks_for_the_criteria_only_under_a_rule():
    from beeverforge.adapters.agent.roles import role_prompt

    with_rule = role_prompt("sizer", size_rule=True)
    without = role_prompt("sizer", size_rule=False)
    for key, _ in child_criteria.REQUIRED:
        assert f'"{key}"' in with_rule and f'"{key}"' not in without
    assert '"leftovers"' in with_rule and "leftovers" not in without
    assert "<!--" not in with_rule and "<!--" not in without


def test_a_split_verdict_carrying_the_new_keys_parses_and_keeps_them():
    import json

    from beeverforge.runtime.temporal.activities import _parse_verdict

    text = "```json\n" + json.dumps({"verdict": "split", "reasons": "r",
                                     "children": [_child(0), _child(1)]}) + "\n```"
    v = _parse_verdict(text)
    assert v is not None and v.children[0]["release_note"] == "changes/1.behaviour.md"
