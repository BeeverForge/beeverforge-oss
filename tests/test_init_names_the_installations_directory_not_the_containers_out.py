"""#56 — `init`'s lines about the file it writes never name the container's `/out`.

`install.sh` mounts the installation's directory at `/out` and runs `init --out /out/.env.compose`.
A test machine cannot write `/out`, so the mount point is pointed at a temporary directory
(`beeverforge.cli._CONTAINER_MOUNT`), which is the same shape: a destination under the mount.
"""

from __future__ import annotations

import pathlib

import pytest
from typer.testing import CliRunner

from beeverforge import cli
from beeverforge.cli import app

ROOT = pathlib.Path(__file__).resolve().parents[1]
HOST = "/home/someone/beeverforge"


def _vendor_flags() -> list[str]:
    e2e = (ROOT / "scripts" / "e2e-in-container.sh").read_text()
    supplied = e2e.split("set -- \"$@\" --", 1)[1].split("\n\n")[0]
    return [w for w in supplied.replace("\\\n", " ").split() if w]


@pytest.fixture
def mount(tmp_path, monkeypatch):
    """The mount point, a work directory of the test's own, and the installer's declaration."""
    where = tmp_path / "out"
    where.mkdir()
    monkeypatch.setattr(cli, "_CONTAINER_MOUNT", str(where))
    monkeypatch.setenv("BEEVERFORGE_WORK_DIR", str(tmp_path / "work"))
    monkeypatch.setenv("BEEVERFORGE_INSTALLER", "1")
    monkeypatch.setenv("BEEVERFORGE_HOST_DIR", HOST)
    return where


def _init(where: pathlib.Path, *extra: str):
    return CliRunner().invoke(
        app, ["init", "--out", str(where / ".env.compose"), "--runtime", "compose",
              *_vendor_flags(), *extra])


def test_success_names_the_host_directorys_file(mount):
    result = _init(mount)
    assert result.exit_code == 0, result.output
    assert f"✓ wrote {HOST}/.env.compose (0600)" in result.output
    assert str(mount) not in result.output


def test_the_file_is_still_written_to_the_out_path(mount):
    _init(mount)
    assert (mount / ".env.compose").is_file()


def test_an_existing_file_is_refused_naming_the_host_file(mount):
    (mount / ".env.compose").write_text("X=1\n")
    result = _init(mount)
    assert result.exit_code == 2
    assert f"✗ {HOST}/.env.compose already exists" in result.output
    assert str(mount) not in result.output


def test_an_unreadable_file_is_refused_naming_the_host_file(mount, monkeypatch):
    target = mount / ".env.compose"
    target.write_text("X=1\n")
    real = pathlib.Path.read_text

    def refuse(self, *a, **k):
        if self == target:
            raise PermissionError(13, "Permission denied")
        return real(self, *a, **k)

    monkeypatch.setattr(pathlib.Path, "read_text", refuse)
    result = _init(mount, "--force")
    assert result.exit_code == 2
    assert f"could not read {HOST}/.env.compose" in result.output
    assert str(mount) not in result.output


def test_an_unbindable_kept_work_dir_names_the_host_file(mount, monkeypatch):
    monkeypatch.delenv("BEEVERFORGE_WORK_DIR")
    monkeypatch.setenv("HOME", str(mount.parent / "home"))
    (mount / ".env.compose").write_text("BEEVERFORGE_WORK_DIR=~/relative\n")
    result = _init(mount, "--force")
    assert result.exit_code == 2, result.output
    assert f"✗ {HOST}/.env.compose sets BEEVERFORGE_WORK_DIR" in result.output
    assert str(mount) not in result.output


def test_an_uncreatable_work_dir_names_the_host_file(mount, monkeypatch):
    blocker = mount.parent / "blocker"
    blocker.write_text("")
    monkeypatch.setenv("BEEVERFORGE_WORK_DIR", str(blocker / "work"))
    result = _init(mount)
    assert result.exit_code == 2, result.output
    assert f"BEEVERFORGE_WORK_DIR in {HOST}/.env.compose" in result.output
    assert str(mount) not in result.output


def test_without_the_host_directory_the_file_is_named_from_the_mounted_directory(
        mount, monkeypatch):
    """The README's by-hand `docker run`: no installer, no host variable."""
    monkeypatch.delenv("BEEVERFORGE_HOST_DIR")
    monkeypatch.delenv("BEEVERFORGE_INSTALLER")
    monkeypatch.chdir(mount)  # the image's working directory IS the mount
    result = _init(mount)
    assert result.exit_code == 0, result.output
    assert "✓ wrote ./.env.compose in the directory you mounted (0600)" in result.output
    assert str(mount) not in result.output


def test_a_path_outside_the_mount_is_named_as_it_is(mount, tmp_path):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    result = _init(elsewhere)
    assert f"✓ wrote {elsewhere}/.env.compose (0600)" in result.output


# ── the closing line, by hand (the issue's comment of 2026-10-18) ────────────────────────────────


@pytest.fixture
def by_hand(mount, monkeypatch, tmp_path):
    """A run by hand in the CLI image: no installer, and a working directory OUTSIDE the mount
    (`-w /`), which named the file `out/.env.compose` in the closing line."""
    monkeypatch.delenv("BEEVERFORGE_INSTALLER")
    monkeypatch.chdir(tmp_path)
    return mount


def test_a_by_hand_run_is_told_to_start_compose_in_the_directory_it_mounted(by_hand, monkeypatch):
    monkeypatch.delenv("BEEVERFORGE_HOST_DIR")
    result = _init(by_hand)
    assert result.exit_code == 0, result.output
    then = [line for line in result.output.splitlines() if line.startswith("then:")]
    assert then == ["then: in the directory you mounted, "
                    "`docker compose --env-file .env.compose up -d`"], result.output
    assert str(by_hand) not in result.output
    assert "out/.env.compose" not in result.output


def test_a_by_hand_run_that_names_its_directory_is_told_that_directory(by_hand):
    result = _init(by_hand)
    assert result.exit_code == 0, result.output
    assert (f"then: in {HOST}, `docker compose --env-file .env.compose up -d`"
            in result.output), result.output
    assert str(by_hand) not in result.output


def test_a_file_outside_the_mount_is_named_as_before(mount, monkeypatch, tmp_path):
    monkeypatch.delenv("BEEVERFORGE_INSTALLER")
    monkeypatch.chdir(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    result = _init(elsewhere)
    assert result.exit_code == 0, result.output
    assert "then: `docker compose --env-file elsewhere/.env.compose up -d`" in result.output
