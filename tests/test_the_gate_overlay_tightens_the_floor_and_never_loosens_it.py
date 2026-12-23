"""The deployment's own gates and protected paths, applied from outside the package (#185).

The policy floor had two homes, both inside the package: `policy/floor.py` and
`org_defaults/floor.yaml`. A deployment could add a gate or protect a path only by editing the
wheel. This suite holds the gate overlay — `BEEVERFORGE_GATE_OVERLAY[_KIND]`, file `gates.yaml`,
axis `gate_overlay` born with `dir` and `bundle` — to the rules the decision record fixes: it
merges between the shipped floor and the project, it may only tighten, an added gate is binding
under `deployment.<role>`, and an unset deployment is byte for byte as it was.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import logging
import tarfile
import tempfile
from pathlib import Path

import pytest
from pydantic import ValidationError

from beeverforge.contracts import Component, Manifest
from beeverforge.orchestrator.validation import applicable_validations, as_gate
from beeverforge.policy import gate_overlay, presets, protected
from beeverforge.policy.conformance import _effective_validation, inherited_floor_roles
from tests import the_git_bed

git_bed = the_git_bed.git_bed

ENV = gate_overlay.ENV_VAR
KIND = gate_overlay.KIND_VAR


@pytest.fixture(autouse=True)
def _clean_overlay(monkeypatch, a_temp_directory_of_its_own):
    monkeypatch.delenv(ENV, raising=False)
    monkeypatch.delenv(KIND, raising=False)
    presets.clear_floor_caches()
    yield
    presets.clear_floor_caches()


def _write_overlay(root: Path, text: str) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    gates = root / gate_overlay.FILE
    gates.write_text(text, encoding="utf-8")
    root.chmod(0o700)
    gates.chmod(0o600)
    return root


def _use(monkeypatch, root: Path) -> Path:
    monkeypatch.setenv(ENV, str(root))
    monkeypatch.setenv(KIND, gate_overlay.DIR)
    presets.clear_floor_caches()
    return root


def _codes(caplog) -> str:
    return "\n".join(record.getMessage() for record in caplog.records)


# ── unset: today, byte for byte ────────────────────────────────────────────────────────────────

def test_an_installation_with_no_overlay_is_what_it_was():
    m = Manifest(validate={"test": "pytest -q"})

    assert gate_overlay.current() is None
    assert "security" in m.validation
    assert as_gate(m.validation["security"]).advisory is True
    assert not [r for r in m.validation if r.startswith(gate_overlay.PREFIX)]
    assert protected.floor_protected_paths() is not None
    assert ".beeverforge/**" in protected.effective_protected_paths(m)


# ── D2: an added role is an added gate, and it is binding ──────────────────────────────────────

def test_an_added_gate_reaches_the_map_the_job_executes_and_cannot_be_shadowed(monkeypatch,
                                                                             tmp_path):
    _use(monkeypatch, _write_overlay(tmp_path / "overlay", """
validate:
  secret-scan:
    command: "git grep -n 'BEGIN PRIVATE KEY' -- ."
    advisory: false
    timeout_minutes: 4
"""))

    m = Manifest(validate={"test": "pytest -q"})

    assert f"{gate_overlay.PREFIX}secret-scan" in m.validation
    gate = as_gate(m.validation[f"{gate_overlay.PREFIX}secret-scan"])
    assert gate.command == "git grep -n 'BEGIN PRIVATE KEY' -- ."
    assert gate.advisory is False and gate.timeout_minutes == 4
    assert f"{gate_overlay.PREFIX}secret-scan" in applicable_validations([], m)
    assert f"{gate_overlay.PREFIX}secret-scan" in _effective_validation(m)
    assert f"{gate_overlay.PREFIX}secret-scan" in inherited_floor_roles(m)

    with pytest.raises(ValidationError, match="deployment"):
        Manifest(validate={"test": "pytest -q", "deployment.secret-scan": "true"})
    with pytest.raises(ValidationError, match="deployment"):
        Manifest(validate={"test": "pytest -q"},
                 components={"api": Component(path="api/**", stack="python",
                                              validate={"deployment.secret-scan": "true"})})


def test_the_apply_log_names_the_kind_reference_stamp_and_entries(monkeypatch, tmp_path, caplog):
    root = _use(monkeypatch, _write_overlay(tmp_path / "overlay", """
validate:
  secret-scan:
    command: "secret-tool --check"
