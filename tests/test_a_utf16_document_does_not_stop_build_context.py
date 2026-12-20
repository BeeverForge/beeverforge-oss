"""A document `build_context` cannot decode is named in the log, not raised (#325)."""

from __future__ import annotations

from pathlib import Path

import pytest

from beeverforge.contracts import Manifest, Ticket
from beeverforge.orchestrator import context
from beeverforge.orchestrator.context import build_context


def _ticket() -> Ticket:
    return Ticket(id="#1", title="t", objective="o", repo="someone/x")


def test_a_utf16_document_does_not_stop_build_context(tmp_path: Path, caplog):
    (tmp_path / "docs" / "arch").mkdir(parents=True)
    (tmp_path / "docs" / "arch" / "notes.md").write_bytes(
        "---\nsummary: X\n---\n# H\n".encode("utf-16"))
    manifest = Manifest(docs={"architecture": "docs/arch/**"})

    with caplog.at_level("WARNING"):
        ctx = build_context(manifest, tmp_path, _ticket())

    assert "notes.md — notes" in ctx.doc_index
    named = [r.getMessage() for r in caplog.records if "notes.md" in r.getMessage()]
    assert len(named) == 1
    assert "is not UTF-8" in named[0]
    assert "save it as UTF-8" in named[0]


@pytest.mark.parametrize("data", [
    pytest.param("---\nsummary: X\n---\n# H\n".encode("utf-16"), id="utf-16"),
    pytest.param(b"# Caf\xe9\n", id="latin-1"),
])
def test_a_document_that_is_not_utf8_is_named_not_raised(tmp_path: Path, caplog, data: bytes):
    p = tmp_path / "notes.md"
    p.write_bytes(data)

    with caplog.at_level("WARNING"):
        assert context._doc_summary(p) == p.stem

    named = [r.getMessage() for r in caplog.records if p.name in r.getMessage()]
    assert len(named) == 1
    assert "is not UTF-8" in named[0]
    assert "save it as UTF-8" in named[0]


@pytest.mark.parametrize("where", ["guideline", "constraint"])
def test_the_doctor_sizing_survives_a_non_utf8_document(tmp_path: Path, where: str):
    """A Latin-1 guideline or decision record is left out of the doctor's sizing, not raised."""
    from beeverforge.orchestrator.context import inlined_document_bytes

    if where == "guideline":
        (tmp_path / "rules").mkdir()
        (tmp_path / "rules" / "latin.md").write_bytes(b"caf\xe9")
        manifest = Manifest(docs={"guidelines": ["rules/latin.md"]})
        role = "docs.guidelines"
    else:
        (tmp_path / "docs" / "adr").mkdir(parents=True)
        (tmp_path / "docs" / "adr" / "latin.md").write_bytes(b"caf\xe9")
        manifest = Manifest(docs={"constraints": "docs/adr/**"})
        role = "docs.constraints"

    measured = inlined_document_bytes(manifest, tmp_path)

    assert measured[role] == 0


