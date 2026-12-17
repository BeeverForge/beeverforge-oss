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
    # the parent was sized once; each child was rehearsed once for its plan (ready-before-the-
    # lane: a card nobody built by contract is rehearsed) — and never split again (the guard)
    assert run.sizer_calls[0] == "Plan 92 — big bundle" and len(run.sizer_calls) == 5


def test_cascade_guard_holds_even_when_the_sizer_always_splits():
    # Worst case: the sizer judges EVERY ticket too large. The split-child marker still stops
    # the recursion — a child is never re-sized — so the flow converges instead of exploding.
    run = run_flow(seed_title="Plan 92 — big bundle", sizer=always_split(4))
    assert not run.cascaded, "split children were re-sized — cascade regression"
    # the parent splits into 4; each child is recognised as already-scoped → coded, not re-split
    assert [v for _, _, v, _ in run.trace].count("split") == 1
    # the parent and each child reached the one pre-flight call once — a child's `split` answer
    # is read as `fit`, so nothing beyond the four children was ever created
    assert run.sizer_calls[0] == "Plan 92 — big bundle" and len(run.sizer_calls) == 5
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


def _whole(sizer):
    """A sizer whose children carry the four criteria a project with a size rule requires (#1148),
    so these tests keep asking what they asked: the size rule, not the per-child criteria."""
    def fn(number, title, body):
        verdict = dict(sizer(number, title, body))
        verdict["children"] = [
            {"upgrade": "n/a because it stores nothing", "failure_paths": "n/a because it only reads",
             "real_conditions": "n/a because the test drives local_flow", "release_note": "n/a because internal",
             **c} for c in verdict.get("children", [])]
        return verdict
    return fn


def test_a_card_over_the_projects_size_rule_splits_into_children_within_it_and_the_plan_gate_holds(
        tmp_path):
    import yaml
    from test_walking_skeleton import FakeTracker, _runner, _sizing_ticket

    from beeverforge import namespace
    from beeverforge.contracts import JobState, Manifest

    # THE REAL POLLER, PRE-FLIGHT AND SPLIT LOOP over a real git repository that declares the rule;
    # only the forge (a local clone URL), the tracker (in memory) and the model (scripted) are fakes
    run = run_flow(seed_title="Rework the importer", sizer=_whole(_a_sizer_that_follows_the_rule),
                   seed_body="about 1,400 changed lines in all.",
                   manifest_extra=_DECLARES_A_RULE, files={"docs/size.md": _RULE})
    detail = "\n".join(f"    tick {t}: #{i} → {v} ({d})" for t, i, v, d in run.trace)
    assert not run.cascaded, detail

    # the rule is what the sizer was handed, ahead of the built-in wording it replaces
    # the card, then each of its children sized again against the rule (#1147) — all within it
    assert len(run.sizer_prompts) == 4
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


# ---- children are sized again against the rule, once (#1147) -----------------------------------

def _lines_of(body: str) -> int:
    import re

    stated = re.search(r"about (\d[\d,]*) changed lines", body or "")
    return int(stated.group(1).replace(",", "")) if stated else 0


def _a_sizer_that_splits_what_is_over_the_rule(big_first: bool = True):
    """Only the model is faked. The seed splits into three, the first of them still 900 lines (when
    `big_first`); a card over 500 lines splits into two of 450; one within 500 is fit. A grandchild
    that would split again is stopped by the guard, not by this sizer."""
    def _fn(number, title, body):
        if _lines_of(body) <= 500:
            return {"verdict": "fit", "reasons": "within the rule"}
        is_child = "[auto-split" in title
        sizes = [450, 450] if is_child else [900 if big_first else 450, 450, 450]
        return {"verdict": "split", "reasons": "over the project's size rule of 500 lines",
                "children": [{"title": f"part {i + 1}", "objective": f"about {n} changed lines",
                              "criteria": ["about 450 changed lines, tests included"]}
                             for i, n in enumerate(sizes)]}
    return _fn


def _run_with_an_over_sized_child(sizer=None, **kw):
    return run_flow(seed_title="Rework the importer",
                    sizer=_whole(sizer or _a_sizer_that_splits_what_is_over_the_rule()),
                    seed_body="about 1,400 changed lines in all.",
                    manifest_extra=_DECLARES_A_RULE, files={"docs/size.md": _RULE}, **kw)


