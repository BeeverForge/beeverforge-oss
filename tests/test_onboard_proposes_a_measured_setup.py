# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import subprocess
import threading
from pathlib import Path

import pytest

from beeverforge import box_prove, namespace
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.onboarding import onboard as ob

#: `box_prove.save` and `box_prove.box_probes` themselves, kept before the fixture below stands in
#: for them.
_SAVE, _BOX_PROBES = box_prove.save, box_prove.box_probes


def _origin(tmp_path: Path, name: str, *, with_manifest: bool = False,
            default_branch: str = "main", retired: bool = False) -> Path:
    bare = tmp_path / f"{name}.git"
    subprocess.run(["git", "init", "--bare", "-b", default_branch, str(bare)], check=True,
                   capture_output=True)
    seed = tmp_path / f"seed-{name}"
    (seed / "pkg").mkdir(parents=True)
    (seed / "pkg" / "app.py").write_text("def main():\n    return 1\n")
    (seed / "pyproject.toml").write_text(f'[project]\nname = "{name}"\nversion = "0.1.0"\n')
    if with_manifest:
        (seed / ".beeverforge").mkdir()
        (seed / ".beeverforge" / "project.yaml").write_text(
            "version: 1\nvalidate:\n  test: pytest -q\n")
    if retired:
        # the manifest, complete and valid, under the directory's FORMER name and nothing
        # under the current one — the repository the platform refuses by name
        (seed / namespace.RETIRED_DIR).mkdir()
        (seed / namespace.RETIRED_DIR / "project.yaml").write_text(
            "version: 1\nvalidate:\n  test: pytest -q\n")
    for args in (["init", "-b", default_branch], ["add", "-A"],
                 ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-m", "seed"],
                 ["remote", "add", "origin", str(bare)],
                 ["push", "-u", "origin", default_branch]):
        subprocess.run(["git", *args], cwd=seed, check=True, capture_output=True)
    return bare


class _Forge:
    def __init__(self):
        self.opened: list[dict] = []

    def clone_url(self, repo, *, token=None):
        raise AssertionError("clone_url must come through the wired clone_url_for")

    def pr_for_head(self, head, *, repo=""):
        return ""

    def pr_status(self, *, pr, repo=""):
        return "active"

    def list_branches(self, repo="", *, prefix=""):
        return []

    def open_pr(self, *, head, base, title, body, repo=""):
        self.opened.append({"head": head, "base": base, "title": title, "body": body,
                            "repo": repo})
        return f"https://github.com/{repo}/pull/1"


def _project() -> Project:
    return Project(name="dsk", repo_path="https://github.com/acme/api.git",
                   tracker=ProviderRef(kind="github", repo="acme/api"),
                   forge=ProviderRef(kind="github", repo="acme/api"))


@pytest.fixture
def wired(tmp_path, monkeypatch):
    """Forge doubled; clone URL routed to a real local origin; the box proof doubled at the
    Probes seam so no docker is needed."""
    origins: dict[str, Path] = {}
    forge = _Forge()

    monkeypatch.setattr("beeverforge.adapters.forge.registry.build_forge",
                        lambda *a, **kw: forge)
    monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for",
                        lambda view, repo, token=None: str(origins[repo]))

    class _FakeProof:
        def __init__(self, key, ok):
            self.project, self.ok = key, ok
            self.findings = []

        def failures(self):
            return [f for f in self.findings if not f.ok and not getattr(f, "advisory", False)]

        def advisories(self):
            return [f for f in self.findings if not f.ok and getattr(f, "advisory", False)]

    proved: dict[str, object] = {"ok": True, "saved": []}

    from contextlib import contextmanager

    @contextmanager
    def _fake_probes(view, image, *, repo_path=None, manifest=None, key=None, **_kw):
        yield {"repo_path": repo_path, "key": key}

    def _fake_prove(key, image, probes, on_stage=None):
        proof = _FakeProof(key, bool(proved["ok"]))
        if not proof.ok:
            from beeverforge.box_prove import Finding

            proof.findings = [Finding("validate.test", False, "exit 2: 3 tests failed",
                                      "fix the tests")]
        return proof

    monkeypatch.setattr("beeverforge.box_prove.box_probes", _fake_probes)
    monkeypatch.setattr("beeverforge.box_prove.prove", _fake_prove)
    monkeypatch.setattr("beeverforge.box_prove.save",
                        lambda proof, **kw: proved["saved"].append(proof.project) or Path("/x"))
    monkeypatch.setattr("beeverforge.factory.resolve_box_image",
                        lambda *a, **kw: "img:1")
    return origins, forge, proved


