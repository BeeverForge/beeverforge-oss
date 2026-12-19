"""#497 — a harness-only change re-checks the harness stations, not the whole box.

A proof pins the client's box and the harness. When the only fact that moved is the harness — the
host proof's `toolchain` line, or the toolbox harness versions on an image proof — re-running the
client's `setup:` and `validate:` can cost an hour and proves nothing new about the harness. The
freshness check re-runs only `harness`, `harness auth`, `harness answer` and `network`; passing
refreshes the proof in place, failing expires it naming the station and its remedy, and any other
moved fact still expires the whole proof. All doubles: no docker, no box and no waiting on a
clock.
"""
from __future__ import annotations

import json

import pytest

from beeverforge import box_prove as bp
from beeverforge.adapters.agent.routes import AuthRoute


def _probes(**over):
    base = dict(
        honours_image=False,
        resolve_digest=lambda img: "sha256:" + "a" * 64,
        image_platform=lambda img: ("linux", "amd64", "glibc"),
        toolbox_stamp=lambda: {"variant": "linux-amd64-glibc", "harnesses": ["claude"],
                               "packages": {"@anthropic-ai/claude-code": "2.1.0"}},
        contract=lambda img: {},
        run_in_box=lambda cmd: (0, "claude 2.1.1\n"),
        harness_reachable=lambda: (True, "200"),
        setup_commands=lambda: [],
        validate_commands=lambda: {"test": "true"},
        harness_name=lambda: "claude",
        machine_stamp=lambda: "claude 2.1.1",
        harness_answers=lambda: (True, "READY", ""),
        env_in_box=lambda names: {n: "x" for n in names},
    )
    base.update(over)
    return bp.Probes(**base)


def _proof(**over):
    base = dict(
        project="acme", image="", ok=True, digest="", toolbox="", commands_hash="c1",
        toolchain="claude 2.1.0", harness="claude 2.1.0", at="2026-12-01T00:00:00Z",
        findings=[
            bp.Finding("box", True, "the box starts and runs commands"),
            bp.Finding("setup", True, "1 command(s)"),
            bp.Finding("validate", True, "1 gate(s) green on untouched main"),
            bp.Finding("component gates", True, "0 per-component gate(s) can run in this box"),
            bp.Finding("harness", True, "claude 2.1.0"),
            bp.Finding("harness auth", True, "the anthropic route is complete"),
            bp.Finding("harness answer", True, "the harness answered from inside the box"),
            bp.Finding("trust store", True, "no trust-store variable is set inside the box"),
            bp.Finding("network", True, "https://api.anthropic.com answers"),
        ],
    )
    base.update(over)
    return bp.Proof(**base)


def _image_proof(**over):
    base = dict(image="acme/box:1", digest="sha256:aaa", toolbox="linux-amd64-glibc",
                toolchain="os=debian 12\npython=Python 3.12", harness="claude 2.1.0")
    base.update(over)
    return _proof(**base)


# ── passing harness stations refresh in place, without the gate commands ───────────────────────

def test_a_host_harness_change_refreshes_the_proof_without_running_setup_or_validate(tmp_path):
    proof = _proof()
    ran: list[str] = []

    def _setup():
        raise AssertionError("a harness re-check ran setup:")

    def _validate():
        raise AssertionError("a harness re-check ran validate:")

    probes = _probes(
        setup_commands=_setup,
        validate_commands=_validate,
        component_gate_commands=lambda: (_ for _ in ()).throw(AssertionError("ran gates")),
        trust_files=lambda: (_ for _ in ()).throw(AssertionError("re-ran trust store")),
        run_in_box=lambda cmd: (ran.append(cmd), (0, "claude 2.1.1\n"))[1],
    )

    updated = bp.recheck_harness(proof, probes, at="2026-12-19T12:00:00Z")

    assert updated is not None and updated.ok, updated
    assert updated.toolchain == "claude 2.1.1" and updated.harness == "claude 2.1.1"
    assert updated.at == "2026-12-19T12:00:00Z"
    assert ran == ["claude --version"], "only the harness station should run a command"
    kept = {f.check for f in updated.findings} & {
        "box", "setup", "validate", "component gates", "trust store"}
    assert kept == {"box", "setup", "validate", "component gates", "trust store"}
    assert next(f for f in updated.findings if f.check == "harness").ok