def test_a_child_over_the_rule_is_split_once_more_and_the_grandchildren_are_not():
    run = _run_with_an_over_sized_child()
    detail = "\n".join(f"    tick {t}: #{i} → {v} ({d})" for t, i, v, d in run.trace)
    assert not run.cascaded, detail
    kids = run.tracker.children_of("#101")
    assert len(kids) == 3, detail
    over = kids[0]
    grand = run.tracker.children_of(over)
    assert len(grand) == 2, detail
    # the new children are on the board, in the queue, with their criteria
    assert all(g in run.queued_children for g in grand), detail
    for g in grand:
        body = run.tracker._tickets[g.lstrip("#")]["body"]
        assert "about 450 changed lines, tests included" in body
    # …and nothing below them: the grandchildren are never split. The one pre-flight call was made
    # for the card, its three children and — once each, for their plan, as for every card nobody
    # wrote by contract — the two grandchildren, whose `split` would be read as `fit`
    # (`test_a_grandchild_over_the_rule_is_not_split_again` holds that on one that is over)
    assert len(run.sizer_calls) == 6, run.sizer_calls
    for g in grand:
        assert run.tracker.children_of(g) == [], detail
    assert run.tracker._tickets[over.lstrip("#")]["open"] is False
    # the two within the rule were sized again and left fit
    assert [v for _, _, v, _ in run.trace].count("split") == 2, detail


def test_a_child_within_the_rule_and_a_project_with_no_rule_stay_fit():
    within = run_flow(seed_title="Rework the importer",
                      sizer=_whole(_a_sizer_that_splits_what_is_over_the_rule(big_first=False)),
                      seed_body="about 1,400 changed lines in all.",
                      manifest_extra=_DECLARES_A_RULE, files={"docs/size.md": _RULE})
    assert [v for _, _, v, _ in within.trace].count("split") == 1
    none = run_flow(seed_title="Rework the importer", sizer=always_split(3))
    # with no rule a child is never split again: each is rehearsed once for its plan, and the
    # `split` this sizer answers for it is read as `fit`
    assert none.sizer_calls[0] == "Rework the importer" and len(none.sizer_calls) == 4
    assert [v for _, _, v, _ in none.trace].count("split") == 1


def test_a_child_born_before_this_release_is_not_sized_again():
    from beeverforge.runtime.temporal import activities as acts

    old_body = "## Objective\nabout 900 changed lines\n\n_Auto-split from #101 by the pre-flight sizer (ADR-0013)._"
    assert acts._split_generation("A (a) [auto-split of #101]", old_body) == 2
    new = acts._child_body({"objective": "o", "criteria": ["c"]}, "#101", 1, 2, generation=1)
    assert acts._split_generation("A (a) [auto-split of #101]", new) == 1
    assert acts._split_generation("A", "## Objective\nx") == 0


def test_a_resize_that_proposes_more_children_than_the_bound_is_held_not_looped():
    def sizer(number, title, body):
        if "[auto-split" not in title:
            return {"verdict": "split", "reasons": "big", "children": [
                {"title": "p", "objective": "about 900 changed lines", "criteria": ["c"]}]}
        return {"verdict": "split", "reasons": "big", "children": [
            {"title": f"p{i}", "objective": "about 100 changed lines", "criteria": ["c"]}
            for i in range(9)]}
    run = _run_with_an_over_sized_child(sizer=sizer)
    detail = "\n".join(f"    tick {t}: #{i} → {v} ({d})" for t, i, v, d in run.trace)
    kid = run.tracker.children_of("#101")[0]
    assert run.tracker.children_of(kid) == [], detail
    # held ONCE, and out of the queue by pre-flight's own door (`_return_unready`): the harness
    # moves nothing, so a held card left in TO-DO would be picked and held again
    assert [v for t, i, v, d in run.trace if i == kid.lstrip("#")] == ["not_ready"], detail
    # …back to the backlog awaiting refinement, where no run exists to park (`_return_unready`)
    assert run.tracker._tickets[kid.lstrip("#")]["column"] != "TO-DO", detail
    assert not run.cascaded


