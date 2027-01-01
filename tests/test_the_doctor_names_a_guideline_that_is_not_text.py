"""A guideline the job cannot decode is left out of the agent's prompt, so the doctor reads each
one the manifest names and says which file it is."""
from __future__ import annotations

from pathlib import Path

from beeverforge.contracts import Manifest
from beeverforge.doctor import Probes, _guidelines


def _probes(manifest: Manifest, checkout: Path) -> Probes:
    return Probes(
        docker_running=lambda: (True, ""), harness_on_path=lambda kind: True,
        manifest=lambda: manifest, forge_reachable=lambda: (True, ""), board_columns=lambda: [],
        pickup_column=lambda: "TO-DO", floor_enforced=lambda: False,
        harness_kind=lambda: "claude_code", product_link=lambda: None, merge_gates=lambda: [],
        checkout=lambda: checkout)


def test_a_guideline_that_is_not_utf8_is_named(tmp_path):
    (tmp_path / "good.md").write_text("# Rules\nnão\n", encoding="utf-8-sig")
    (tmp_path / "latin.md").write_bytes("# Regras\nnão\n".encode("latin-1"))
    manifest = Manifest(docs={"guidelines": ["good.md", "latin.md"]})

    line = _guidelines(_probes(manifest, tmp_path))

    assert not line.ok
    assert "latin.md" in line.message and "UTF-8" in line.message
    assert "good.md" not in line.message
    assert "UTF-8" in line.remedy


def test_it_is_named_beside_a_guideline_that_leaves_the_repository(tmp_path):
    (tmp_path / "latin.md").write_bytes(b"\xe3")
    manifest = Manifest(docs={"guidelines": ["../outside.md", "latin.md"]})

    line = _guidelines(_probes(manifest, tmp_path))

    assert not line.ok
    assert "../outside.md" in line.message and "latin.md" in line.message
    assert "UTF-8" in line.remedy
