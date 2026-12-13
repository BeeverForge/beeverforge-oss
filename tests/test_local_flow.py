"""The local flow harness — and the regression it exists to catch: the split cascade.

Runs the REAL _do_preflight/_do_split loop offline (no cloud, no LLM) in a fraction of a
second, so an emergent bug like 'pre-flight re-sizes its own split children forever' is caught
here instead of after a deploy + a live poll on the heavy project.
"""

from __future__ import annotations

from beeverforge.testing.local_flow import always_split, run_flow, split_once_then_fit


def test_intended_flow_splits_once_then_children_go_to_code():
    run = run_flow(seed_title="Plan 92 — big bundle", sizer=split_once_then_fit(4))
    assert not run.cascaded
    # exactly one split (the parent) + 4 children each coded → 5 ticks, no more
    verdicts = [v for _, _, v, _ in run.trace]
    # THE TRACE IS IN THE MESSAGE, WITH THE REASON. A bare `assert 3 == 4` cost an afternoon of
    # re-running the suite to find out WHICH tick degraded and why — and `degraded` is not a
    # cosmetic outcome: in production it means a ticket went through UNSIZED, which is the live
    # #37 bug this harness exists to catch offline.
    detail = "\n".join(f"    tick {t}: #{i} → {v} ({d})" for t, i, v, d in run.trace)
    assert verdicts.count("split") == 1, f"expected exactly one split:\n{detail}"
    assert verdicts.count("fit") == 4, f"a tick did not size cleanly:\n{detail}"
    # the sizer was asked ONLY about the parent — children skip sizing (the guard)
    assert len(run.sizer_calls) == 1


def test_cascade_guard_holds_even_when_the_sizer_always_splits():
    # Worst case: the sizer judges EVERY ticket too large. The split-child marker still stops
    # the recursion — a child is never re-sized — so the flow converges instead of exploding.
    run = run_flow(seed_title="Plan 92 — big bundle", sizer=always_split(4))
    assert not run.cascaded, "split children were re-sized — cascade regression"
    # the parent splits into 4; each child is recognised as already-scoped → coded, not re-split
    assert [v for _, _, v, _ in run.trace].count("split") == 1
    # only the parent ever reached the sizer
    assert run.sizer_calls == ["Plan 92 — big bundle"]
    assert len(run.tracker._tickets) == 5  # parent + 4 children, nothing more


def test_invariant_a_parent_has_children_never_grandchildren():
    # The hard rule (owner): depth-1 only. Even with a sizer that would split everything, no
    # split child may become a parent — no grandchildren, ever.
    run = run_flow(seed_title="Plan 92 — big bundle", sizer=always_split(5))
    assert run.tracker.grandchildren() == [], "a split child was itself split — grandchildren!"
    # every child of the seed has ZERO children of its own
    for child in run.tracker.children_of("#101"):
        assert run.tracker.children_of(child) == []


def test_children_are_natively_linked_to_the_parent():
    run = run_flow(seed_title="Plan 92 — big bundle", sizer=split_once_then_fit(3))
    # find the parent (the seed, #101) and assert 3 native children were linked
    assert len(run.tracker.children_of("#101")) == 3


# ---- a project that declares a size rule (#1146) ----------------------------------------------

_RULE = "One pull request is about 500 changed lines or fewer, split by behaviour."
_DECLARES_A_RULE = "docs:\n  size_rule: docs/size.md\n  size_rule_max_lines: 500\n"


def _a_sizer_that_follows_the_rule(number, title, body):
    """Only the model is faked: it reads the card's own size and splits what is over the rule into
    children that are each within it."""
    import re

    stated = re.search(r"about (\d[\d,]*) changed lines", body or "")
    if not stated or int(stated.group(1).replace(",", "")) <= 500:
        return {"verdict": "fit", "reasons": "within the rule"}
    return {"verdict": "split", "reasons": "over the project's size rule of 500 lines",
            "children": [{"title": f"part {i + 1}", "objective": "about 450 changed lines",
                          "criteria": ["about 450 changed lines, tests included"]}
                         for i in range(3)]}


def test_a_card_over_the_projects_size_rule_splits_into_children_within_it_and_the_plan_gate_holds(
        tmp_path):
    import yaml
    from test_walking_skeleton import FakeTracker, _runner, _sizing_ticket

    from beeverforge import namespace
    from beeverforge.contracts import JobState, Manifest

    # THE REAL POLLER, PRE-FLIGHT AND SPLIT LOOP over a real git repository that declares the rule;
    # only the forge (a local clone URL), the tracker (in memory) and the model (scripted) are fakes
    run = run_flow(seed_title="Rework the importer", sizer=_a_sizer_that_follows_the_rule,
                   seed_body="about 1,400 changed lines in all.",
                   manifest_extra=_DECLARES_A_RULE, files={"docs/size.md": _RULE})
    detail = "\n".join(f"    tick {t}: #{i} → {v} ({d})" for t, i, v, d in run.trace)
    assert not run.cascaded, detail

    # the rule is what the sizer was handed, ahead of the built-in wording it replaces
    assert len(run.sizer_prompts) == 1
    prompt = run.sizer_prompts[0]
    assert _RULE in prompt and "More than 500" in prompt
    assert "File count is not a criterion" not in prompt and "prefer `fit`" not in prompt

    # the card is split once into children within the rule, each of which landed on the queue
    assert [v for _, _, v, _ in run.trace].count("split") == 1, detail
    children = run.tracker.children_of("#101")
    assert len(children) == 3
    assert run.queued_children == children, "a child did not land in TO-DO"
    for child in children:
        assert "about 450 changed lines" in run.tracker._tickets[child.lstrip("#")]["body"]
    assert run.tracker._tickets["101"]["open"] is False  # the parent closed, as split
    assert run.tracker.grandchildren() == []

    # …and the planner's gate, over the same repository, holds a plan the rule says is too large
    manifest = Manifest.model_validate(yaml.safe_load(
        (run.origin / namespace.MANIFEST).read_text()) | {"validate": {"test": "true"}})
    runner = _runner(run.origin, FakeTracker(_sizing_ticket()), manifest, tmp_path)
    held = {}
    runner._hold = lambda t, owner, why, state, **kw: held.update(why=why, state=state) or "held"
    ticket = _sizing_ticket()
    assert runner._plan_gate(ticket, "## Estimate\n- lines: 1400\n", None, "b") == "held"
    assert held["state"] is JobState.NEEDS_REFINEMENT and "1400" in held["why"]
    assert runner._plan_gate(ticket, "## Estimate\n- lines: 450\n", None, "b") is None


def test_a_project_with_no_rule_is_sized_by_the_local_flow_as_before():
    run = run_flow(seed_title="Rework the importer", sizer=_a_sizer_that_follows_the_rule,
                   seed_body="about 1,400 changed lines in all.")
    assert [v for _, _, v, _ in run.trace] == ["split", "fit", "fit", "fit"]
    assert "Size rule" not in run.sizer_prompts[0]
    assert "File count is not a criterion" in run.sizer_prompts[0]