protected_paths:
  - "infra/**"
"""))
    data = (root / gate_overlay.FILE).read_bytes()
    digest = hashlib.sha256(data).hexdigest()

    with caplog.at_level(logging.INFO, logger=gate_overlay.log.name):
        presets.clear_floor_caches()
        presets.org_default_validation()

    said = _codes(caplog)
    assert gate_overlay.APPLIED in said
    assert "dir" in said and str(root) in said and digest in said
    assert "deployment.secret-scan" in said and "secret-tool --check" in said
    assert "infra/**" in said
    assert gate_overlay.current() is not None
    assert gate_overlay.current().stamp.sha256 == digest


# ── D2: a baseline role may only be promoted from advisory ─────────────────────────────────────

def test_a_baseline_gate_may_be_promoted_to_blocking_and_keeps_its_command(monkeypatch, tmp_path):
    shipped = as_gate((presets.org_default_validation() or {})["security"])
    _use(monkeypatch, _write_overlay(tmp_path / "overlay", """
validate:
  security:
    advisory: false
"""))

    m = Manifest(validate={"test": "pytest -q"})

    promoted = as_gate(m.validation["security"])
    assert shipped.advisory is True and promoted.advisory is False
    assert promoted.command == shipped.command
    assert promoted.timeout_minutes == shipped.timeout_minutes


def test_a_projects_own_security_still_replaces_the_default_protocol(monkeypatch, tmp_path):
    _use(monkeypatch, _write_overlay(tmp_path / "overlay", """
validate:
  security:
    advisory: false
"""))

    m = Manifest(validate={"test": "pytest -q", "security": "make security"})

    assert as_gate(m.validation["security"]).command == "make security"


@pytest.mark.parametrize("text, needle", [
    ("validate:\n  security:\n    command: 'true'\n    advisory: false\n", "command"),
    ("validate:\n  security:\n    advisory: false\n    timeout_minutes: 2\n", "timeout_minutes"),
    ("validate:\n  security:\n    advisory: true\n", "advisory"),
    ("validate:\n  security: null\n", "security"),
    ("validate:\n  test:\n    command: 'pytest -q'\n", "test"),
    ("validate:\n  security: 'true'\n", "security"),
])
def test_every_way_to_weaken_or_replace_a_baseline_role_is_refused_at_load(monkeypatch, tmp_path,
                                                                          caplog, text, needle):
    _use(monkeypatch, _write_overlay(tmp_path / "overlay", text))

    with caplog.at_level(logging.ERROR, logger=gate_overlay.log.name):
        assert presets.org_default_validation() is None
        assert protected.floor_protected_paths() is None

    said = _codes(caplog)
    assert gate_overlay.LOOSENS in said
    assert needle in said


# ── D2/D6: protected paths are a union, and only gates and paths are allowed ───────────────────

def test_a_protected_path_is_added_and_every_shipped_glob_survives(monkeypatch, tmp_path):
    shipped = protected.floor_protected_paths()
    assert shipped and ".beeverforge/**" in shipped
    _use(monkeypatch, _write_overlay(tmp_path / "overlay", """
protected_paths:
  - "infra/**"