def test_a_grandchild_over_the_rule_is_not_split_again():
    """THE GUARD ON THE SECOND GENERATION: a re-split child's own children are never sized, even
    when one of them is over the rule. A sizer that would split them (the 600-line grandchild) is
    never asked; `generation >= 1` instead of `== 1` makes it split and this fails."""
    def sizer(number, title, body):
        n = _lines_of(body)
        if n <= 500:
            return {"verdict": "fit", "reasons": "within the rule"}
        sizes = [600, 450] if "[auto-split" in title else [900, 450, 450]
        return {"verdict": "split", "reasons": "over the rule", "children": [
            {"title": f"part {i}", "objective": f"about {m} changed lines",
             "criteria": ["about 450 changed lines, tests included"]}
            for i, m in enumerate(sizes)]}
    run = _run_with_an_over_sized_child(sizer=sizer)
    detail = "\n".join(f"    tick {t}: #{i} → {v} ({d})" for t, i, v, d in run.trace)
    over = run.tracker.children_of("#101")[0]
    grand = run.tracker.children_of(over)
    assert len(grand) == 2, detail
    assert any(_lines_of(run.tracker._tickets[g.lstrip("#")]["body"]) > 500 for g in grand), detail
    for g in grand:
        assert run.tracker.children_of(g) == [], detail
    assert run.tracker.too_deep() == [], detail
    assert [v for _, _, v, _ in run.trace].count("split") == 2, detail
    assert not run.cascaded, detail


def test_a_resize_that_gives_no_verdict_goes_to_code_with_a_note_on_the_card():
    def sizer(number, title, body):
        if "[auto-split" in title:
            return {"verdict": "unclear", "reasons": "cannot tell"}
        return {"verdict": "split", "reasons": "big", "children": [
            {"title": "p", "objective": "about 900 changed lines", "criteria": ["c"]}]}
    run = _run_with_an_over_sized_child(sizer=sizer)
    detail = "\n".join(f"    tick {t}: #{i} → {v} ({d})" for t, i, v, d in run.trace)
    kid = run.tracker.children_of("#101")[0]
    assert run.tracker.children_of(kid) == [], detail
    assert [v for t, i, v, d in run.trace if f"#{i}" == kid or str(i) == kid.lstrip("#")] \
        == ["fit"], detail
    noted = [body for ref, body in run.tracker.comments if kid.lstrip("#") == ref.lstrip("#")]
    assert any("sized again against the project's size rule" in b for b in noted), run.tracker.comments


def test_a_sibling_that_waits_on_a_re_split_child_waits_for_its_grandchildren():
    """A WAIT ON A CARD THAT WAS SPLIT IS A WAIT ON ITS WORK. #102 is the first of three ordered
    children, over the rule, and is split once more into #105 and #106; #103 and #104 wait on
    #102. The split closes #102 as not delivered, and that close is not the end of its work: the
    grandchildren are. So #103 starts only after both grandchildren are delivered, and is never
    told that it waits on a card closed without delivery."""
    run = _run_with_an_over_sized_child()
    detail = "\n".join(f"    tick {t}: #{i} → {v} ({d})" for t, i, v, d in run.trace)
    assert run.tracker.children_of("#101") == ["#102", "#103", "#104"], detail
    assert run.tracker.children_of("#102") == ["#105", "#106"], detail
    # the card, its first child, the grandchildren, and only then the siblings that wait on #102
    assert [i for _, i, _, _ in run.trace] == ["101", "102", "105", "106", "103", "104"], detail
    assert [v for _, _, v, _ in run.trace] == ["split", "split", "fit", "fit", "fit", "fit"], detail
    told = [body for ref, body in run.tracker.comments if ref.lstrip("#") in ("103", "104")]
    assert not any("without delivery" in b or "not delivered" in b for b in told), told