@pytest.mark.parametrize("where", ["guideline", "constraint"])
def test_the_doctor_sizing_survives_a_document_it_cannot_open(
        tmp_path: Path, where: str, monkeypatch):
    """A guideline or decision record the worker may not open is left out of the doctor's sizing."""
    from beeverforge.orchestrator.context import inlined_document_bytes

    if where == "guideline":
        (tmp_path / "rules").mkdir()
        target = tmp_path / "rules" / "locked.md"
        target.write_text("a rule nobody may read")
        manifest = Manifest(docs={"guidelines": ["rules/locked.md"]})
        role = "docs.guidelines"
    else:
        (tmp_path / "docs" / "adr").mkdir(parents=True)
        target = tmp_path / "docs" / "adr" / "locked.md"
        target.write_text("# locked")
        manifest = Manifest(docs={"constraints": "docs/adr/**"})
        role = "docs.constraints"
    opened = Path.read_text

    def refuse(self, *args, **kwargs):
        if self.resolve() == target.resolve():
            raise PermissionError(13, "Permission denied", str(self))
        return opened(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", refuse)

    measured = inlined_document_bytes(manifest, tmp_path)

    assert measured[role] == 0


@pytest.mark.parametrize("content", [b"# Caf\xe9\nrule\n", "# Caf\u00e9\nrule\n".encode("utf-16")],
                         ids=["latin-1", "utf-16"])
@pytest.mark.parametrize("where", ["guideline", "constraint"])
def test_a_non_utf8_document_is_dropped_named_logged_and_traced(tmp_path: Path, caplog,
                                                                  where: str, content: bytes):
    """#427: a non-UTF-8 constraint or guideline no longer stops build_context with a traceback;
    it is left out with its fate and remedy named in the trace and the log."""
    from beeverforge.orchestrator.context import UNREADABLE

    if where == "guideline":
        (tmp_path / "rules").mkdir()
        (tmp_path / "rules" / "notes.md").write_bytes(content)
        manifest = Manifest(docs={"guidelines": ["rules/notes.md"]})
    else:
        (tmp_path / "docs" / "adr").mkdir(parents=True)
        (tmp_path / "docs" / "adr" / "notes.md").write_bytes(content)
        manifest = Manifest(docs={"constraints": "docs/adr/**"})
    trace: list[context.Traced] = []

    with caplog.at_level("WARNING"):
        ctx = build_context(manifest, tmp_path, _ticket(), trace=trace)

    assert not any("Caf" in text for text in ctx.document_texts())
    assert ctx.document_texts("docs.guidelines") == ctx.document_texts("docs.constraints") == []
    dropped = [t for t in trace if t.name.endswith("notes.md")]
    assert dropped and dropped[0].fate == UNREADABLE
    assert "not UTF-8" in dropped[0].detail and "save it as UTF-8" in dropped[0].detail
    named = [r.getMessage() for r in caplog.records if "notes.md" in r.getMessage()]
    assert named and "not UTF-8" in named[0] and "save it as UTF-8" in named[0]


def test_a_utf8_bom_is_not_kept_in_the_inlined_document(tmp_path: Path):
    """#427: `_read` decodes with `utf-8-sig`, explicitly, so the locale does not decide and the
    byte-order mark never reaches the prompt."""
    (tmp_path / "rules").mkdir()
    (tmp_path / "rules" / "bom.md").write_text("# Rule\nBody.\n", encoding="utf-8-sig")
    manifest = Manifest(docs={"guidelines": ["rules/bom.md"]})

    ctx = build_context(manifest, tmp_path, _ticket())

    [rule] = [g for g in ctx.document_texts() if "Body." in g]
    assert rule.startswith("# Rule") and not rule.startswith("\ufeff")


def test_the_doctor_sizing_survives_a_non_utf8_document_beside_a_good_one(tmp_path: Path):
    from beeverforge.orchestrator.context import inlined_document_bytes

    (tmp_path / "docs" / "adr").mkdir(parents=True)
    (tmp_path / "docs" / "adr" / "ok.md").write_text("# OK\n" + "x" * 30, encoding="utf-8")
    (tmp_path / "docs" / "adr" / "latin.md").write_bytes(b"caf\xe9")
    manifest = Manifest(docs={"constraints": "docs/adr/**"})

    measured = inlined_document_bytes(manifest, tmp_path)

    assert measured["docs.constraints"] == 35


def test_a_non_utf8_profile_replacement_is_traced_unreadable_and_the_original_kept(
        tmp_path: Path, monkeypatch, caplog):
    """A replacement exists but cannot be decoded: the original is kept and the replacement named
    UNREADABLE — never reported as "not in the checkout"."""
    from beeverforge.orchestrator.context import REPLACED, UNREADABLE
    from beeverforge.policy.profiles import Profile, ResolvedProfile

    operator = tmp_path / "operator"
    operator.mkdir()
    (operator / "style.md").write_text("CENTRAL STYLE", encoding="utf-8")
    monkeypatch.setenv("BEEVERFORGE_GUIDELINES_DIR", str(operator))
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "ours.md").write_bytes(b"# Caf\xe9\n")
    profile = ResolvedProfile([Profile.model_validate(
        {"name": "p", "guidelines": {"replace": {"style.md": "docs/ours.md"}}})])
    trace: list[context.Traced] = []

    with caplog.at_level("WARNING"):
        ctx = build_context(Manifest(), tmp_path, _ticket(), profile=profile, trace=trace)

    assert any("CENTRAL STYLE" in text for text in ctx.document_texts())
    rows = [(t.layer, t.name, t.fate, t.detail) for t in trace]
    assert not any(t.layer == "operator" and t.fate == REPLACED for t in trace)
    unreadable = [t for t in trace if t.fate == UNREADABLE and "docs/ours.md" in t.name]
    assert unreadable and "not UTF-8" in unreadable[0].detail
    assert "save it as UTF-8" in unreadable[0].detail
    assert not any("not in the checkout" in detail or "no such file" in detail
                   for *_, detail in rows)
    assert not any("no such file exists" in r.getMessage() for r in caplog.records)
    named = [r.getMessage() for r in caplog.records if "docs/ours.md" in r.getMessage()]
    assert named and "not UTF-8" in named[0] and "save it as UTF-8" in named[0]


