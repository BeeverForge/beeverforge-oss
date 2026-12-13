"""The core's own changes merge themselves once every required check passes (#1199).

The maintainers decided on 2026-12-13 that the required checks, the Opus review check included, are
the merge gate for this repository. So its own manifest, read through the loader the factory uses
on every job, says `merge_policy: auto`, and keeps `review_mode: blocking`: a rejected review still
fails the job rather than letting the merge through."""

from __future__ import annotations

from pathlib import Path

from beeverforge.contracts.project import Project
from beeverforge.loader import load_manifest

ROOT = Path(__file__).resolve().parent.parent


def test_the_cores_own_manifest_merges_on_the_required_checks_and_blocks_on_review():
    manifest = load_manifest(Project(name="beeverforge-oss", repo_path=str(ROOT)), repo_root=ROOT)

    assert manifest.merge_policy == "auto"
    assert manifest.review_mode == "blocking"
