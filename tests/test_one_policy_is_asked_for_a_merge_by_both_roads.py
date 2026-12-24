"""The factory's own merge and the Tech Lead's session ask ONE policy, and a hold of it is named.

WHAT WAS WRONG. The session's `merge` asked nothing of the project: not `merge_policy: human`, not a
criterion a person said they verify by hand, not a risk, not a check the builder loosened, not a
review that rejected. Each of those is a person's, and the session let the change in. And a hold the
policy made was said as "the project's merge policy leaves this merge to a person" whatever it was.

THE RULE: `merge_policy.first_hold` is the one function; `should_auto_merge` is "it names nothing",
and the session's merge is refused with the name of what holds it.
"""
# ruff: noqa: F811 — `floor` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from beeverforge.contracts import AcceptanceCheck, Manifest, ReviewResult, RunResult
from beeverforge.contracts.run import MergeHold, ValidationResult
from beeverforge.orchestrator import merge_policy, risk
from beeverforge.policy.profiles import resolve_profile
from beeverforge.product.voice import _pick
from beeverforge.review import holds
from beeverforge.review.verdict import of_result
from beeverforge.runtime import merge_asked
from beeverforge.runtime.temporal import view
from beeverforge.techlead import comments
from tests.a_techlead_session import CLEAR, HEAD, Floor, floor, git_bed  # noqa: F401
from tests.test_the_tech_leads_tools_merge_only_what_is_safe_and_was_read import _merge, _ready
from tests.the_tree_read_once import parsed

RED = ValidationResult(name="lint", command="ruff", exit_code=1, passed=False)
REJECTED = ReviewResult(decision="rejected", score=20, summary="no")
UNMET = ReviewResult(decision="rejected", score=20, summary="no", acceptance=[
    AcceptanceCheck(criterion="a", status="passed"), AcceptanceCheck(criterion="b", status="failed")])
NOTHING_RAN = ReviewResult(decision="approved", score=90, summary="", evidence_checked=True,
                           acceptance=[AcceptanceCheck(criterion="a", status="passed"),
                                       AcceptanceCheck(criterion="b", status="unknown")])
#: one criterion read and met, the second as the case says
PLAN = {"criteria": ["the list names each rule", "a person sees the export"],
        "review": ReviewResult(decision="approved", score=90, summary="", acceptance=[
            AcceptanceCheck(criterion="1. the list names each rule", status="passed")])}
BY_READING = "; to release it: a person reads the change and merges it"
HIGH = {"components": {"billing": {"path": "billing/", "stack": "python", "risk": "high"}}}