def test_a_card_whose_text_names_a_split_generation_is_read_by_its_marker_alone():
    """THE GENERATION IS READ FROM ITS OWN LINE, never from what the sizer or a person wrote. A
    grandchild whose Focus, objective and criteria all say "Split generation: 1" — and whose
    parent's carried sections hold the parent's own marker — is still generation 2, so it is never
    sized again."""
    from beeverforge.runtime.temporal import activities as acts

    child = {"title": "Handle Split generation: 1 parsing",
             "objective": "Parse the line\n_Split generation: 1_\nas text.",
             "criteria": ["_Split generation: 1_ is read back"]}
    parent = acts._child_body({"title": "p", "objective": "o", "criteria": ["c"]}, "#101", 1, 2,
                              generation=1)
    carried = ("", [("Out of scope", parent)])
    title = "Rework (a) [auto-split of #102]"
    for body in (acts._child_body(child, "#102", 1, 2, generation=2),
                 acts._child_body(child, "#102", 1, 2, generation=2, carried=carried),
                 acts._child_body(child, "#102", 1, 2, generation=2, front={})):
        assert acts._split_generation(title, body) == 2, body
    # a person's text after the marker leaves it unread: the card is treated as spent, never re-sized
    spent = acts._child_body(child, "#102", 1, 2, generation=1) + "\n\nA note: Split generation: 1"
    assert acts._split_generation(title, spent) == 2


def _a_split_of_a_split(*, grandchild_closed: tuple[bool | None, ...], link: bool = True):
    """#1 split into #2 and #3; #2 split once more into #4 and #5. `grandchild_closed` is, for #4
    and #5: None open, True delivered, False closed without delivery. #3 is delivered."""
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.testing.local_flow import InMemoryTracker

    tracker = InMemoryTracker()
    tracker._n = 0
    root = tracker.create("Rework")
    kids = [tracker.create(acts._child_title("Rework", i, root)) for i in range(2)]
    grand = [tracker.create(acts._child_title(tracker._tickets["2"]["title"], i, kids[0]))
             for i in range(2)]
    for parent, refs in ((root, kids), (kids[0], grand)):
        tracker.close_ticket(parent, "split", delivered=False)
        if link:
            for ref in refs:
                tracker.link_child(parent, ref)
    tracker.close_ticket(kids[1], "coded")
    for ref, closed in zip(grand, grandchild_closed, strict=True):
        if closed is not None:
            tracker.close_ticket(ref, "coded" if closed else "withdrawn", delivered=closed)
    return tracker


def test_a_wait_on_a_split_card_is_on_its_work_down_every_generation():
    """THE RULE BEHIND THE ORDER: a wait on a card closed because it was split is a wait on the
    cards split from it, recursively — held while one is open, over when all are delivered, dead
    when one was closed without delivery and not split. A card that was not split: no answer."""
    from beeverforge.runtime.temporal import activities as acts

    def work(tracker, ref="#1", beside=None):
        return acts._the_work_of_a_split_card(tracker, ref, tracker.get_ticket(ref), beside=beside)

    assert work(_a_split_of_a_split(grandchild_closed=(True, None))) == "open"
    assert work(_a_split_of_a_split(grandchild_closed=(None, True))) == "open"
    assert work(_a_split_of_a_split(grandchild_closed=(True, True))) == "delivered"
    assert work(_a_split_of_a_split(grandchild_closed=(False, True))) == "dead"
    assert work(_a_split_of_a_split(grandchild_closed=(True, True)), "#3") is None
    # a tracker that could not link the children: the open ones in the column the scan read are
    # found by the split's titles, at no read of their own
    unlinked = _a_split_of_a_split(grandchild_closed=(True, None), link=False)
    column = {"5": unlinked.get_ticket("#5")}
    assert work(unlinked, "#2", beside=column) == "open"
    assert work(unlinked, "#2") is None


# ---- a wait follows a PRE-FLIGHT split only, and reads what it must, once (#1147) ---------------

class _CountingTracker:
    """An InMemoryTracker that counts its card reads."""

    def __init__(self, tracker):
        self._t, self.reads = tracker, []

    def __getattr__(self, name):
        return getattr(self._t, name)

    def get_ticket(self, ref):
        self.reads.append(str(ref))
        return self._t.get_ticket(ref)


def _withdrawn_epic(*, subs_closed: bool):
    """#1 an epic with two ordinary sub-issues (#2, #3) natively linked, closed as not planned by a
    person — never split by pre-flight."""
    from beeverforge.testing.local_flow import InMemoryTracker

    tracker = InMemoryTracker()
    tracker._n = 0
    epic = tracker.create("Payments epic")
    subs = [tracker.create("Refunds"), tracker.create("Chargebacks")]
    for ref in subs:
        tracker.link_child(epic, ref)
        if subs_closed:
            tracker.close_ticket(ref, "done")
    tracker.close_ticket(epic, "withdrawn", delivered=False)
    return tracker


