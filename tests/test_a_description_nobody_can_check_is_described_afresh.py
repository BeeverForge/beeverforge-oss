"""A machine's description nobody can check against the code is described afresh, once.

MEASURED ON A REAL BUNDLE (2026-12-15): a map of 35 modules, 91 descriptions, all machine drafts.
66 `fresh`, 25 `unverifiable` — their sources carry no fingerprint: they were written before
fingerprints existed — none broken, no twins. Of the 25, 3 were the ONLY description of their
module; 22 spanned two to six modules, each of which already had a fresh one-module description.
The renewal owed a pass only to a description that no longer matches the code (`stale`,
`missing`), so the 25 were never replaced, and every reader was handed them marked unverified:
round after round, descriptions nobody can check against the code.

THE BAR. No reader is handed a description nobody can check against the code, and nothing a reader
needs is lost. So, in the one rule that chooses what a round authors and removes
(`identity.settle`):
  1. an unverifiable machine draft is owed like a broken one: the module it alone describes is
     described afresh, once, with fingerprints, and it is replaced when the new one is written —
     never removed before (a pass that fails, or no agent, removes nothing);
  2. one that spans several modules goes when every module it spans has a fresh description newer
     than it, with no agent pass — exactly the rule a broken one that spans several follows;
  3. ONCE: a description the platform's own pass wrote (it records its module, and the pass that
     records it records the fingerprints) is not owed again for being unverifiable — a pass whose
     citations did not anchor writes the module's directory as its source, and a second pass would
     come to the same, paid for every round;
  4. a person's (`human:`, no author at all, `stable`, `deprecated`) is never touched.
"""

from __future__ import annotations

import pytest

from beeverforge.knowledge import identity
from beeverforge.knowledge.check import FRESH, UNVERIFIABLE, check_concepts
from beeverforge.knowledge.okf import read_concepts, read_manifest
from beeverforge.onboarding.renew import STALE_GAP, renew_concepts
from tests.test_a_module_has_one_description import (
    _LATER,
    _NOW,
    _PROJECT,
    _about,
    _bundle,
    _files,
    _fps,
    _harness,
    _machine,
    _no_harness,
    _repo,
)

_NEXT = "2026-03-02T00:00:00+00:00"
NO_FINGERPRINTS: dict[str, str] = {}


def _verdicts(bundle, repo) -> dict[str, str]:
    return {c.title: c.verdict for c in check_concepts(bundle, repo).concepts}


# ── 1. the only description of its module ───────────────────────────────────────────────────────