#: `(kind, the manifest's, the result's, what the sentence says)`: every hold of the policy
HOLDS = [
    ("policy", {"merge_policy": "human"}, {}, "leaves every merge to a person"),
    ("checks", {}, {"validations": [RED]}, "did not all pass (lint)"),
    ("checks", {}, {"validations": []}, "none of the project's own checks ran"),
    ("rejected", {"review_mode": "blocking"}, {"review": REJECTED}, "rejected the change"),
    ("not-met", {"review_mode": "blocking"}, {"review": UNMET}, "1 of its 2 criteria not met"),
    ("not-met", {}, {**PLAN, "proofs": ["reading", "reading"], "review": ReviewResult(
        decision="approved", score=1, summary="", acceptance=[
            AcceptanceCheck(criterion="1. the list names each rule", status="passed"),
            AcceptanceCheck(criterion="2. a person sees the export", status="failed")])},
     "1 of its 2 criteria not met (2)"),
    ("by-hand", {}, {**PLAN, "proofs": ["reading", "manual-verify"]},
     "1 of its 2 criteria passed, and a person has to verify by hand: 2"),
    ("not-proven", {}, {**PLAN, "proofs": ["reading", "reading"]},
     "1 of its 2 criteria have no proof that they work (2)"),
    ("not-verified", {}, {"review": NOTHING_RAN}, "2 of its 2 criteria were checked by nothing"),
    ("review-unread", {}, {"review": ReviewResult(
        decision="rejected", score=0, summary="", pause_reason="rate_limit")}, "did not finish"),
    ("suppression", {}, {"added_suppressions": ["noqa", "pragma: no cover"]},
     "ignore a real error (noqa)"),
    ("suppression-unread", {}, {"added_suppressions": ["pragma: no cover"], "review": None},
     "takes code out of a check (pragma: no cover)"),
    ("loosened", {}, {"checks_loosened": ["`E501` ignored in `pyproject.toml`"]},
     "loosens the project's own checks (`E501` ignored"),
    ("risk", HIGH, {"touched_components": ["billing"]}, "high risk, or described by nobody (bill"),
    ("risk", HIGH, {"undeclared_paths": ["x/y.py"], "undeclared_count": 1}, "(x/y.py)"),
    ("protected", {}, {"protected_hits": [f"p{n}" for n in range(6)]},
     "protected file (p0, p1, p2, p3 (+2))"),
    ("floor", {}, {"floor_unreadable": True}, "list of protected files could not be read"),
    ("diff", {}, {"diff_unreadable": True}, "which files it changes could not be read"),
    ("tests", {}, {"test_census_before": 9, "test_census_after": 8}, "fewer of the project's tests"),
    ("class", {"profile": "regulated", "components": {"a": {"path": "a/", "stack": "python"}}},
     {"touched_components": ["a"]}, "class (regulated)"),
    ("knowledge", {"okf_gate": "enforce"}, {"knowledge_stance": "dark"}, "does not cover"),
    ("look", {}, {"preview_required": True}, "see it running"),
]
CASES = pytest.mark.parametrize("kind,manifest,result,says", HOLDS,
                                ids=[f"{n}-{h[0]}" for n, h in enumerate(HOLDS)])


def _made(manifest: dict, result: dict) -> tuple[Manifest, RunResult]:
    return Manifest(**{"merge_policy": "auto", **manifest}), RunResult(**{**CLEAR, **result})


@pytest.fixture
def a_class(monkeypatch):
    """A class of project that sends a change of normal risk to a person."""
    from beeverforge.policy import profiles

    class Regulated:
        name = "regulated"

        def requires_human(self, level):
            return level is not None

    monkeypatch.setattr(profiles, "resolve_profile",
                        lambda name, **_k: Regulated() if name else None)


# ── the one function ───────────────────────────────────────────────────────────────────────────

@CASES
def test_each_hold_is_named_by_the_policy_and_worded_in_both_languages(kind, manifest, result, says,
                                                                       a_class):
    from beeverforge.policy import profiles

    made, change = _made(manifest, result)
    profile = profiles.resolve_profile(made.profile)
    hold = merge_policy.hold_of(made, change, profile=profile)

    assert hold is not None and hold.kind == kind
    assert merge_policy.should_auto_merge(made, change, profile=profile) is False
    assert says in holds.said(hold, "en"), holds.said(hold, "en")
    assert holds.said(hold, "pt-BR") not in ("", holds.said(hold, "en"))


def test_a_change_nothing_holds_is_merged_by_both(floor):
    made, change = _made({}, {})
    assert merge_policy.hold_of(made, change) is None
    assert merge_policy.should_auto_merge(made, change) is True
    card = _ready(floor)
    text, refused = _merge(floor, card)
    assert not refused, text


def test_every_name_the_policy_can_answer_has_words():
    """The names are read off the function itself: a new hold with no words fails here."""
    tree = parsed(Path(merge_policy.__file__))
    body = next(n for n in ast.walk(tree) if getattr(n, "name", "") == "first_hold")
    named = {n.value.value for n in ast.walk(body)
             if isinstance(n, ast.Return) and isinstance(n.value, ast.Constant)} - {""}
    assert named - {"plan"} <= set(holds.KINDS), named - set(holds.KINDS)
    for kind in (*holds.KINDS, *holds.OF_A_SESSION):
        for language in ("en", "pt-BR"):
            said = holds.said(MergeHold(kind=kind, what=["x"], n=1, total=2), language)
            assert said and not said.startswith("merge.held") and "{" not in said, (kind, said)


