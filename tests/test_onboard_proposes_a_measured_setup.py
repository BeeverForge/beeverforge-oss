"""`beeverforge onboard` — the first-time setup happens where the factory lives, measured.

The operator's two observations, verbatim in the module's docstring, are the spec: the setup
must run in a BOX (manifest proposed AND proven, map generated) and the journey must be
multi-repo, because the reality at an enterprise client is a front end and a back end. What
these tests hold:

  1. one repository: the PR carries the manifest AND the module map, and the proof verdict is
     in the body — a failing proof does NOT withhold the PR, it informs it;
  2. the proof is SAVED under the repo's own key, so the pickup gate and the onboarding agree;
  3. a repository that already declares its manifest is proven as-is and not re-proposed;
  4. N repositories = N pull requests, each proven on its own manifest — the enterprise shape;
  5. nothing new → said, not performed (no empty PR, no "nothing to commit" refusal).
"""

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


def test_one_repo_gets_ONE_pr_carrying_manifest_and_verdict_and_naming_where_the_map_lives(
        tmp_path, wired):
    origins, forge, proved = wired
    origins["acme/api"] = _origin(tmp_path, "api")

    out = ob.onboard_source_repo(_project(), "acme/api")

    assert out.ok, out.detail
    assert forge.opened, "no pull request was opened"
    body = forge.opened[0]["body"]
    assert "PASSED" in body, "the proof verdict is not in the PR body"
    assert ".okf/repos/" in body, "the reviewer is not told where the module map is published"
    assert "knowledge/" not in body, (
        "the body sends the reviewer to a directory this pull request no longer carries (D-2/D-3)")
    assert out.modules >= 1, "the module map was not measured"
    assert proved["saved"] == ["dsk"], "the proof was not saved under the repo's key"


def test_the_pushed_branch_carries_the_manifest_and_never_the_map(tmp_path, wired):
    """D-2: a source repository is never written to for the map. Until 2026-09-06 this guard
    asserted the opposite, and the first live onboarding proposed 836 lines of generated YAML
    into a client's `main` while the context repository — where every job reads the map from —
    received none."""
    origins, forge, _ = wired
    origins["acme/api"] = _origin(tmp_path, "api")

    assert ob.onboard_source_repo(_project(), "acme/api").ok

    shown = subprocess.run(["git", "show", "--name-only", "--format=",
                            "beeverforge/onboard"],
                           cwd=origins["acme/api"], capture_output=True, text=True)
    assert ".beeverforge/project.yaml" in shown.stdout
    assert "knowledge/" not in shown.stdout, (
        f"the map was proposed into the source repository (D-2): {shown.stdout}")


def test_a_FAILING_proof_informs_the_pr_instead_of_withholding_it(tmp_path, wired):
    origins, forge, proved = wired
    origins["acme/api"] = _origin(tmp_path, "api")
    proved["ok"] = False

    out = ob.onboard_source_repo(_project(), "acme/api")

    assert out.ok, "a failing proof must not block the proposal — it is the measurement"
    assert out.proof == "failed"
    body = forge.opened[0]["body"]
    assert "FAILED" in body and "exit 2" in body, (
        "the reviewer is not shown what was measured")
    assert "fix the tests" in body, (
        "the finding's REMEDY must ride into the PR body — a bare `not found` in a shell's "
        "vocabulary is the reviewer blocked (pilot, 2026-08-13)")


def test_a_repo_that_already_declares_is_proven_and_not_reproposed(tmp_path, wired):
    """Also the positive twin of the refusal below: a repository on the product's own name
    is read, proven and never mistaken for one on the former name."""
    origins, forge, proved = wired
    origins["acme/api"] = _origin(tmp_path, "api", with_manifest=True)

    out = ob.onboard_source_repo(_project(), "acme/api")

    assert out.manifest_already_there
    assert proved["saved"], "the existing manifest was not proven"
    if forge.opened:  # the map may still be new — but never the manifest
        shown = forge.opened[0]["body"]
        assert "already declares its manifest" in shown


def test_a_first_proof_and_one_that_says_otherwise_change_the_record_and_a_repeat_does_not(
        tmp_path, wired, monkeypatch):
    """`proof_changed` is what lets an onboarding run twice say that the second changed nothing
    (#237), and it is read off the RECORD — the file the pickup gate and the doctor read — before
    and after the proof: a first proof, then the same verdict again, then the other verdict, then
    a fresh proof in place of one that had been marked stale."""
    origins, _, proved = wired
    origins["acme/api"] = _origin(tmp_path, "api", with_manifest=True)
    monkeypatch.setenv("BEEVERFORGE_PROOFS", str(tmp_path / "proofs"))
    monkeypatch.setattr("beeverforge.box_prove.save", _SAVE)
    monkeypatch.setattr("beeverforge.box_prove.prove", lambda key, image, probes, on_stage=None: (
        box_prove.Proof(project=key, image=image, ok=bool(proved["ok"]))))

    def onboarded() -> tuple[str, object]:
        out = ob.onboard_source_repo(_project(), "acme/api")
        return out.proof, getattr(out, "proof_changed", None)

    assert box_prove.load("dsk") is None
    assert onboarded() == ("proven", True), "a first proof is a change"
    assert box_prove.load("dsk").ok is True, "the record the gate reads was not written"
    assert onboarded() == ("proven", False), "the same verdict again is not a change"
    proved["ok"] = False
    assert onboarded() == ("failed", True), "a proof that now says otherwise is a change"
    assert onboarded() == ("failed", False)
    aged = box_prove.load("dsk")
    aged.stale = "the project's box image was set to another"
    _SAVE(aged)
    assert onboarded() == ("failed", True), "a fresh proof in place of a stale one is a change"
    assert box_prove.load("dsk").stale == ""