def test_the_freshness_check_refreshes_a_passing_harness_only_change(tmp_path, monkeypatch):
    monkeypatch.setattr(bp, "PROOF_DIR", tmp_path)
    proof = _proof()
    bp.save(proof)
    probes = _probes()

    why = bp._freshness_reason(
        proof, digest="", variant="", commands="c1", run_it="run it", machine="claude 2.1.1",
        recheck=lambda p: bp.recheck_harness(p, probes, at="2026-12-19T12:00:00Z"))

    assert why is None, why
    assert proof.toolchain == "claude 2.1.1" and proof.at == "2026-12-19T12:00:00Z"
    saved = bp.load("acme", root=tmp_path)
    assert saved.toolchain == "claude 2.1.1" and saved.at == "2026-12-19T12:00:00Z"


def test_an_image_harness_version_change_records_the_toolbox_versions_and_refreshes(tmp_path,
                                                                                   monkeypatch):
    monkeypatch.setattr(bp, "PROOF_DIR", tmp_path)
    stamp = {"variant": "linux-amd64-glibc", "harnesses": ["claude"],
             "packages": {"@anthropic-ai/claude-code": "2.1.0"}}
    proof = bp.prove("acme", "img", _probes(
        honours_image=True, resolve_digest=lambda img: "sha256:aaa",
        image_platform=lambda img: ("linux", "amd64", "glibc"), toolbox_stamp=lambda: stamp,
        toolchain_stamp=lambda img: "os=debian 12\npython=Python 3.12",
        run_in_box=lambda cmd: (0, "claude 2.1.0\n"), setup_commands=lambda: [],
        validate_commands=lambda: {"test": "true"}))
    assert proof.harness == "claude 2.1.0" or "@anthropic-ai/claude-code 2.1.0" in proof.harness
    bp.save(proof)
    reloaded = bp.load("acme", root=tmp_path)
    assert reloaded.harness == proof.harness, "the harness versions are not persisted"

    newer = {**stamp, "packages": {"@anthropic-ai/claude-code": "2.1.1"}}
    probes = _probes(
        honours_image=True, toolbox_stamp=lambda: newer, machine_stamp=lambda: "",
        run_in_box=lambda cmd: (0, "claude 2.1.1\n"),
        resolve_digest=lambda img: "sha256:aaa",
        image_platform=lambda img: ("linux", "amd64", "glibc"))

    why = bp._freshness_reason(
        reloaded, digest=reloaded.digest, variant=reloaded.toolbox, commands=reloaded.commands_hash,
        run_it="run it", harness=bp.harness_version(newer),
        recheck=lambda p: bp.recheck_harness(p, probes, at="2026-12-19T12:00:00Z"))

    assert why is None, why
    assert bp.harness_version(newer) in reloaded.harness
    assert reloaded.toolchain == "os=debian 12\npython=Python 3.12", "the image toolchain is kept"


# ── a failing harness station expires naming the station and its remedy ─────────────────────────

@pytest.mark.parametrize("station,probes,expected", [
    ("harness", dict(run_in_box=lambda cmd: (127, "claude: not found")), "PATH"),
    ("harness auth",
     dict(honours_image=True,
          toolbox_stamp=lambda: {"variant": "linux-amd64-glibc", "harnesses": ["claude"],
                                 "packages": {"@anthropic-ai/claude-code": "2.1.1"}},
          auth_route=lambda: AuthRoute(name="provider", endpoint="", requires=(("KEY",),),
                                       remedy="name KEY in `box.env`"),
          env_in_box=lambda names: {},
          resolve_digest=lambda img: "sha256:aaa",
          image_platform=lambda img: ("linux", "amd64", "glibc")),
     "name KEY"),
    ("harness answer", dict(harness_answers=lambda: (False, "Not logged in", "auth")), "sign in"),
    ("network", dict(auth_route=lambda: AuthRoute(name="provider",
                                                  endpoint="https://example.invalid/v1",
                                                  requires=()),
                     harness_reachable=lambda: (False, "timed out")),
     "box.network"),
])
def test_a_failing_harness_station_expires_naming_it_and_its_remedy(station, probes, expected):
    proof = _image_proof() if station == "harness auth" else _proof()
    if proof.image:
        proof.toolchain = ""
        probes["machine_stamp"] = lambda: ""

    updated = bp.recheck_harness(proof, _probes(**probes))

    assert updated is not None and not updated.ok
    failure = next(f for f in updated.failures() if f.check == station)
    assert expected in failure.remedy or expected in failure.message
    assert station in bp._the_failure_said(updated, "run it")