def test_nothing_is_said_of_no_hold_or_of_a_name_nobody_knows():
    assert holds.said(None) == "" and holds.said({"kind": "a name from a later version"}) == ""


def test_what_a_session_is_handed_holds_everything_the_policy_reads():
    """Read off the functions: a field one of them reads and the session is not handed would be
    asked of its default, which holds nothing."""
    read = set()
    for module, names in ((merge_policy, ("first_hold", "hold_of", "plan_of", "verified_in_its_kind",
                                          "what_a_reading_after_a_pass_leaves_out")),
                          (risk, ("of_attempt",))):
        for node in ast.walk(parsed(Path(module.__file__))):
            if getattr(node, "name", "") in names:
                read |= {a.attr for a in ast.walk(node) if isinstance(a, ast.Attribute)
                         and isinstance(a.value, ast.Name) and a.value.id == "result"}
                read |= {c.args[1].value for c in ast.walk(node) if isinstance(c, ast.Call)
                         and getattr(c.func, "id", "") == "getattr"}
    read = read - {"all_passed"}        # a property of `validations`, which is handed
    assert len(read) > 15, read
    assert read <= set(RunResult(**CLEAR).what_the_policy_reads()), (
        read - set(RunResult(**CLEAR).what_the_policy_reads()))


# ── the session's merge ────────────────────────────────────────────────────────────────────────

@CASES
def test_the_sessions_merge_is_refused_on_each_and_is_told_which(floor, a_class, kind, manifest,
                                                                 result, says):
    card = _ready(floor)
    floor.manifest, floor.change = _made(manifest, result)
    if kind == "diff":
        # ADR-0003: a diff hold is decided again on what the Tech Lead reads NOW. Refused here
        # only because that reading, too, finds nothing — by the same "could not be read" road
        # every other unread fact takes (limits.before_merge), never the policy's stale word alone
        floor.forge.files = None
        text, refused = _merge(floor, card)
        assert refused and not floor.acts("merge") and "could not be read" in text
        return

    text, refused = _merge(floor, card)

    assert refused and not floor.acts("merge")
    assert says in text and "ask_person" in text, text
    assert ("`give_back`" in text) is (kind in {
        "checks", "rejected", "not-met", "not-proven", "not-verified", "suppression",
        "suppression-unread", "loosened"}), text


def test_a_change_no_job_watches_is_not_merged(floor, monkeypatch):
    card = _ready(floor)
    monkeypatch.setattr("beeverforge.roles.techlead_tools._as_read", lambda desk, ref: {})
    text, refused = _merge(floor, card)
    assert refused and "no job watches the change" in text and not floor.acts("merge")


@pytest.mark.parametrize("manifest,result,says", [
    ({}, {"test_census_before": 9, "test_census_after": 9}, "were not counted again"),
    ({"okf_gate": "enforce"}, {"knowledge_stance": "green"}, "was not read again")])
def test_what_a_reading_after_a_pass_did_not_measure_holds_the_session(floor, manifest, result,
                                                                      says):
    """The reading of a new head counts no tests and reads no stance: what was measured on the head
    before says nothing of this one."""
    card = _ready(floor)
    floor.manifest, floor.change = _made(manifest, result)
    floor.after_a_pass = True
    text, refused = _merge(floor, card)
    assert refused and says in text and not floor.acts("merge")

    floor.after_a_pass = False
    text, refused = _merge(floor, card, turn="m2")
    assert not refused, text


