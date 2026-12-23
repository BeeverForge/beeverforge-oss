# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import json

from beeverforge.box_prove import Finding, Proof


class _Probes:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _deployment(tmp_path, monkeypatch, *, ok: bool = True):
    """A registered project, a stubbed box, and a record of what the command asked for."""
    reg = tmp_path / "registry.yaml"
    reg.write_text(json.dumps({"projects": {"demo": {
        "name": "demo", "repo": "acme/demo",
        "repo_path": "https://github.com/acme/demo.git"}}}))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(reg))
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "container")

    import beeverforge.box_prove as bp
    import beeverforge.cli as cli
    import beeverforge.factory as factory
    import beeverforge.loader as loader

    seen: dict = {"resolved": [], "saved": []}

    # `box prove --ref` takes the project's proof lock itself, before the checkout (#745): under
    # the test's own directory, never a live deployment's `/var/lib/beeverforge/proofs`
    monkeypatch.setattr(bp, "PROOF_DIR", tmp_path / "proofs")
    monkeypatch.setattr(cli, "resolve_box_image", lambda *a, **k: "img:1")
    monkeypatch.setattr(bp, "box_probes", lambda *a, **k: _Probes())
    monkeypatch.setattr(bp, "prove", lambda *a, **k: Proof(
        project="demo", image="img:1", ok=ok,
        findings=[Finding("validate", ok, "4 gate(s) green" if ok else "test: exited 1",
                          "" if ok else "fix it")]))
    monkeypatch.setattr(bp, "save", lambda proof, **k: seen["saved"].append(proof)
                        or (tmp_path / "demo.json"))

    def fake_resolve(project, *, token=None, cache_key=None, ref=""):
        seen["resolved"].append({"cache_key": cache_key, "ref": ref})
        return tmp_path / "checkout"

    monkeypatch.setattr(factory, "resolve_repo_path", fake_resolve)
    monkeypatch.setattr(loader, "load_manifest", lambda *a, **k: object())
    return seen