def _pickup(monkeypatch, tracker, waiter_title="Waiter", waits_on="#1", beside=()):
    """The REAL pickup filter over one card in TO-DO that waits on `waits_on`, for a project that
    declares no size rule; `beside` are the other cards the scan read in the column, none of them
    admitted. Returns (started, what was said on the waiter)."""
    import asyncio

    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.testing.local_flow import _NoJobsRunning
    from beeverforge.util.bounded import BoundedDict

    project = Project(name="norule", repo_path="/work/norule",
                      tracker=ProviderRef(kind="github", repo="testbed/app"))
    monkeypatch.setattr(acts.ProjectRegistry, "get", lambda self, name: project)
    monkeypatch.setattr(acts.ProjectRegistry, "list", lambda self: [project])
    # what this process remembers (said waits, cards known not to be split) is per board: each
    # call here is a board of its own, so it starts with none
    monkeypatch.setattr(acts, "_WAITS_SAID", BoundedDict(1000))
    monkeypatch.setattr(acts, "_NOT_A_SPLIT", BoundedDict(1000), raising=False)
    waiter = tracker.create(waiter_title, f"---\ndepends_on: ['{waits_on}']\n---\n## Objective\no\n",
                            column="TO-DO")
    todo = [waiter.lstrip("#")]
    column = [*(str(ref).lstrip("#") for ref in beside), *todo]
    read = {ref: tracker.get_ticket(ref) for ref in column}
    started = asyncio.run(acts._not_while_a_prerequisite_is_open(
        "norule", column, todo, read, tracker=tracker, engine=_NoJobsRunning()))
    said = [body for ref, body in tracker.comments if ref.lstrip("#") == waiter.lstrip("#")]
    return started, said


def test_a_withdrawn_card_with_ordinary_sub_issues_is_not_read_as_split(monkeypatch):
    """ONLY A PRE-FLIGHT SPLIT IS FOLLOWED: a card a person closed as not planned, whose native
    sub-issues are ordinary cards (no `[auto-split of #N]`), is a wait on a card closed without
    delivery as before #1147 — whether its sub-issues are open or delivered — and is said to be
    one. Such a wait HOLDS the card until a person says what it waits for
    (`runtime/predecessors.py`): it is never started without what it needed, and never once the
    sub-issues ship."""
    from beeverforge.runtime.temporal import activities as acts

    for closed in (False, True):
        tracker = _withdrawn_epic(subs_closed=closed)
        assert acts._the_work_of_a_split_card(tracker, "#1", tracker.get_ticket("#1")) is None
        started, said = _pickup(monkeypatch, tracker)
        assert started == [], (closed, said)
        assert any("closed without being delivered" in b for b in said), said
        assert not any("split into other cards" in b for b in said), said


def test_a_wait_on_a_card_split_once_is_a_wait_on_its_parts(monkeypatch):
    """A CARD THAT WAS SPLIT IS DELIVERED WHEN EVERY PART OF IT IS (`runtime/predecessors.py`),
    with or without a size rule: #1 split into #2 and #3, a card that waits on #1 is held with #3
    still open and is told #1 was split into other cards — never that it was closed without
    delivery, which a split is not — and one that waits on it once #3 is delivered starts."""
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.testing.local_flow import InMemoryTracker

    tracker = InMemoryTracker()
    tracker._n = 0
    root = tracker.create("Rework")
    parts = [tracker.create(acts._child_title("Rework", i, root)) for i in range(2)]
    for ref in parts:
        tracker.link_child(root, ref)
    tracker.close_ticket(root, "split", delivered=False)
    tracker.close_ticket(parts[0], "coded")
    started, said = _pickup(monkeypatch, tracker, waiter_title="Waiter")
    assert started == [], said
    assert any("split into other cards" in b for b in said), said
    assert not any("without being delivered" in b for b in said), said
    tracker.close_ticket(parts[1], "coded")
    started, said = _pickup(monkeypatch, tracker, waiter_title="Later waiter")
    assert started == ["5"], said