def test_a_non_utf8_operator_guideline_is_dropped_named_and_logged(tmp_path: Path, monkeypatch,
                                                                     caplog):
    from beeverforge.orchestrator import operator_guidelines
    from beeverforge.orchestrator.context import UNREADABLE

    operator = tmp_path / "operator"
    operator.mkdir()
    (operator / "central.md").write_bytes(b"# Caf\xe9\n")
    monkeypatch.setenv(operator_guidelines.ENV_VAR, str(operator))
    trace: list[context.Traced] = []

    with caplog.at_level("WARNING"):
        ctx = build_context(Manifest(), tmp_path, _ticket(), trace=trace)

    assert not any("Caf" in text for text in ctx.document_texts())
    dropped = [t for t in trace if t.name == "central.md"]
    assert dropped and dropped[0].fate == UNREADABLE
    assert "not UTF-8" in dropped[0].detail and "save it as UTF-8" in dropped[0].detail
    assert any("central.md" in r.getMessage() and "not UTF-8" in r.getMessage()
               for r in caplog.records)


def test_the_doctor_sizing_survives_a_non_utf8_guideline(tmp_path: Path):
    from beeverforge.orchestrator.context import inlined_document_bytes

    (tmp_path / "rules").mkdir()
    (tmp_path / "rules" / "latin.md").write_bytes(b"caf\xe9")
    manifest = Manifest(docs={"guidelines": ["rules/latin.md"]})

    measured = inlined_document_bytes(manifest, tmp_path)

    assert measured["docs.guidelines"] == 0


def test_a_non_utf8_profile_extended_guideline_is_traced_unreadable(tmp_path: Path, caplog):
    from beeverforge.orchestrator.context import PROFILE, UNREADABLE
    from beeverforge.policy.profiles import Profile, ResolvedProfile

    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "extra.md").write_bytes(b"# Caf\xe9\n")
    profile = ResolvedProfile([Profile.model_validate(
        {"name": "p", "guidelines": {"extend": ["docs/extra.md"]}})])
    trace: list[context.Traced] = []

    with caplog.at_level("WARNING"):
        ctx = build_context(Manifest(), tmp_path, _ticket(), profile=profile, trace=trace)

    assert not any("Caf" in text for text in ctx.document_texts())
    dropped = [t for t in trace if t.layer == PROFILE and t.name == "docs/extra.md"]
    assert dropped and dropped[0].fate == UNREADABLE
    assert "not UTF-8" in dropped[0].detail and "save it as UTF-8" in dropped[0].detail
    assert any("docs/extra.md" in r.getMessage() and "not UTF-8" in r.getMessage()
               for r in caplog.records)


@pytest.mark.parametrize("language, words, why, remedy", [
    ("en", "left out", "not UTF-8", "save it as UTF-8"),
    ("pt-BR", "deixado de fora", "não é UTF-8", "salve-o em UTF-8"),
])
def test_explain_renders_an_unreadable_document_in_both_languages(
        language: str, words: str, why: str, remedy: str):
    from beeverforge.orchestrator import explain
    from beeverforge.orchestrator.context import OPERATOR, UNREADABLE

    row = context.Traced(OPERATOR, "notes.md", UNREADABLE,
                         "not UTF-8 (invalid start byte) — save it as UTF-8")

    said = explain._fate(row, language)

    assert words in said and why in said and remedy in said