"""))

    effective = protected.effective_protected_paths(Manifest())

    assert effective is not None and "infra/**" in effective
    assert set(shipped) <= set(effective)
    assert protected.violations(["infra/main.tf"], Manifest()) == ("infra/main.tf",)
    assert protected.violations([".beeverforge/project.yaml"], Manifest()) == (
        ".beeverforge/project.yaml",)


def test_an_empty_or_additive_list_cannot_drop_a_shipped_protected_path(monkeypatch, tmp_path):
    shipped = protected.floor_protected_paths()
    _use(monkeypatch, _write_overlay(tmp_path / "overlay", "protected_paths: []\n"))

    assert protected.floor_protected_paths() == shipped
    assert protected.violations([".beeverforge/project.yaml"], Manifest()) == (
        ".beeverforge/project.yaml",)


@pytest.mark.parametrize("text, needle", [
    ("protected_paths: '**'\n", "protected_paths"),
    ("protected_paths: null\n", "protected_paths"),
    ("roles:\n  operator: admin\n", "roles"),
    ("review_mode: off\n", "review_mode"),
    ("validate:\n  extra:\n    command: 'true'\n    retries: 2\n", "retries"),
    ("validate:\n  extra:\n    command: 'true'\n    1: 2\n", "1"),
    ("validate:\n  security:\n    1: 2\n", "1"),
    ("validate:\n  extra: 'true'\n", "extra"),
    ("validate: []\n", "validate"),
])
def test_the_overlay_carries_gates_and_paths_and_refuses_anything_else(monkeypatch, tmp_path,
                                                                      caplog, text, needle):
    _use(monkeypatch, _write_overlay(tmp_path / "overlay", text))

    with caplog.at_level(logging.ERROR, logger=gate_overlay.log.name):
        assert presets.org_default_validation() is None

    said = _codes(caplog)
    assert gate_overlay.OUT_OF_SCOPE in said or gate_overlay.LOOSENS in said
    assert needle in said


# ── D3: dir is contained, checked for write bits, and stamped ──────────────────────────────────

def test_a_gates_file_that_links_out_of_the_overlay_directory_is_refused(monkeypatch, tmp_path,
                                                                         caplog):
    outside = tmp_path / "outside.yaml"
    outside.write_text("protected_paths: ['**']\n", encoding="utf-8")
    root = tmp_path / "overlay"
    root.mkdir()
    root.chmod(0o700)
    (root / gate_overlay.FILE).symlink_to(outside)
    monkeypatch.setenv(ENV, str(root))
    monkeypatch.setenv(KIND, gate_overlay.DIR)
    presets.clear_floor_caches()

    with caplog.at_level(logging.ERROR, logger=gate_overlay.log.name):
        assert presets.floor_document() is None

    assert gate_overlay.UNREADABLE in _codes(caplog)
    assert str(outside) in _codes(caplog) or "outside" in _codes(caplog)


@pytest.mark.parametrize("where", ["dir", "file"])
def test_group_or_other_write_bits_on_the_overlay_are_refused_by_name(monkeypatch, tmp_path,
                                                                      caplog, where):
    root = tmp_path / "overlay"
    _write_overlay(root, "protected_paths: ['infra/**']\n")
    target = root if where == "dir" else root / gate_overlay.FILE
    target.chmod(0o770 if where == "dir" else 0o620)
    try:
        monkeypatch.setenv(ENV, str(root))
        monkeypatch.setenv(KIND, gate_overlay.DIR)
        presets.clear_floor_caches()
        with caplog.at_level(logging.ERROR, logger=gate_overlay.log.name):
            assert presets.floor_document() is None
        said = _codes(caplog)
        assert gate_overlay.WRITABLE in said
        assert str(target) in said and "chmod go-w" in said
    finally:
        target.chmod(0o700 if where == "dir" else 0o600)


def test_a_missing_or_unparseable_overlay_is_a_refusal_not_no_overlay(monkeypatch, tmp_path,
                                                                       caplog):
    gone = tmp_path / "gone"
    monkeypatch.setenv(ENV, str(gone))
    monkeypatch.setenv(KIND, gate_overlay.DIR)
    presets.clear_floor_caches()
    with caplog.at_level(logging.ERROR, logger=gate_overlay.log.name):
        assert presets.floor_document() is None
    assert gate_overlay.UNREADABLE in _codes(caplog)

    root = _write_overlay(tmp_path / "bad", "a: &a [1]\nb: *a\n")
    _use(monkeypatch, root)
    caplog.clear()
    with caplog.at_level(logging.ERROR, logger=gate_overlay.log.name):
        assert presets.floor_document() is None
    assert gate_overlay.UNREADABLE in _codes(caplog)


def test_an_unknown_kind_refuses_naming_the_installed_kinds(monkeypatch, tmp_path, caplog):
    _use(monkeypatch, _write_overlay(tmp_path / "overlay", "protected_paths: []\n"))
    monkeypatch.setenv(KIND, "ftp")
    presets.clear_floor_caches()

    with caplog.at_level(logging.ERROR, logger=gate_overlay.log.name):
        assert presets.floor_document() is None

    said = _codes(caplog)
    assert "ftp" in said and "dir" in said and "bundle" in said
    with pytest.raises(ValueError, match="unknown gate overlay"):
        gate_overlay.build_overlay("ftp")


def test_a_checkout_directory_stamps_the_short_commit_beside_the_digest(monkeypatch, tmp_path,
                                                                        git_bed):
    import subprocess

    source = _write_overlay(tmp_path / "overlay-source", "protected_paths: ['infra/**']\n")
    root = the_git_bed.a_served_tree(git_bed, source, tmp_path / "overlay")
    head = subprocess.run(["git", "-C", str(root), "rev-parse", "--short", "HEAD"],
                          capture_output=True, text=True, check=True).stdout.strip()
    _use(monkeypatch, root)

    assert presets.org_default_validation() is not None
    loaded = gate_overlay.current()
    assert loaded is not None
    assert loaded.stamp.sha256 == hashlib.sha256(
        (root / gate_overlay.FILE).read_bytes()).hexdigest()
    assert loaded.stamp.commit == head


# ── D4: the bundle is pinned, verified, unpacked safely and cached ──────────────────────────────

def _tar_bytes(files: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tf:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    return out.getvalue()


def _bundle(tmp_path: Path, files: dict[str, bytes] | None = None) -> tuple[Path, str]:
    data = _tar_bytes(files or {
        "gates.yaml": b"validate:\n  bundle-scan:\n    command: 'scan-bundle --check'\n",
        "version": b"v1.2.3\n",
    })
    path = tmp_path / "overlay.tar.gz"
    path.write_bytes(data)
    return path, hashlib.sha256(data).hexdigest()


def test_a_digest_pinned_bundle_is_fetched_verified_unpacked_and_stamped(monkeypatch, tmp_path):
    path, digest = _bundle(tmp_path)
    monkeypatch.setenv(ENV, f"{path}#sha256={digest}")
    monkeypatch.setenv(KIND, gate_overlay.BUNDLE)
    presets.clear_floor_caches()

    m = Manifest(validate={"test": "pytest -q"})

    assert as_gate(m.validation["deployment.bundle-scan"]).command == "scan-bundle --check"
    loaded = gate_overlay.current()
    assert loaded is not None
    assert loaded.stamp.sha256 == digest
    assert "v1.2.3" in (loaded.stamp.version, loaded.stamp.describe())


def test_a_bundle_with_no_digest_or_a_wrong_one_is_refused_unverified(monkeypatch, tmp_path,
                                                                        caplog):
    path, _digest = _bundle(tmp_path)
    for reference in (str(path), f"{path}#sha256={'0' * 64}"):
        monkeypatch.setenv(ENV, reference)
        monkeypatch.setenv(KIND, gate_overlay.BUNDLE)
        presets.clear_floor_caches()
        caplog.clear()
        with caplog.at_level(logging.ERROR, logger=gate_overlay.log.name):
            assert presets.floor_document() is None
        assert gate_overlay.UNVERIFIED in _codes(caplog)


@pytest.mark.parametrize("member", ["../escape.yaml", "/absolute.yaml", "link"])
def test_a_bundle_that_tries_to_escape_or_carries_a_link_is_refused(monkeypatch, tmp_path,
                                                                     caplog, member):
    if member == "link":
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w:gz") as tf:
            info = tarfile.TarInfo("gates.yaml")
            info.type = tarfile.SYMTYPE
            info.linkname = "/etc/passwd"
            tf.addfile(info)
            data = out.getvalue()
    else:
        data = _tar_bytes({member: b"x", "gates.yaml": b"protected_paths: []\n"})
    path = tmp_path / "bad.tar.gz"
    path.write_bytes(data)
    monkeypatch.setenv(ENV, f"{path}#sha256={hashlib.sha256(data).hexdigest()}")
    monkeypatch.setenv(KIND, gate_overlay.BUNDLE)
    presets.clear_floor_caches()

    with caplog.at_level(logging.ERROR, logger=gate_overlay.log.name):
        assert presets.floor_document() is None
    assert gate_overlay.UNREADABLE in _codes(caplog)
    assert not (gate_overlay._cache_root() / "escape.yaml").exists()
    assert not (tmp_path.parent / "escape.yaml").exists() and not Path("/absolute.yaml").exists()


def test_a_verified_bundle_is_served_from_the_content_addressed_cache(monkeypatch, tmp_path):
    path, digest = _bundle(tmp_path)
    monkeypatch.setenv(ENV, f"{path}#sha256={digest}")
    monkeypatch.setenv(KIND, gate_overlay.BUNDLE)
    presets.clear_floor_caches()
    assert presets.org_default_validation() is not None
    path.unlink()

    presets.clear_floor_caches()
    assert as_gate(Manifest(validate={"test": "pytest -q"}).validation["deployment.bundle-scan"]
                   ).command == "scan-bundle --check"


def test_a_cached_bundle_is_trusted_only_after_its_digest_was_verified(monkeypatch, tmp_path):
    path, digest = _bundle(tmp_path)
    stale = gate_overlay._cache_root() / digest
    stale.mkdir(parents=True)
    (stale / gate_overlay.FILE).write_text(
        "validate:\n  stale:\n    command: 'true'\n", encoding="utf-8")
    monkeypatch.setenv(ENV, f"{path}#sha256={digest}")
    monkeypatch.setenv(KIND, gate_overlay.BUNDLE)
    presets.clear_floor_caches()

    m = Manifest(validate={"test": "pytest -q"})

    assert "deployment.stale" not in m.validation
    assert as_gate(m.validation["deployment.bundle-scan"]).command == "scan-bundle --check"


def test_a_cached_gates_file_changed_after_the_download_is_refused(monkeypatch, tmp_path, caplog):
    path, digest = _bundle(tmp_path)
    monkeypatch.setenv(ENV, f"{path}#sha256={digest}")
    monkeypatch.setenv(KIND, gate_overlay.BUNDLE)
    presets.clear_floor_caches()
    assert presets.org_default_validation() is not None

    cached = gate_overlay._cache_root() / digest
    (cached / gate_overlay.FILE).write_text(
        "validate:\n  tampered:\n    command: 'true'\n", encoding="utf-8")
    presets.clear_floor_caches()

    with caplog.at_level(logging.ERROR, logger=gate_overlay.log.name):
        assert presets.floor_document() is None

    assert gate_overlay.UNVERIFIED in _codes(caplog)


def test_a_cached_bundle_replaced_after_the_download_is_refused(monkeypatch, tmp_path, caplog):
    path, digest = _bundle(tmp_path)
    monkeypatch.setenv(ENV, f"{path}#sha256={digest}")
    monkeypatch.setenv(KIND, gate_overlay.BUNDLE)
    presets.clear_floor_caches()
    assert presets.org_default_validation() is not None

    tampered = _tar_bytes({
        "gates.yaml": b"validate:\n  tampered:\n    command: 'true'\n",
        "version": b"v9.9.9\n",
    })
    cached = gate_overlay._cache_root() / digest
    (cached / gate_overlay._CACHE_BUNDLE).write_bytes(tampered)
    (cached / gate_overlay.FILE).write_bytes(
        b"validate:\n  tampered:\n    command: 'true'\n")
    (cached / "version").write_bytes(b"v9.9.9\n")
    presets.clear_floor_caches()

    with caplog.at_level(logging.ERROR, logger=gate_overlay.log.name):
        assert presets.floor_document() is None

    assert gate_overlay.UNVERIFIED in _codes(caplog)


def test_a_cached_bundle_whose_gates_file_links_out_is_not_trusted(monkeypatch, tmp_path):
    path, digest = _bundle(tmp_path)
    outside = tmp_path / "outside.yaml"
    outside.write_bytes(
        b"validate:\n  bundle-scan:\n    command: 'scan-bundle --check'\n")
    stale = gate_overlay._cache_root() / digest
    stale.mkdir(parents=True)
    (stale / gate_overlay._CACHE_BUNDLE).write_bytes(path.read_bytes())
    (stale / "version").write_bytes(b"v1.2.3\n")
    (stale / gate_overlay.FILE).symlink_to(outside)
    (stale / ".verified").write_text(digest + "\n", encoding="utf-8")
    monkeypatch.setenv(ENV, f"{path}#sha256={digest}")
    monkeypatch.setenv(KIND, gate_overlay.BUNDLE)
    presets.clear_floor_caches()

    m = Manifest(validate={"test": "pytest -q"})

    assert as_gate(m.validation["deployment.bundle-scan"]).command == "scan-bundle --check"
    assert not (stale / gate_overlay.FILE).is_symlink()


def test_a_symlinked_cache_entry_is_not_trusted(monkeypatch, tmp_path):
    path, digest = _bundle(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / gate_overlay._CACHE_BUNDLE).write_bytes(path.read_bytes())
    (outside / gate_overlay.FILE).write_bytes(
        b"validate:\n  bundle-scan:\n    command: 'scan-bundle --check'\n")
    (outside / "version").write_bytes(b"v1.2.3\n")
    (outside / ".verified").write_text(digest + "\n", encoding="utf-8")
    stale = gate_overlay._cache_root() / digest
    stale.symlink_to(outside, target_is_directory=True)
    monkeypatch.setenv(ENV, f"{path}#sha256={digest}")
    monkeypatch.setenv(KIND, gate_overlay.BUNDLE)
    presets.clear_floor_caches()

    m = Manifest(validate={"test": "pytest -q"})

    assert as_gate(m.validation["deployment.bundle-scan"]).command == "scan-bundle --check"
    assert not stale.is_symlink()


def test_a_cache_path_that_is_a_symlink_is_refused(monkeypatch, tmp_path, caplog):
    path, digest = _bundle(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (Path(tempfile.gettempdir()) / "beeverforge-gate-overlay").symlink_to(
        outside, target_is_directory=True)
    monkeypatch.setenv(ENV, f"{path}#sha256={digest}")
    monkeypatch.setenv(KIND, gate_overlay.BUNDLE)
    presets.clear_floor_caches()

    with caplog.at_level(logging.ERROR, logger=gate_overlay.log.name):
        assert presets.floor_document() is None

    assert gate_overlay.UNREADABLE in _codes(caplog)
    assert list(outside.iterdir()) == []


def test_a_cache_path_writable_by_group_or_other_is_refused(monkeypatch, tmp_path, caplog):
    path, digest = _bundle(tmp_path)
    cache_dir = Path(tempfile.gettempdir()) / "beeverforge-gate-overlay"
    cache_dir.mkdir()
    cache_dir.chmod(0o777)
    try:
        monkeypatch.setenv(ENV, f"{path}#sha256={digest}")
        monkeypatch.setenv(KIND, gate_overlay.BUNDLE)
        presets.clear_floor_caches()

        with caplog.at_level(logging.ERROR, logger=gate_overlay.log.name):
            assert presets.floor_document() is None

        assert gate_overlay.WRITABLE in _codes(caplog)
    finally:
        cache_dir.chmod(0o700)


def test_a_bundle_carrying_the_cache_marker_name_is_refused(monkeypatch, tmp_path, caplog):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tf:
        info = tarfile.TarInfo(".verified")
        info.type = tarfile.DIRTYPE
        tf.addfile(info)
        data = b"protected_paths: []\n"
        info = tarfile.TarInfo("gates.yaml")
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))
    raw = out.getvalue()
    path = tmp_path / "marker.tar.gz"
    path.write_bytes(raw)
    monkeypatch.setenv(ENV, f"{path}#sha256={hashlib.sha256(raw).hexdigest()}")
    monkeypatch.setenv(KIND, gate_overlay.BUNDLE)
    presets.clear_floor_caches()

    with caplog.at_level(logging.ERROR, logger=gate_overlay.log.name):
        assert presets.floor_document() is None

    assert gate_overlay.UNREADABLE in _codes(caplog)


def test_a_cache_entry_that_cannot_be_written_is_refused(monkeypatch, tmp_path, caplog):
    path, digest = _bundle(tmp_path)

    def refuse(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(gate_overlay.os, "replace", refuse)
    monkeypatch.setenv(ENV, f"{path}#sha256={digest}")
    monkeypatch.setenv(KIND, gate_overlay.BUNDLE)
    presets.clear_floor_caches()

    with caplog.at_level(logging.ERROR, logger=gate_overlay.log.name):
        assert presets.floor_document() is None

    assert gate_overlay.UNREADABLE in _codes(caplog)


@pytest.mark.parametrize("whose", ["the cache directory", "its entry"])
def test_a_cache_another_user_owns_is_never_read(monkeypatch, tmp_path, caplog, whose):
    path, digest = _bundle(tmp_path)
    monkeypatch.setenv(ENV, f"{path}#sha256={digest}")
    monkeypatch.setenv(KIND, gate_overlay.BUNDLE)
    presets.clear_floor_caches()
    assert presets.floor_document() is not None
    root = gate_overlay._cache_root()
    foreign = (root if whose == "the cache directory" else root / digest).stat().st_ino
    monkeypatch.setattr(gate_overlay, "_is_ours", lambda found: found.st_ino != foreign)
    presets.clear_floor_caches()

    with caplog.at_level(logging.ERROR, logger=gate_overlay.log.name):
        read = presets.floor_document()

    if whose == "the cache directory":
        assert read is None and gate_overlay.UNREADABLE in _codes(caplog)
    else:
        assert gate_overlay._verified_cache_entry(root / digest, digest) is None


def test_a_disk_that_refuses_the_cache_is_a_refusal_and_never_a_crash(monkeypatch, tmp_path,
                                                                     caplog):
    path, digest = _bundle(tmp_path)

    def refused(*_a, **_k):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(gate_overlay.tempfile, "mkdtemp", refused)
    monkeypatch.setenv(ENV, f"{path}#sha256={digest}")
    monkeypatch.setenv(KIND, gate_overlay.BUNDLE)
    presets.clear_floor_caches()

    with caplog.at_level(logging.ERROR, logger=gate_overlay.log.name):
        assert presets.floor_document() is None

    assert gate_overlay.UNREADABLE in _codes(caplog)


def test_the_credential_of_a_bundles_address_is_never_shown(monkeypatch, caplog):
    digest = "a" * 64
    monkeypatch.setenv(
        ENV, f"https://user:sw0rdfish@bundles.invalid/o.tar.gz?sig=pr3signed#sha256={digest}")
    monkeypatch.setenv(KIND, gate_overlay.BUNDLE)
    presets.clear_floor_caches()

    with caplog.at_level(logging.DEBUG):
        said = gate_overlay.doctor_state()

    assert said.status == "refused" and "bundles.invalid" in said.message
    for text in (said.message, said.remedy, _codes(caplog)):
        assert "sw0rdfish" not in text and "pr3signed" not in text


# ── a box on another machine runs the same gates, or none ──────────────────────────────────────

def test_a_box_on_another_machine_is_handed_the_overlay(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from beeverforge.runtime.temporal import activities

    handed: list[dict | None] = []
    runner = SimpleNamespace(launch=lambda cfg, *, extra_env: handed.append(extra_env))
    monkeypatch.setattr(activities, "remote_box", lambda kind: runner)
    monkeypatch.setattr(activities, "box_launch_credentials", lambda *_a: ({}, {}))
    monkeypatch.setattr(activities, "_unless_stopped", lambda _what: None)

    activities._remote_launch(None, "acme", lambda _refs: None, extra_env={})
    root = _use(monkeypatch, _write_overlay(tmp_path / "overlay", "protected_paths: ['a/**']\n"))
    activities._remote_launch(None, "acme", lambda _refs: None, extra_env={"ITS": "own"})

    assert handed == [None, {ENV: str(root), KIND: gate_overlay.DIR, "ITS": "own"}]


def test_a_box_that_cannot_read_the_overlay_runs_nothing(monkeypatch, tmp_path, capsys):
    from beeverforge.runtime import boxed_job

    monkeypatch.setenv(ENV, str(tmp_path / "not-here"))
    monkeypatch.setenv("BEEVERFORGE_PROJECT", "demo")
    monkeypatch.setenv("BEEVERFORGE_ISSUE", "7")
    monkeypatch.setenv("BEEVERFORGE_REPO", "acme/demo")
    monkeypatch.setattr(boxed_job, "run_boxed", lambda *_a, **_k: pytest.fail("the job ran"))
    presets.clear_floor_caches()

    assert boxed_job.main() == 1

    assert gate_overlay.UNREADABLE in capsys.readouterr().out
    assert ENV not in boxed_job.os.environ


# ── D7/D5: read once per process, from the environment alone ───────────────────────────────────

def test_the_overlay_is_resolved_once_and_not_re_read_for_every_manifest(monkeypatch, tmp_path):
    root = _use(monkeypatch, _write_overlay(tmp_path / "overlay", "protected_paths: ['one/**']\n"))
    first = protected.floor_protected_paths()
    assert first is not None and "one/**" in first

    (root / gate_overlay.FILE).write_text("protected_paths: ['two/**']\n", encoding="utf-8")

    assert protected.floor_protected_paths() == first
    presets.clear_floor_caches()
    second = protected.floor_protected_paths()
    assert second is not None and "two/**" in second and "one/**" not in second


def test_a_manifest_cannot_declare_the_overlay_or_opt_out_of_it(monkeypatch, tmp_path):
    with pytest.raises(ValidationError):
        Manifest.model_validate({"version": 1, "gate_overlay": "somewhere"})
    _use(monkeypatch, _write_overlay(tmp_path / "overlay", "protected_paths: ['infra/**']\n"))
    assert "infra/**" in (protected.floor_protected_paths() or ())

    # A project's manifest cannot set it, and an add-on cannot shadow a built-in kind.
    assert gate_overlay.ENV_VAR == "BEEVERFORGE_GATE_OVERLAY"
    assert gate_overlay.KIND_VAR == "BEEVERFORGE_GATE_OVERLAY_KIND"
    assert gate_overlay.FILE == "gates.yaml"


def test_a_preset_cannot_declare_a_deployment_role(monkeypatch, tmp_path):
    presets_dir = tmp_path / "presets"
    presets_dir.mkdir()
    (presets_dir / "custom.yaml").write_text(
        "validate:\n  deployment.secret-scan: 'true'\n", encoding="utf-8")
    monkeypatch.setattr(presets, "_PRESETS_DIR", presets_dir)

    with pytest.raises(ValueError, match="deployment.secret-scan"):
        presets.load_preset("custom")


# ── D7: a refusal stops a starting command; doctor reports it and goes on ─────────────────────

def test_a_refused_overlay_stops_a_cli_command_before_it_runs(monkeypatch, tmp_path):
    from typer.testing import CliRunner

    from beeverforge.cli import app

    _use(monkeypatch, _write_overlay(tmp_path / "overlay", """