def test_a_policy_that_cannot_be_read_leaves_the_merge_to_a_person(monkeypatch):
    from types import SimpleNamespace

    from beeverforge.runtime import card_repo
    from beeverforge.techlead import sight

    # the project's own repository, which the board names for a bare number
    monkeypatch.setattr(card_repo, "_kept_beside_the_card", lambda project, bare: "")
    project = SimpleNamespace(name="p", forge=SimpleNamespace(repo="o/p"),
                              tracker=SimpleNamespace(repo="o/p"))

    def unreadable(project):
        raise RuntimeError("the repository did not answer")

    monkeypatch.setattr(sight, "_manifest_of", unreadable)
    hold = merge_asked.what_holds(project, RunResult(**CLEAR), after_a_pass=False)
    assert hold == MergeHold(kind="policy-unread")

    monkeypatch.setattr(sight, "_manifest_of", lambda project: Manifest(merge_policy="auto"))
    assert merge_asked.what_holds(project, RunResult(**CLEAR), after_a_pass=False) is None
    hold = merge_asked.what_holds(project, RunResult(**CLEAR), after_a_pass=False,
                                  manifest=Manifest(merge_policy="auto", profile="no-such-class"))
    assert hold == MergeHold(kind="policy-unread")


# ── the words a person reads, on either road ───────────────────────────────────────────────────

def _held(manifest: dict, result: dict) -> dict:
    made, change = _made(manifest, result)
    change.held_by = merge_policy.hold_of(made, change, profile=resolve_profile(None))
    return of_result(change)


def test_the_reply_on_a_held_card_names_what_holds_it():
    words = _pick(comments._SAID, "en")
    review = _held({}, {"protected_hits": ["ci.yml"]})
    assert comments._the_reviews_reason(review, words, "en") == (
        "it changes a protected file (ci.yml)" + BY_READING)
    assert "arquivo protegido (ci.yml)" in comments._the_reviews_reason(
        review, _pick(comments._SAID, "pt-BR"), "pt-BR")
    # …and the criteria are counted, as they were, when they are what holds it
    by_hand = _held({}, {"proofs": ["reading", "manual-verify"], "criteria": ["a", "b"],
                         "review": ReviewResult(
                             decision="approved", score=1, summary="", evidence_checked=True,
                             acceptance=[
                                 AcceptanceCheck(criterion="1. a", status="passed",
                                                 proof="reading"),
                                 AcceptanceCheck(criterion="2. b", status="unknown",
                                                 proof="manual-verify")])})
    assert comments._the_reviews_reason(by_hand, words, "en") == (
        "1 of 2 criteria passed; criterion 2 waits for a person to verify it by hand")
    # …a review that only informs is not what holds it, though it rejected
    advisory = _held({"review_mode": "advisory"}, {"review": REJECTED, "diff_unreadable": True})
    assert comments._the_reviews_reason(advisory, words, "en") == (
        "which files it changes could not be read" + BY_READING)


def test_a_hold_of_the_plan_its_review_does_not_count_is_still_named():
    words = _pick(comments._SAID, "en")
    review = _held({}, {"proofs": ["test"], "criteria": ["a"], "named_tests": []})
    assert review["held_by"]["kind"] == "not-proven"
    assert comments._the_reviews_reason(review, words, "en") == (
        "1 of its 1 criteria have no proof that they work (1); to release it: a check the project "
        "runs executes what is unproven, or a person merges it")


def test_the_jobs_page_names_what_holds_it():
    held = _held({}, {"floor_unreadable": True})
    assert view._why("pr_open", {"review": held}) == (
        f"Handed to a person: the list of protected files could not be read{BY_READING}.")
    assert view._why("pr_open", {"held_by": held["held_by"]}) == (
        f"Handed to a person: the list of protected files could not be read{BY_READING}.")
    # a suppression and a rejection keep the longer words the page has for them
    supp = _held({}, {"added_suppressions": ["noqa"]})
    assert "[noqa]" in view._why("pr_open", {"review": supp, "added_suppressions": ["noqa"]})
    rejected = _held({"review_mode": "blocking"}, {"review": REJECTED})
    assert "REJECTED" in view._why("pr_open", {"review": rejected})
    # …and a job from before the name says what it said
    assert "merge policy requires a human" in view._why("pr_open", {"review": {}})


def test_a_result_nothing_holds_names_nothing():
    assert "held_by" not in of_result(RunResult(**CLEAR))