# ── any other moved fact expires the whole proof ────────────────────────────────────────────────

@pytest.mark.parametrize("proof_over,fresh", [
    ({}, dict(machine="claude 2.1.1", variant="", commands="EDITED")),
])
def test_a_harness_change_with_commands_expires_whole_without_a_recheck(
        tmp_path, monkeypatch, proof_over, fresh):
    monkeypatch.setattr(bp, "PROOF_DIR", tmp_path)
    proof = _proof(**proof_over)
    calls: list[int] = []

    why = bp._freshness_reason(
        proof, digest="", variant=fresh["variant"], commands=fresh["commands"], run_it="run it",
        machine=fresh["machine"], recheck=lambda p: calls.append(1) or bp._proof())

    assert isinstance(why, bp.Expired) and calls == [], why


@pytest.mark.parametrize("moved,over", [
    ("digest", dict(digest="sha256:bbb")),
    ("commands", dict(commands="EDITED")),
    ("toolbox", dict(variant="linux-arm64-musl")),
])
def test_an_image_harness_change_with_any_other_moved_fact_expires_whole(moved, over,
                                                                           monkeypatch, tmp_path):
    monkeypatch.setattr(bp, "PROOF_DIR", tmp_path)
    bp._toolchain_of = lambda img: "os=debian 12\npython=Python 3.12"  # same toolchain only
    proof = _image_proof()
    calls: list[int] = []
    why = bp._freshness_reason(
        proof, digest=over.get("digest", proof.digest),
        variant=over.get("variant", proof.toolbox),
        commands=over.get("commands", proof.commands_hash), run_it="run it",
        harness="claude 2.1.1", recheck=lambda p: calls.append(1) or proof)

    assert isinstance(why, bp.Expired), (moved, why)
    assert calls == []


# ── unreadable is not changed, and the re-check runs once per new harness version ───────────────

@pytest.mark.parametrize("over,machine", [
    (dict(toolchain="claude 2.1.0"), ""),
    (dict(toolchain=""), "claude 2.1.1"),
])
def test_an_unreadable_host_harness_version_keeps_todays_cannot_say_behaviour(
        tmp_path, monkeypatch, over, machine):
    monkeypatch.setattr(bp, "PROOF_DIR", tmp_path)
    proof = _proof(**over)
    calls: list[int] = []

    why = bp._freshness_reason(
        proof, digest="", variant="", commands="c1", run_it="run it", machine=machine,
        recheck=lambda p: calls.append(1) or proof)

    assert why is None and calls == []


@pytest.mark.parametrize("old,fresh", [("", "claude 2.1.0"), ("claude 2.0.0", "")])
def test_an_unreadable_image_harness_version_keeps_todays_cannot_say_behaviour(
        tmp_path, monkeypatch, old, fresh):
    monkeypatch.setattr(bp, "PROOF_DIR", tmp_path)
    proof = _image_proof(harness=old)
    calls: list[int] = []

    why = bp._freshness_reason(
        proof, digest=proof.digest, variant=proof.toolbox, commands="c1", run_it="run it",
        harness=fresh, recheck=lambda p: calls.append(1) or proof)

    assert why is None and calls == []


def test_a_harness_recheck_that_cannot_start_keeps_todays_answer_and_is_not_retried(
        tmp_path, monkeypatch):
    monkeypatch.setattr(bp, "PROOF_DIR", tmp_path)
    proof = _proof()
    calls: list[int] = []
    probes = _probes(box_start_error=lambda: "docker daemon unavailable")

    why = bp._freshness_reason(
        proof, digest="", variant="", commands="c1", run_it="run it", machine="claude 2.1.1",
        recheck=lambda p: calls.append(1) or bp.recheck_harness(p, probes))

    assert isinstance(why, bp.Expired) and "the harness changed" in why
    assert calls == [1], "the re-check ran once and could not start a box"
    # same version next tick: no new attempt
    again = bp._freshness_reason(
        proof, digest="", variant="", commands="c1", run_it="run it", machine="claude 2.1.1",
        recheck=lambda p: calls.append(1) or proof)
    assert isinstance(again, bp.Expired) and calls == [1]

    # a new version is a new reason to try once
    newer = bp._freshness_reason(
        proof, digest="", variant="", commands="c1", run_it="run it", machine="claude 2.1.2",
        recheck=lambda p: calls.append(1) or bp.recheck_harness(p, _probes(
            machine_stamp=lambda: "claude 2.1.2")))
    assert newer is None and calls == [1, 1]


