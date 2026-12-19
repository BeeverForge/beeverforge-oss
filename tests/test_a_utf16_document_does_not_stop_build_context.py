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
def test_a_non_utf8_document_is_dropped_named_logged_and_traced(tmp_path: Path, caplog,
                                                                  where: str):
    """#427: a non-UTF-8 constraint or guideline no longer stops build_context with a traceback;
    it is left out with its fate and remedy named in the trace and the log."""
    from beeverforge.orchestrator.context import UNREADABLE

    if where == "guideline":
        (tmp_path / "rules").mkdir()
        (tmp_path / "rules" / "notes.md").write_bytes(b"# Caf\xe9\nrule\n")
        manifest = Manifest(docs={"guidelines": ["rules/notes.md"]})
    else:
        (tmp_path / "docs" / "adr").mkdir(parents=True)
        (tmp_path / "docs" / "adr" / "notes.md").write_bytes(b"# Caf\xe9\nrule\n")
        manifest = Manifest(docs={"constraints": "docs/adr/**"})
    trace: list[context.Traced] = []

    with caplog.at_level("WARNING"):
        ctx = build_context(manifest, tmp_path, _ticket(), trace=trace)

    assert not any("Caf" in text for text in ctx.document_texts())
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


def test_the_doctor_sizing_survives_a_non_utf8_document(tmp_path: Path):
    from beeverforge.orchestrator.context import inlined_document_bytes

    (tmp_path / "docs" / "adr").mkdir(parents=True)
    (tmp_path / "docs" / "adr" / "ok.md").write_text("# OK\n" + "x" * 30, encoding="utf-8")
    (tmp_path / "docs" / "adr" / "latin.md").write_bytes(b"caf\xe9")
    manifest = Manifest(docs={"constraints": "docs/adr/**"})

    measured = inlined_document_bytes(manifest, tmp_path)

    assert measured["docs.constraints"] == 35