def test_a_re_split_child_no_link_names_the_parts_of_holds_by_the_ones_in_the_column(monkeypatch):
    """A TRACKER THAT COULD NOT LINK THE PARTS (#1147): #2 was split once more into #4 and #5 and
    nothing links them to it. A card that waits on #2 is still held by its work — the open part
    the scan's column already read is found by the split's title — and is told #2 was split,
    never that it was closed without delivery."""
    unlinked = _a_split_of_a_split(grandchild_closed=(True, None), link=False)
    unlinked._tickets["5"]["column"] = "TO-DO"
    started, said = _pickup(monkeypatch, unlinked, waits_on="#2", beside=("5",))
    assert started == [], said
    assert any("split into other cards" in b for b in said), said
    assert not any("without being delivered" in b for b in said), said


def test_a_withdrawn_card_with_ordinary_sub_issues_costs_one_read_each_once():
    """THE READ COST IS BOUNDED: a withdrawn card whose children are not a split costs one read per
    child on the first poll that asks, and none after it in this process; a child the column
    already read costs none."""
    from beeverforge.runtime.temporal import activities as acts

    tracker = _CountingTracker(_withdrawn_epic(subs_closed=False))
    card = tracker._t.get_ticket("#1")
    assert acts._the_work_of_a_split_card(tracker, "#1", card, project="cost-a") is None
    assert sorted(tracker.reads) == ["#2", "#3"]
    tracker.reads.clear()
    assert acts._the_work_of_a_split_card(tracker, "#1", card, project="cost-a") is None
    assert tracker.reads == []
    # a child the scan's column read already holds is not read again
    fresh = _CountingTracker(_withdrawn_epic(subs_closed=False))
    beside = {"2": fresh._t.get_ticket("#2")}
    assert acts._the_work_of_a_split_card(fresh, "#1", card, beside=beside, project="cost-b") is None
    assert fresh.reads == ["#3"]


def test_a_second_generation_split_repeated_creates_nothing_twice():
    """A SPLIT REPEATED (a retry of the activity) reuses what the first pass made, for a child split
    once more as for the card: the same grandchildren, no new card."""
    run = _run_with_an_over_sized_child(repeat_splits=True)
    detail = "\n".join(f"    tick {t}: #{i} → {v} ({d})" for t, i, v, d in run.trace)
    assert run.tracker.children_of("#101") == ["#102", "#103", "#104"], detail
    assert run.tracker.children_of("#102") == ["#105", "#106"], detail
    assert len(run.tracker._tickets) == 6, detail
    assert run.repeated == ["101", "102"], detail


def test_the_generation_marker_survives_each_trackers_body_conversion():
    """THE MARKER AS EACH ROW READS IT BACK. What the factory writes reads back as written on Jira
    (`_adf` → `_text`) and Azure Boards (markdown, unescaped); a body a person saved in the vendor's
    editor comes back with the emphasis as a mark (Jira), as html (Azure) or escaped — and the
    generation is still read, from the last line and nowhere else."""
    from beeverforge.adapters.tracker.azure_devops import description_text
    from beeverforge.adapters.tracker.jira import JiraTracker
    from beeverforge.runtime.temporal import activities as acts

    title = "Rework (a) [auto-split of #1]"
    body = acts._child_body({"title": "t", "objective": "o", "criteria": ["c"]}, "#1", 1, 2,
                            generation=1)
    edited_on_jira = {"type": "doc", "version": 1, "content": [
        {"type": "paragraph", "content": [{"type": "text", "text": "## Objective"}]},
        {"type": "paragraph", "content": [
            {"type": "text", "text": "Split generation: 1", "marks": [{"type": "em"}]}]}]}
    for read_back in (JiraTracker._text(JiraTracker._adf(body)),
                      description_text(body, "markdown"),
                      JiraTracker._text(edited_on_jira),
                      description_text("<p>o</p><p><em>Auto-split from #1</em></p>"
                                       "<p><em>Split generation: 1</em></p>", "html"),
                      body.replace("_Split generation: 1_", "\\_Split generation: 1\\_"),
                      body.replace("_Split generation: 1_", "*Split generation: 1*") + "\n\n"):
        assert acts._split_generation(title, read_back) == 1, read_back[-80:]
    # still the last line alone: a sentence that only names a generation is not the marker
    assert acts._split_generation(title, body + "\nWe discussed Split generation: 1 today") == 2