def test_a_proof_that_was_skipped_changes_no_record(tmp_path, wired, monkeypatch):
    origins, _, _ = wired
    origins["acme/api"] = _origin(tmp_path, "api", with_manifest=True)
    monkeypatch.setenv("BEEVERFORGE_PROOFS", str(tmp_path / "proofs"))

    def no_box(*_a, **_k):
        raise RuntimeError("docker is not installed in this environment")

    monkeypatch.setattr("beeverforge.box_prove.prove", no_box)

    out = ob.onboard_source_repo(_project(), "acme/api")

    assert out.proof.startswith("skipped"), out.proof
    assert getattr(out, "proof_changed", None) is False and box_prove.load("dsk") is None


def test_TWO_repos_get_two_prs_each_proven_on_its_own_key(tmp_path, wired):
    """The enterprise shape: front + back, one product — N proofs, N pull requests."""
    origins, forge, proved = wired
    origins["acme/api"] = _origin(tmp_path, "api")
    origins["acme/web"] = _origin(tmp_path, "web", default_branch="master")

    project = _project()
    first = ob.onboard_source_repo(project, "acme/api")
    second = ob.onboard_source_repo(project, "acme/web")

    assert first.ok and second.ok, (first.detail, second.detail)
    assert len(forge.opened) == 2
    assert proved["saved"] == ["dsk", "dsk--acme--web"], (
        f"the proofs are not keyed per repo: {proved['saved']}")
    assert forge.opened[1]["base"] == "master", (
        "the second repo's PR base must be ITS default branch, not the first one's")


def test_the_temp_clone_is_removed_however_it_ends(tmp_path, wired, monkeypatch):
    origins, _, _ = wired
    origins["acme/api"] = _origin(tmp_path, "api")
    made: list[Path] = []
    from beeverforge.onboarding import propose_manifest as pm

    real = pm.clone_for_proposal

    def _remember(**kw):
        path, why = real(**kw)
        if path is not None:
            made.append(path)
        return path, why

    monkeypatch.setattr("beeverforge.onboarding.propose_manifest.clone_for_proposal", _remember)
    monkeypatch.setattr("beeverforge.onboarding.onboard.clone_for_proposal", _remember,
                        raising=False)

    ob.onboard_source_repo(_project(), "acme/api")

    assert made and not made[0].exists(), "the onboarding clone survived"


def test_on_an_app_only_deployment_the_minted_token_reaches_the_clone(tmp_path, wired,
                                                                      monkeypatch):
    """The flagship GitHub shape holds NO static token (the guide says to leave
    BEEVERFORGE_BOT_TOKEN empty) — without the `or github_app_token_from_env()` fallback the
    whole verb died at the first private clone (adversarial review, 2026-08-13)."""
    origins, forge, _ = wired
    origins["acme/api"] = _origin(tmp_path, "api")
    seen: dict[str, str | None] = {}

    def _record(view, repo, token=None):
        seen["token"] = token
        return str(origins[repo])

    monkeypatch.setattr("beeverforge.credentials.forge_token_for", lambda p: "")
    monkeypatch.setattr("beeverforge.factory.github_app_token_from_env", lambda: "ghs_minted")
    monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for", _record)

    out = ob.onboard_source_repo(_project(), "acme/api")

    assert out.ok, out.detail
    assert seen["token"] == "ghs_minted", (
        f"the clone was asked for with token={seen['token']!r} — the App mint never reached it")


# ── the door refuses a repository on the directory's former name — before it writes ────────────

def test_a_repository_on_the_retired_name_is_REFUSED_by_name_and_nothing_is_written(
        tmp_path, wired, monkeypatch):
    """The first door a new client walks through. The loader's refusal is a `FileNotFoundError`,
    and the "undeclared" arm read it as exactly that: inferred a manifest, wrote
    `.beeverforge/project.yaml` over a repository that HAS one under the former name, proved the
    box on the inferred one and opened a pull request whose body never mentioned the file that
    exists (review, 2026-08-25 — reproduced through these seams). Refused by name instead, and
    NOTHING is inferred, proven, pushed or proposed: the sentence says what to rename."""
    origins, forge, proved = wired
    origins["acme/api"] = _origin(tmp_path, "api", retired=True)

    def _never_infer(*_a, **_k):
        raise AssertionError("a manifest was INFERRED for a repository that has one")

    # the MODULE, by import: the `beeverforge.onboarding` package re-exports `infer` as a
    # function, so a dotted path resolves to the function and not to the module the verb imports
    import importlib

    monkeypatch.setattr(importlib.import_module("beeverforge.onboarding.infer"), "infer",
                        _never_infer)

    out = ob.onboard_source_repo(_project(), "acme/api")

    assert not out.ok
    assert ".sdlc/project.yaml" in out.detail and ".beeverforge/" in out.detail, (
        f"the refusal must name the file it found AND the directory to rename it to: {out.detail}")
    assert "rename" in out.detail.lower(), out.detail
    assert not out.manifest_already_there, (
        "a refused repository was reported as declaring its manifest")
    assert not proved["saved"], "a box proof was taken on a refused repository"
    assert not forge.opened, "a pull request was opened on a refused repository"
    heads = subprocess.run(["git", "ls-remote", "--heads", str(origins["acme/api"])],
                           capture_output=True, text=True).stdout
    assert "refs/heads/main" in heads, heads  # the remote is intact and readable …
    assert "beeverforge/onboard" not in heads, (
        f"… and a branch was pushed to a refused repository: {heads}")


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
