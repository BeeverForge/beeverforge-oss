"""Intake classification and the teaching answer (#33 slice 7, holes 5 and 6).

A message was a broken promise (`[[DEFEITO`) or a wish (`[[PEDIDO]]`) — or the system WORKING AS
DESIGNED, which had no shape: the role registered a defect that was not one, or argued a wish
nobody had. `[[USO: <concept file>; REQ-<n>]]` is the third reading, and the reply that carries
it TEACHES: how it works today, the file that does it, the requirement that promises it. Every
reading names its evidence (`[[EVIDENCIA]]`), and `product/reading.py` does the half a model
cannot: it checks that evidence against the bundle (present? fresh?) and the corpus (does the
requirement exist?) and BOUNDS the confidence a person is shown — `baixa` for nothing checkable,
`média` for a stale concept or a missing requirement, `alta` only when the evidence stands. The
case moves to `classified` when the role has read it.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from beeverforge.knowledge.contracts import Concept, ConceptSource, Gap, OkfManifest
from beeverforge.knowledge.okf import OKF_INDEX_FILE, write_okf
from beeverforge.product.reading import ALTA, BAIXA, MEDIA, bound, render_reading
from beeverforge.product.role import (
    ProductRole,
    Reading,
)

# ── the markers ─────────────────────────────────────────────────────────────────────────────────


# ── the bound ───────────────────────────────────────────────────────────────────────────────────

def _bundle(tmp_path: Path, *, stale: bool = False) -> Path:
    bundle = tmp_path / "bundle"
    concept = Concept(type="policy", title="Billing rules", description="d", what_it_does="w",
                      sources=[ConceptSource(repo="r", path="billing/rules.py", commit="c",
                                             fingerprint="f", lines="1-2")])
    gaps = [Gap(kind="stale", path="billing/rules.py",
                detail="'Billing rules' no longer matches the source and was not re-authored")] \
        if stale else []
    write_okf(bundle, manifest=OkfManifest(source_commit="c", gaps=gaps), concepts=[concept])
    (bundle / OKF_INDEX_FILE).write_text("# index\n", encoding="utf-8")
    return bundle


def _corpus(*numbers: int):
    return SimpleNamespace(by_number=lambda n: object() if n in numbers else None)


def test_evidence_that_stands_is_alta(tmp_path):
    got = bound(Reading(kind="misuse", concepts=["concepts/policy/billing-rules.md"],
                        requirements=[12]), bundle_dir=_bundle(tmp_path), corpus=_corpus(12))
    assert got.confidence == ALTA and got.bounded_by == ""
    assert got.verified == {"concepts": {"concepts/policy/billing-rules.md": "fresh"},
                            "requirements": {12: True}}


def test_a_concept_cited_by_title_is_found(tmp_path):
    got = bound(Reading(kind="misuse", concepts=["Billing rules"]), bundle_dir=_bundle(tmp_path),
                corpus=_corpus())
    assert got.confidence == ALTA


def test_a_stale_concept_bounds_it_to_media(tmp_path):
    got = bound(Reading(kind="misuse", concepts=["concepts/policy/billing-rules.md"]),
                bundle_dir=_bundle(tmp_path, stale=True), corpus=_corpus())
    assert got.confidence == MEDIA and "bytes that have since moved" in got.bounded_by


def test_a_missing_requirement_bounds_it_to_media(tmp_path):
    got = bound(Reading(kind="misuse", concepts=["Billing rules"], requirements=[99]),
                bundle_dir=_bundle(tmp_path), corpus=_corpus(12))
    assert got.confidence == MEDIA and "REQ-99 is not in the requirements" in got.bounded_by
    assert got.verified["requirements"] == {99: False}


def test_a_concept_not_in_the_bundle_is_baixa(tmp_path):
    got = bound(Reading(kind="misuse", concepts=["concepts/policy/ghost.md"]),
                bundle_dir=_bundle(tmp_path), corpus=_corpus())
    assert got.confidence == BAIXA and "`concepts/policy/ghost.md` is not in the bundle" in (
        got.bounded_by)


def test_nothing_cited_or_no_bundle_is_baixa_however_sure_the_model_sounded(tmp_path):
    assert bound(Reading(kind="defect"), bundle_dir=_bundle(tmp_path),
                 corpus=_corpus()).confidence == BAIXA
    got = bound(Reading(kind="misuse", concepts=["Billing rules"]), bundle_dir=None,
                corpus=_corpus())
    assert got.confidence == BAIXA and "no knowledge bundle" in got.bounded_by


def test_the_line_says_kind_confidence_and_what_it_stood_on(tmp_path):
    got = bound(Reading(kind="misuse", concepts=["Billing rules"], requirements=[12]),
                bundle_dir=_bundle(tmp_path, stale=True), corpus=_corpus(12))
    line = render_reading(got, language="pt-BR")
    assert line.startswith("leitura: funciona assim · confiança média · Billing rules (stale), REQ-12")
    assert render_reading(got, language="en").startswith("reading: working as designed")


# ── the module: bounded after the answer, caveat in the client's voice ─────────────────────────


# ── the case ────────────────────────────────────────────────────────────────────────────────────


def test_the_role_prompt_still_builds_with_nothing_new():
    """The reading changes what `answer()` asks for, not the standing prompt; a role built with
    nothing new still composes."""
    assert ProductRole(None)._prompt("x", "y", audience="client").startswith("You are the ")
