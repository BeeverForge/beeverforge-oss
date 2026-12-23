# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace


class _Project:
    name = "fake"
    product = SimpleNamespace(docs_repo="acme/src-context")
    forge = SimpleNamespace(repo="acme/src")  # what `repo_of` reads


def _wire(monkeypatch, bundle: Path):
    from beeverforge import credentials as creds
    from beeverforge.adapters.forge import registry
    from beeverforge.knowledge import pipeline
    from beeverforge.knowledge.pipeline import Fetched

    monkeypatch.setattr(creds, "forge_token_for", lambda p: "tok")
    monkeypatch.setattr(creds, "deployment_forge_token", lambda p: "tok")
    monkeypatch.setattr(registry, "clone_url_for", lambda *a, **k: "https://x/y.git")
    monkeypatch.setattr(pipeline, "fetch_bundle", lambda *a, **k: Fetched(bundle))