def test_the_toolbox_harness_version_is_recorded_and_reloaded(tmp_path, monkeypatch):
    monkeypatch.setattr(bp, "PROOF_DIR", tmp_path)
    proof = _image_proof(harness="")
    bp.save(proof)

    assert bp.load("acme", root=tmp_path).harness == ""
    assert json.loads((tmp_path / "acme.json").read_text())["harness"] == ""


def test_the_gate_refreshes_a_host_proof_through_the_box_and_never_runs_the_gates(
        tmp_path, monkeypatch):
    from contextlib import contextmanager

    from beeverforge.contracts.project import Project
    from beeverforge.loader import load_manifest
    from beeverforge.orchestrator.validation import gate_commands

    monkeypatch.setattr(bp, "PROOF_DIR", tmp_path / "proofs")
    monkeypatch.setenv("BEEVERFORGE_PROOFS", str(tmp_path / "proofs"))
    monkeypatch.setenv("BEEVERFORGE_OWN_WORK", "1")
    monkeypatch.setenv("HOME", str(tmp_path))
    repo = tmp_path / "repo"
    (repo / ".beeverforge").mkdir(parents=True)
    (repo / ".beeverforge" / "project.yaml").write_text(
        "version: 1\nsetup: ['true']\nvalidate:\n  test: 'true'\n")
    project = Project(name="acme", repo_path=str(repo))
    manifest = load_manifest(project)
    commands = bp._hash_commands(list(manifest.setup), gate_commands(manifest.validation),
                                 bp.component_gates(manifest))
    old = bp.Proof(project="acme", image="", ok=True, commands_hash=commands,
                   toolchain="claude 2.1.0", harness="claude 2.1.0", at="2026-12-01T00:00:00Z",
                   findings=[bp.Finding("box", True, "the box starts"),
                             bp.Finding("setup", True, "1 command(s)"),
                             bp.Finding("validate", True, "1 gate(s) green"),
                             bp.Finding("harness", True, "claude 2.1.0")])
    bp.save(old)
    monkeypatch.setattr(bp, "_machine_version", lambda project: "claude 2.1.1")
    ran: list[str] = []
    probes = _probes(
        machine_stamp=lambda: "claude 2.1.1",
        setup_commands=lambda: (_ for _ in ()).throw(AssertionError("ran setup:")),
        validate_commands=lambda: (_ for _ in ()).throw(AssertionError("ran validate:")),
        run_in_box=lambda cmd: (ran.append(cmd), (0, "claude 2.1.1\n"))[1])

    @contextmanager
    def fake_box_probes(*args, **kwargs):
        yield probes

    monkeypatch.setattr(bp, "box_probes", fake_box_probes)

    assert bp.gate_reason(project, sandbox="worktree") is None

    fresh = bp.load("acme")
    assert fresh.toolchain == "claude 2.1.1" and fresh.at != old.at
    assert ran == ["claude --version"]
    assert bp.gate_reason(project, sandbox="worktree") is None
    assert ran == ["claude --version"], "a second tick did not re-check the same version"


def test_the_freshness_check_expires_with_the_failing_station_and_remedy(tmp_path, monkeypatch):
    monkeypatch.setattr(bp, "PROOF_DIR", tmp_path)
    proof = _proof()
    bp.save(proof)
    probes = _probes(harness_answers=lambda: (False, "Not logged in", "auth"))

    why = bp._freshness_reason(
        proof, digest="", variant="", commands="c1", run_it="run it", machine="claude 2.1.1",
        recheck=lambda p: bp.recheck_harness(p, probes, at="2026-12-19T12:00:00Z"))

    assert isinstance(why, bp.Expired)
    assert "the last box proof FAILED" in why
    assert "harness answer" in why and "sign in" in why
    assert bp.load("acme", root=tmp_path).ok is False
