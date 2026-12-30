"""BOSS-74: a map's manifest (`okf.yaml`) grew past the 1,000,000 bytes `yaml_io` reads, and every
refresh after that could not read its own file and renewed no description. The writer keeps within
the reader's ceiling (splitting what does not fit), an oversize file already written is read and
mended, and the operators are told when a refresh cannot renew."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.knowledge import okf
from beeverforge.knowledge.contracts import Gap, OkfManifest
from beeverforge.onboarding import renew
from beeverforge.util import yaml_io


def _gaps(n: int, *, size: int = 600, tag: str = "q") -> list[Gap]:
    return [Gap(kind="open-question", path=f"src/m{i}.py",
                detail=f"{tag} {i}: " + "why does this behave so? " * (size // 25))
            for i in range(n)]


def _read_by_the_strict_reader(bundle: Path) -> None:
    for f in bundle.glob("okf*.yaml"):
        assert f.stat().st_size < yaml_io.MAX_BYTES, f.name
        yaml_io.load(f.read_text(encoding="utf-8"))   # the 1,000,000-byte loader, no mending


def test_the_writers_budget_sits_under_the_readers_ceiling() -> None:
    assert okf.MANIFEST_BUDGET < yaml_io.MAX_BYTES


def test_a_manifest_of_many_rounds_is_written_within_what_is_read_and_loses_nothing(
        tmp_path: Path) -> None:
    gaps: list[Gap] = []
    for round_ in range(6):                      # rounds that each add questions, none retired
        gaps += _gaps(700, tag=f"round{round_}")
        manifest = OkfManifest(gaps=gaps, scope_limit=okf.SCOPE_LIMIT)
        okf.write_okf(tmp_path, manifest=manifest, concepts=[])
        _read_by_the_strict_reader(tmp_path)
    assert (tmp_path / "okf.gaps-1.yaml").exists()
    back = okf.load_manifest(tmp_path)
    assert back is not None and [g.key for g in back.gaps] == [g.key for g in gaps]
    assert [g.key for g in okf.read_manifest(tmp_path).gaps] == [g.key for g in gaps]


def test_a_manifest_that_shrinks_leaves_no_stale_shard(tmp_path: Path) -> None:
    big = OkfManifest(gaps=_gaps(2500))
    okf.write_okf(tmp_path, manifest=big, concepts=[])
    assert (tmp_path / "okf.gaps-1.yaml").exists()
    okf.write_okf(tmp_path, manifest=OkfManifest(gaps=_gaps(3)), concepts=[])
    assert not list(tmp_path.glob("okf.gaps-*.yaml"))
    assert len(okf.load_manifest(tmp_path).gaps) == 3


def test_a_manifest_already_over_the_size_is_read_and_mended_with_nothing_lost(
        tmp_path: Path) -> None:
    gaps = _gaps(1800)
    answered = gaps[0].model_copy(update={"status": "answered", "answer": "yes",
                                          "answered_by": "someone"})
    gaps[0] = answered
    big = okf.render_manifest(OkfManifest(gaps=gaps, scope_limit=okf.SCOPE_LIMIT))
    (tmp_path / okf.OKF_MANIFEST_FILE).write_text(big, encoding="utf-8")
    assert len(big.encode()) > yaml_io.MAX_BYTES
    with pytest.raises(yaml_io.YamlRefused):
        yaml_io.load(big)                                  # the case that stopped the refresh
    previous = okf.load_manifest(tmp_path)                 # no ManifestUnreadable
    assert previous is not None and len(previous.gaps) == len(gaps)
    okf.write_okf(tmp_path, manifest=previous, concepts=[])
    _read_by_the_strict_reader(tmp_path)
    after = okf.load_manifest(tmp_path)
    assert [g.key for g in after.gaps] == [g.key for g in gaps]
    assert after.gaps[0].status == "answered" and after.gaps[0].answer == "yes"
    assert after.scope_limit == okf.SCOPE_LIMIT


def test_a_file_far_past_any_ceiling_is_still_refused(tmp_path: Path) -> None:
    (tmp_path / okf.OKF_MANIFEST_FILE).write_text("x: " + "a" * yaml_io.MENDABLE_BYTES)
    with pytest.raises(okf.ManifestUnreadable):
        okf.load_manifest(tmp_path)


def test_a_refresh_that_cannot_renew_tells_the_operators_once_with_the_reason(
        monkeypatch: pytest.MonkeyPatch) -> None:
    from beeverforge.runtime import ready
    from beeverforge.runtime.temporal import activities

    sent: list[str] = []
    notifier = SimpleNamespace(notify=lambda message, level="info": sent.append(message))
    monkeypatch.setattr("beeverforge.factory.notifier_for_project", lambda project: notifier)
    ready._TOLD.clear()
    project = SimpleNamespace(name="acme", language=None)
    why = "the knowledge bundle's manifest `okf.yaml` cannot be read (it is not YAML)"
    renewal = renew.Renewal(3, 0, 0, 0, renew.MANIFEST_UNREADABLE, reason=why)
    activities._tell_what_could_not_be_renewed(project, "acme/app", renewal)
    activities._tell_what_could_not_be_renewed(project, "acme/app", renewal)
    assert len(sent) == 1 and "cannot be read" in sent[0] and "acme/app" in sent[0]
    fine = renew.Renewal(3, 0, 0, 0, "fresh")
    activities._tell_what_could_not_be_renewed(project, "other/app", fine)
    assert len(sent) == 1