# ── the box asked for, and a proof nobody waits for (#587, #586) ────────────────────────────────

def test_the_proof_runs_in_the_box_asked_for_not_in_the_default_one(tmp_path, wired,
                                                                    monkeypatch):
    """`onboard --sandbox worktree` on a deployment whose box is the container one. The box is the
    real worktree one, built by the real `box_probes`, and the proof's command runs in it: asked of
    the default box it would be a container's (#587)."""
    from beeverforge.adapters.sandbox import registry as boxes

    origins, _forge, _proved = wired
    origins["acme/api"] = _origin(tmp_path, "api", with_manifest=True)
    built: list[str] = []
    ran: list[tuple[int, str]] = []
    real_build, real_proof = boxes.build_sandbox, box_prove.prove

    def build(kind, **kwargs):
        built.append(kind)
        return real_build(kind, **kwargs)

    def prove(key, image, probes, on_stage=None):
        ran.append(probes.run_in_box("cat pkg/app.py"))
        return real_proof(key, image, probes, on_stage)

    monkeypatch.delenv("BEEVERFORGE_SANDBOX", raising=False)
    monkeypatch.setattr(box_prove, "PROOF_DIR", tmp_path / "proofs")
    monkeypatch.setattr(box_prove, "box_probes", _BOX_PROBES)
    monkeypatch.setattr(box_prove, "prove", prove)
    monkeypatch.setattr(boxes, "build_sandbox", build)

    out = ob.onboard_source_repo(_project(), "acme/api", sandbox="worktree")

    assert built == ["worktree"], f"asked for the worktree box, proven in {built}"
    assert out.proof == "proven", out
    (rc, said), = ran
    assert rc == 0 and "def main()" in said, said


@pytest.mark.parametrize("declared", [False, True])
def test_an_onboarding_abandoned_during_its_proof_records_and_proposes_nothing(
        tmp_path, wired, monkeypatch, declared):
    """The ceiling passes while the client's suite runs: the proof it cut short is not recorded, and
    the repository gets neither a branch nor a pull request (#586)."""
    origins, forge, proved = wired
    origins["acme/api"] = bare = _origin(tmp_path, "api", with_manifest=declared)
    gone, handed, real = threading.Event(), [], box_prove.prove
    fake_box = box_prove.box_probes

    def probes(*args, **kwargs):
        handed.append(kwargs.get("abandoned"))
        return fake_box(*args, **kwargs)

    def ceiling_passes(*args, **kwargs):
        gone.set()
        return real(*args, **kwargs)

    monkeypatch.setattr(box_prove, "box_probes", probes)
    monkeypatch.setattr(box_prove, "prove", ceiling_passes)

    with pytest.raises(ob.Abandoned, match="proposing anything to acme/api"):
        ob.onboard_source_repo(_project(), "acme/api", abandoned=gone)

    assert handed == [gone], "the box was not told, so the command in flight runs to its own limit"
    assert proved["saved"] == [] and forge.opened == []
    heads = subprocess.run(["git", "for-each-ref", "--format=%(refname:short)", "refs/heads"],
                           cwd=bare, capture_output=True, text=True, check=True).stdout.split()
    assert heads == ["main"], f"an abandoned onboarding pushed {heads}"


def test_an_onboarding_abandoned_during_its_clone_starts_no_proof(tmp_path, wired, monkeypatch):
    from beeverforge.onboarding import propose_manifest

    origins, _forge, _proved = wired
    origins["acme/api"] = _origin(tmp_path, "api")
    gone, real, proofs = threading.Event(), propose_manifest.clone_for_proposal, []

    def ceiling_passes(**kwargs):
        gone.set()
        return real(**kwargs)

    monkeypatch.setattr(propose_manifest, "clone_for_proposal", ceiling_passes)
    monkeypatch.setattr(ob, "_prove_in_box", lambda *a, **_kw: proofs.append(a))

    with pytest.raises(ob.Abandoned, match="proving acme/api's box"):
        ob.onboard_source_repo(_project(), "acme/api", abandoned=gone)

    assert proofs == []