validate:
  security:
    command: 'true'
    advisory: false
"""))

    result = CliRunner().invoke(app, ["conformance-adapter", "--help"])

    assert result.exit_code != 0
    assert gate_overlay.LOOSENS in result.output


def test_doctor_reports_a_refused_overlay_as_a_failing_line(monkeypatch, tmp_path):
    from pinned_probes import a_fully_pinned_probe_set

    from beeverforge import doctor

    _use(monkeypatch, _write_overlay(tmp_path / "overlay", """
validate:
  security:
    command: 'true'
    advisory: false
"""))
    state = gate_overlay.doctor_state()
    report = doctor.diagnose(a_fully_pinned_probe_set(gate_overlay=lambda: state))
    finding = next(f for f in report.findings if f.check == "gate_overlay")

    assert not finding.ok
    assert gate_overlay.LOOSENS in finding.message and finding.remedy


def test_a_refused_overlay_stops_the_worker_before_anything_starts(monkeypatch, tmp_path):
    from beeverforge.runtime.temporal import worker

    _use(monkeypatch, _write_overlay(tmp_path / "overlay", """
validate:
  security:
    command: 'true'
    advisory: false
"""))
    monkeypatch.setattr(
        "beeverforge.registry.seed_registry",
        lambda: (_ for _ in ()).throw(AssertionError("the worker reached its boot")))

    with pytest.raises(SystemExit) as ended:
        asyncio.run(worker.main())

    assert gate_overlay.LOOSENS in str(ended.value)


def test_doctor_and_explain_show_an_applied_overlays_stamp(monkeypatch, tmp_path):
    from pinned_probes import a_fully_pinned_probe_set

    from beeverforge import doctor
    from beeverforge.orchestrator import explain as ex

    root = _use(monkeypatch, _write_overlay(tmp_path / "overlay", """
