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
    kids = [_child(0), _child(1, leftovers=["drop the old column"])]
    assert child_criteria.refusal(kids) == ""
    first, last = child_criteria.carried(kids)
    assert last["criteria"][-1] == "Left over from the parent card: drop the old column"
    assert not any("drop the old column" in c for c in first["criteria"])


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


# ---- what a sizer writes in another shape (a model's answer is not a schema) ------------------------

def _bodies(run) -> list[str]:
    return [run.tracker._tickets[c.lstrip("#")]["body"] for c in run.tracker.children_of("#101")]


#: `criteria` as a model has written it, and what the child's card held for it before part c
_SHAPES = [
    ("ab", "- a\n- b"),
    ([{"given": "x"}, 7, None], "- {'given': 'x'}\n- 7\n- None"),
    (None, "- (define before running)"),
]


@pytest.mark.parametrize("criteria, written", _SHAPES)
def test_a_project_with_no_rule_writes_a_childs_criteria_exactly_as_before_whatever_their_shape(
        criteria, written, monkeypatch):
    """No rule, no change: the child reaches `_child_body` as the sizer wrote it, the new keys
    ignored even when a sizer sends them."""
    from beeverforge.runtime.temporal import activities as acts

    proposed = [_child(0, criteria=criteria, leftovers=["the old column"]), _child(1)]
    handed: list[dict] = []
    real = acts._child_body
    monkeypatch.setattr(acts, "_child_body",
                        lambda child, *a, **kw: handed.append(child) or real(child, *a, **kw))

    run = run_flow(seed_title="Rework the importer", seed_body="about 1,400 changed lines.",
                   sizer=_sizer(proposed))
    assert handed == proposed
    first, second = _bodies(run)
    assert f"## Acceptance criteria\n{written}\n\n## Out of scope" in first
    assert "## Acceptance criteria\n- behaviour 2 works\n\n## Out of scope" in second


@pytest.mark.parametrize("criteria, written", [
    ("the import resumes", ["the import resumes"]),
    ("- the import resumes\n\n* a bad row is named", ["the import resumes", "a bad row is named"]),
    ([{"given": "x"}, 7, None, "  "], ["{'given': 'x'}", "7"]),
    ({"given": "x"}, ["{'given': 'x'}"]),
    (7, ["7"]),
    (None, []),
])
def test_under_a_rule_criteria_in_any_shape_are_written_whole(criteria, written):
    run = _flow([_child(0, criteria=criteria), _child(1)])
    body = _bodies(run)[0]
    own = "".join(f"- {line}\n" for line in written)
    assert f"## Acceptance criteria\n{own}- Upgrade over existing data: " in body


@pytest.mark.parametrize("leftovers, carried", [
    ("drop the old column", ["drop the old column"]),
    ([{"work": "drop the old column"}], ["{'work': 'drop the old column'}"]),
    ({"work": "drop the old column"}, ["{'work': 'drop the old column'}"]),
    (True, ["True"]),
    ([None, "  "], []),
])
def test_a_leftover_in_any_shape_is_carried_and_never_fails_the_split(leftovers, carried):
    run = _flow([_child(0, leftovers=leftovers), _child(1)])
    second = _bodies(run)[1]
    assert [ln for ln in second.splitlines() if "Left over from" in ln] == [
        f"- Left over from part 1: {c}" for c in carried]


def test_a_long_criterion_and_a_long_leftover_are_written_whole():
    """A card that lost the end of a criterion says nothing was lost: the sizer's own part of a
    child's card is never cut (`_child_body`)."""
    long = "the migration keeps every row " * 40 + "and the last word"
    run = _flow([_child(0, upgrade=long, leftovers=[long]), _child(1)])
    first, second = _bodies(run)
    assert f"- Upgrade over existing data: {long}\n" in first
    assert f"- Left over from part 1: {long}\n" in second


@pytest.mark.parametrize("text", ["Na migração, cada linha é mantida", "Na is the sodium column's key"])
def test_a_criterion_that_only_begins_like_n_a_is_a_criterion(text):
    assert child_criteria.refusal([_child(0, upgrade=text)]) == ""


@pytest.mark.parametrize("text", ["n/a, because nothing is stored", "N/A - because nothing is stored",
                                  "n/a: because nothing is stored", "n/a because: nothing is stored"])
def test_an_n_a_with_its_reason_is_accepted_however_it_is_punctuated(text):
    assert child_criteria.refusal([_child(0, upgrade=text)]) == ""


@pytest.mark.parametrize("text", ["n/a because ...", "n/a, because", "n/a: nothing is stored", "N/A because -", "...", "-", "n/a."])
def test_a_placeholder_is_not_a_criterion(text):
    assert "Upgrade over existing data" in child_criteria.refusal([_child(0, upgrade=text)])


def test_the_refusal_names_every_child_within_what_the_parked_card_shows():
    """The card shows the first 400 characters of the sentence at the least: which children lack
    what comes first there, and the explanation of the rule after it."""
    from temporalio.exceptions import ApplicationError as Refused

    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.workflow import _split_refusal

    kids = [{"title": f"part {i + 1} rewrites one behaviour of the importer"} for i in range(3)]
    error = acts._split_refused(child_criteria.refusal(kids))
    failed = RuntimeError("Activity task failed")  # how the engine hands it over: as the cause
    failed.__cause__ = error
    shown = _split_refusal(failed)
    assert all(k["title"] in shown for k in kids), shown
    assert shown.count("Release note") == 3, shown
    assert _split_refusal(RuntimeError("anything else")) == ""
    assert _split_refusal(Refused("x", type="Other")) == ""


@pytest.mark.parametrize("value, written", [
    (["test_a", {"actions": "split_ticket"}], "test_a {'actions': 'split_ticket'}"),
    ({"test": "test_a"}, "{'test': 'test_a'}"),
])
def test_a_required_criterion_written_as_an_object_is_kept_not_dropped(value, written):
    kids = [_child(0, real_conditions=value), _child(1)]
    assert child_criteria.refusal(kids) == ""
    assert f"Real conditions: {written}" in child_criteria.carried(kids)[0]["criteria"]


@pytest.mark.parametrize("value", [True, 7, {}, [], [None, " "]])
def test_a_value_that_says_nothing_is_not_a_criterion(value):
    assert "Real conditions" in child_criteria.refusal([_child(0, real_conditions=value)])
