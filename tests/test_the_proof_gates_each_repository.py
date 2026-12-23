# Only what other test files import from here; this file's own tests left in a cut.
from __future__ import annotations

import pytest

from beeverforge import box_prove
from beeverforge.contracts.project import Project, ProviderRef


def _product() -> Project:
    return Project(name="dsk", repo_path="/tmp/dsk",
                   tracker=ProviderRef(kind="github", repo="acme/api",
                                       options={"board_owner": "acme", "board_number": "1"}),
                   forge=ProviderRef(kind="github", repo="acme/api"))


@pytest.fixture
def proofs(tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_PROOFS", str(tmp_path))
    monkeypatch.setattr(box_prove, "PROOF_DIR", tmp_path)
    return tmp_path