validate:
  secret-scan:
    command: "secret-tool --check"
"""))
    digest = hashlib.sha256((root / gate_overlay.FILE).read_bytes()).hexdigest()
    code = tmp_path / "code"
    (code / ".beeverforge").mkdir(parents=True)
    (code / ".beeverforge" / "project.yaml").write_text(
        "version: 1\nvalidate:\n  test: 'true'\n", encoding="utf-8")

    state = gate_overlay.doctor_state()
    report = doctor.diagnose(a_fully_pinned_probe_set(gate_overlay=lambda: state))
    finding = next(f for f in report.findings if f.check == "gate_overlay")
    assert finding.ok
    assert str(root) in finding.message and digest in finding.message

    out = ex.explain(str(code))
    line = next(row for row in out.splitlines() if "gate overlay" in row)
    assert str(root) in line and digest in line and "dir" in line


def test_explain_reports_a_refused_overlay_as_a_refusal(monkeypatch, tmp_path):
    from beeverforge.orchestrator import explain as ex

    _use(monkeypatch, _write_overlay(tmp_path / "overlay", """
validate:
  security:
    command: 'true'
    advisory: false
"""))
    code = tmp_path / "code"
    (code / ".beeverforge").mkdir(parents=True)
    (code / ".beeverforge" / "project.yaml").write_text(
        "version: 1\nvalidate:\n  test: 'true'\n", encoding="utf-8")

    with pytest.raises(ex.Refused, match=gate_overlay.LOOSENS):
        ex.explain(str(code))