def test_THE_MEASUREMENT_the_only_description_of_a_module_nobody_can_check_is_described_afresh(
        tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    fps = _fps(repo)
    bundle = _bundle(tmp_path, [
        _machine("Billing, before fingerprints", "billing/rules.py", fps=NO_FINGERPRINTS),
        _machine("Shipping", "shipping/rules.py", fps=fps, module="shipping", at=_LATER)])
    assert _verdicts(bundle, repo)["Billing, before fingerprints"] == UNVERIFIABLE
    asked = _harness(monkeypatch, {"billing": _about("billing", "Charging")})

    got = renew_concepts(_PROJECT, bundle, repo, commit="c2", generated_at=_NOW)

    assert len(asked) == 1 and "`billing`" in asked[0], "one pass, for the module it describes"
    assert _verdicts(bundle, repo) == {"Charging": FRESH, "Shipping": FRESH}, (
        "replaced by a description written with fingerprints, in the same publish")
    assert got.rewritten == 1 and got.removed == 1 and got.wrote
    assert "unverifiable" in got.summary(), got.summary()


def test_it_is_never_removed_before_the_new_one_is_written(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    bundle = _bundle(tmp_path, [
        _machine("Billing, before fingerprints", "billing/rules.py", fps=NO_FINGERPRINTS)])
    before = _files(bundle)
    _harness(monkeypatch, {"billing": None})

    got = renew_concepts(_PROJECT, bundle, repo, commit="c2", generated_at=_NOW)

    assert _files(bundle) == before, "a refused pass must never become data loss"
    assert (got.rewritten, got.removed, got.left) == (0, 0, 1)
    [gap] = [g for g in read_manifest(bundle).gaps if g.kind == STALE_GAP]
    assert "cannot be checked" in gap.detail and "no longer matches" not in gap.detail, gap.detail
    assert gap.path == "billing/rules.py"


def test_with_no_agent_nothing_is_removed(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    bundle = _bundle(tmp_path, [
        _machine("Billing, before fingerprints", "billing/rules.py", fps=NO_FINGERPRINTS)])
    before = _files(bundle)
    _no_harness(monkeypatch)

    renew_concepts(_PROJECT, bundle, repo, commit="c2", generated_at=_NOW)

    assert _files(bundle) == before


def test_once_a_pass_wrote_the_module_it_is_not_owed_again_even_when_unverifiable(
        tmp_path, monkeypatch):
    """The pass's citation does not anchor, so it writes the module's directory as its source: a
    description nobody can check either — but the platform's own, and a second pass would come to
    the same. It is not owed again, and the first one is gone."""
    repo = _repo(tmp_path)
    bundle = _bundle(tmp_path, [
        _machine("Billing, before fingerprints", "billing/rules.py", fps=NO_FINGERPRINTS)])
    uncited = {"type": "service", "title": "Charging", "what_it_does": "Charges.",
               "business_rules": [{"text": "it returns", "cites": ["billing/rules.py:99"]}]}
    asked = _harness(monkeypatch, {"billing": uncited})

    renew_concepts(_PROJECT, bundle, repo, commit="c2", generated_at=_NOW)
    assert _verdicts(bundle, repo) == {"Charging": UNVERIFIABLE}
    renew_concepts(_PROJECT, bundle, repo, commit="c3", generated_at=_NEXT)

    assert len(asked) == 1, "described afresh ONCE, never once a round"
    assert [c.title for c in read_concepts(bundle)] == ["Charging"]


# ── 2. one that spans several modules ────────────────────────────────────────────────────────────

def test_one_spanning_modules_each_described_afresh_goes_with_no_agent_pass(tmp_path,
                                                                           monkeypatch):
    repo = _repo(tmp_path)
    fps = _fps(repo)
    bundle = _bundle(tmp_path, [
        _machine("Both, before fingerprints", "billing/rules.py", "shipping/rules.py",
                 fps=NO_FINGERPRINTS),
        _machine("Billing", "billing/rules.py", fps=fps, module="billing", at=_LATER),
        _machine("Shipping", "shipping/rules.py", fps=fps, module="shipping", at=_LATER)])
    asked = _harness(monkeypatch, {"billing": _about("billing", "Should not be asked"),
                                   "shipping": _about("shipping", "Should not be asked")})

    got = renew_concepts(_PROJECT, bundle, repo, commit="c2", generated_at=_NOW)

    assert asked == [], "every module it spans is described afresh: no agent pass"
    assert sorted(c.title for c in read_concepts(bundle)) == ["Billing", "Shipping"]
    assert got.removed == 1 and got.wrote


def test_one_spanning_a_module_with_no_fresh_description_waits_for_that_module(tmp_path,
                                                                              monkeypatch):
    repo = _repo(tmp_path)
    fps = _fps(repo)
    bundle = _bundle(tmp_path, [
        _machine("Both, before fingerprints", "billing/rules.py", "shipping/rules.py",
                 fps=NO_FINGERPRINTS),
        _machine("Billing", "billing/rules.py", fps=fps, module="billing", at=_LATER)])
    asked = _harness(monkeypatch, {"billing": _about("billing", "Should not be asked"),
                                   "shipping": _about("shipping", "Dispatch")})

    renew_concepts(_PROJECT, bundle, repo, commit="c2", generated_at=_NOW)

    assert len(asked) == 1 and "`shipping`" in asked[0], "only the module it still needs"
    assert sorted(c.title for c in read_concepts(bundle)) == ["Billing", "Dispatch"]


def test_one_spanning_modules_described_only_before_it_is_kept_until_they_are_described_afresh(
        tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    fps = _fps(repo)
    bundle = _bundle(tmp_path, [
        _machine("Both, before fingerprints", "billing/rules.py", "shipping/rules.py",
                 fps=NO_FINGERPRINTS, at=_LATER),
        _machine("Billing", "billing/rules.py", fps=fps, module="billing"),
        _machine("Shipping", "shipping/rules.py", fps=fps, module="shipping")])
    _no_harness(monkeypatch)

    renew_concepts(_PROJECT, bundle, repo, commit="c2", generated_at=_NOW)

    assert "Both, before fingerprints" in {c.title for c in read_concepts(bundle)}, (
        "its modules' fresh descriptions are OLDER than it: what it adds is not known to be there")


# ── 4. a person's ────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("by, status", [("human:ana", "draft"), ("", "draft"),
                                        ("machine:backfill", "stable"),
                                        ("machine:backfill", "deprecated")],
                         ids=["a-persons", "no-author", "verified", "retired"])
def test_a_persons_description_nobody_can_check_is_never_touched(tmp_path, monkeypatch, by,
                                                                  status):
    repo = _repo(tmp_path)
    fps = _fps(repo)
    bundle = _bundle(tmp_path, [
        _machine("Billing, as a person wrote it", "billing/rules.py", fps=NO_FINGERPRINTS,
                 by=by, status=status),
        _machine("Both", "billing/rules.py", "shipping/rules.py", fps=NO_FINGERPRINTS, by=by,
                 status=status),
        _machine("Billing", "billing/rules.py", fps=fps, module="billing", at=_LATER),
        _machine("Shipping", "shipping/rules.py", fps=fps, module="shipping", at=_LATER)])
    before = _files(bundle)
    asked = _harness(monkeypatch, {"billing": _about("billing", "Should not be asked")})

    renew_concepts(_PROJECT, bundle, repo, commit="c2", generated_at=_NOW)

    assert asked == [] and _files(bundle) == before


# ── the rule itself ──────────────────────────────────────────────────────────────────────────────

def test_the_rule_owes_the_only_description_and_removes_the_spanning_ones(tmp_path):
    """The measured shape, small: what `settle` decides before any pass."""
    repo = _repo(tmp_path)
    (repo / "ledger").mkdir()
    (repo / "ledger" / "book.py").write_text("def post():\n    return 1\n", encoding="utf-8")
    fps = _fps(repo)
    bundle = _bundle(tmp_path, [
        _machine("Ledger, before fingerprints", "ledger/book.py", fps=NO_FINGERPRINTS),
        _machine("Both, before fingerprints", "billing/rules.py", "shipping/rules.py",
                 fps=NO_FINGERPRINTS),
        _machine("Billing", "billing/rules.py", fps=fps, module="billing", at=_LATER),
        _machine("Shipping", "shipping/rules.py", fps=fps, module="shipping", at=_LATER)])
    concepts = read_concepts(bundle)
    verdicts = {c.file: c.verdict for c in check_concepts(bundle, repo).concepts}

    plan = identity.settle(concepts, verdicts, ["billing", "shipping", "ledger"])

    by_title = {c._file: c.title for c in concepts}
    assert [by_title[f] for f in plan.remove] == ["Both, before fingerprints"]
    assert plan.author == ("ledger",)
    [kept] = plan.kept
    assert kept.title == "Ledger, before fingerprints" and kept.owed == ("ledger",)
