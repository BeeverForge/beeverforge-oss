"""The doctor fails a project whose registered `repo_path` no job can clone (#937).

Seen on a deployment: the registered directory lived in the worker container's own layer and went
with it, the manifest was named by an absolute path so it still loaded, and `doctor` answered "can
run a ticket" about a project whose next job parked on the clone. The repositories here are real,
and each verdict is compared with the clone a job makes (`container._materialize_workspace`).
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
import the_git_bed
from pinned_probes import a_fully_pinned_probe_set

from beeverforge import doctor, namespace
from beeverforge.adapters.sandbox.container import _materialize_workspace
from beeverforge.contracts.project import Project

git_bed = the_git_bed.git_bed

MANIFEST = "version: 1\nvalidate: {test: pytest -q}\n"


@pytest.fixture
def shop(git_bed, tmp_path: Path) -> Path:
    return the_git_bed.a_repository_with_files(
        git_bed, tmp_path / "shop", {namespace.MANIFEST: MANIFEST, "web/app.py": "APP = 1\n"})


@pytest.fixture
def elsewhere(tmp_path: Path) -> str:
    """The manifest kept outside the repository and named by an absolute path: it loads whether
    the repository is there or not, which is how the reported deployment passed."""
    kept = tmp_path / "manifests" / "shop.yaml"
    kept.parent.mkdir()
    kept.write_text(MANIFEST)
    return str(kept)


def _report(project: Project) -> doctor.Report:
    """The real `manifest`, `checkout` and `repo_path` probes under the real `diagnose`."""
    real = doctor.probes_for(project)
    return doctor.diagnose(a_fully_pinned_probe_set(
        manifest=real.manifest, checkout=real.checkout, repo_path=real.repo_path))


def _line(report: doctor.Report) -> doctor.Finding:
    return next(f for f in report.findings if f.check == "repo_path")


def _a_job_clones(where: Path, tmp_path: Path) -> bool:
    try:
        _materialize_workspace(repo_path=where, host_clone=tmp_path / "box", base_branch="main",
                               branch="beeverforge/7", checkout_existing=False)
    except RuntimeError:
        return False
    return True


def _gone(shop: Path) -> Path:
    shutil.rmtree(shop)
    return shop


def _no_git(shop: Path) -> Path:
    shutil.rmtree(shop / ".git")
    return shop


def _a_directory_inside(shop: Path) -> Path:
    return shop / "web"


def _a_file(shop: Path) -> Path:
    return shop / "web" / "app.py"


@pytest.mark.parametrize(("broken", "why"), [
    (_gone, "does not exist"), (_no_git, "is not a git repository"),
    (_a_directory_inside, "is not a git repository"), (_a_file, "is not a git repository"),
])
def test_a_path_no_job_can_clone_fails_with_the_path_and_the_remedy(shop, elsewhere, tmp_path,
                                                                    broken, why):
    where = broken(shop)
    report = _report(Project(name="shop", repo_path=str(where), manifest_path=elsewhere))
    line = _line(report)

    assert not _a_job_clones(where, tmp_path), "the doctor would be wrong to fail this"
    assert not line.ok and not report.ok
    assert f"{where}, which {why}" in line.message
    assert "`beeverforge project update shop --repo-path <path or clone URL>`" in line.remedy
    # the only red line: nothing else on this report says the project cannot run
    assert [f.check for f in report.findings if not f.ok] == ["repo_path"]


def _as_it_is(shop: Path) -> Path:
    return shop


def _bare(shop: Path) -> Path:
    bare = shop.parent / "shop.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(shop), str(bare)], check=True)
    return bare


def _linked(shop: Path) -> Path:
    tree = shop.parent / "linked"
    subprocess.run(["git", "-C", str(shop), "worktree", "add", "-q", "--detach", str(tree)],
                   check=True)
    return tree


@pytest.mark.parametrize("kept", [_as_it_is, _bare, _linked])
def test_a_repository_a_job_can_clone_passes(shop, elsewhere, tmp_path, kept):
    where = kept(shop)
    line = _line(_report(Project(name="shop", repo_path=str(where), manifest_path=elsewhere)))

    assert _a_job_clones(where, tmp_path)
    assert line.ok and str(where) in line.message


@pytest.mark.parametrize("url", [
    "https://x-access-token:a-secret@github.com/acme/shop.git", "git@github.com:acme/shop.git",
    "ssh://git@dev.example.com/acme/shop", "file:///srv/nowhere/shop.git",
])
def test_a_clone_url_is_not_reported_as_missing_and_is_not_printed(url):
    line = doctor.repo_path_line(Project(name="shop", repo_path=url), in_container=True)

    assert line.ok and not line.note
    assert "clone URL" in line.message and "acme" not in line.message
    assert "a-secret" not in repr(line)


def _mounts(tmp_path: Path, *points: str) -> Path:
    """The kernel's table as a container shows it: its own layer at `/`, and what is mounted."""
    table = tmp_path / "mountinfo"
    table.write_text("".join(
        f"{n} 1 0:{n} / {point} rw,relatime - overlay overlay rw\n"
        for n, point in enumerate(("/", "/proc", *points), start=30)))
    return table


def test_a_container_warns_about_a_repository_in_its_own_layer(shop, tmp_path):
    project = Project(name="shop", repo_path=str(shop))
    real = str(shop.resolve())

    bare = doctor.repo_path_line(project, in_container=True, mounts=_mounts(tmp_path))
    assert bare.ok and "recreating the container deletes it" in bare.note
    assert "--repo-path" in bare.note
    # a sibling whose name the path only begins with is not where the path is
    beside = doctor.repo_path_line(project, in_container=True,
                                   mounts=_mounts(tmp_path, real[:-1]))
    assert beside.note

    for point in (real, str(Path(real).parent)):
        kept = doctor.repo_path_line(project, in_container=True, mounts=_mounts(tmp_path, point))
        assert kept.ok and not kept.note, point
    assert not doctor.repo_path_line(project, in_container=False, mounts=_mounts(tmp_path)).note
    # a table nobody can read is not evidence that the path is in the container's layer
    assert not doctor.repo_path_line(project, in_container=True, mounts=tmp_path / "none").note


def test_a_mount_point_with_a_space_is_read(git_bed, tmp_path):
    repo = the_git_bed.a_repository_with_files(git_bed, tmp_path / "my shop", {"a.txt": "a\n"})
    table = _mounts(tmp_path, str(repo.resolve()).replace(" ", "\\040"))

    assert not doctor.repo_path_line(Project(name="shop", repo_path=str(repo)), in_container=True,
                                     mounts=table).note


def test_a_product_that_started_before_its_code_gets_no_such_line():
    report = doctor.diagnose(a_fully_pinned_probe_set(before_its_code=("shop", "no code yet")))

    assert "repo_path" not in {f.check for f in report.findings}


def test_the_manifest_line_defers_to_a_repository_that_is_gone(shop):
    """One cause, one remedy: a manifest is not proposed for a repository that is not there."""
    report = _report(Project(name="shop", repo_path=str(_gone(shop))))
    line = next(f for f in report.findings if f.check == "manifest")

    assert not line.ok and line.awaiting == "repo_path"
    assert "repo_path" in line.remedy
    assert "onboard" not in line.message + line.remedy + line.next_step
    assert "env apply" not in line.message + line.remedy
    assert doctor.verdict(report, "shop").kind != "expected"


def test_a_repository_that_is_there_without_a_manifest_still_says_how_to_write_one(git_bed,
                                                                                   tmp_path):
    empty = the_git_bed.a_repository_with_files(git_bed, tmp_path / "empty", {"a.txt": "a\n"})
    report = _report(Project(name="shop", repo_path=str(empty)))
    line = next(f for f in report.findings if f.check == "manifest")

    assert not line.ok and not line.awaiting and "onboard" in line.remedy


@pytest.mark.parametrize("kind", ["tmpfs", "ramfs"])
def test_a_container_warns_about_a_repository_kept_in_memory(shop, tmp_path, kind):
    project = Project(name="shop", repo_path=str(shop))
    real = str(shop.resolve())
    table = _mounts(tmp_path)
    memory = f"60 30 0:60 / {real} rw,nosuid shared:1 - {kind} {kind} rw\n"
    table.write_text(table.read_text() + memory)

    assert doctor.repo_path_line(project, in_container=True, mounts=table).note

    # the deepest mount answers: a volume mounted inside memory keeps the repository
    above = f"60 30 0:60 / {Path(real).parent} rw shared:1 - {kind} {kind} rw\n"
    volume = f"61 60 8:1 / {real} rw - ext4 /dev/sda1 rw\n"
    table.write_text(_mounts(tmp_path).read_text() + above + volume)
    assert not doctor.repo_path_line(project, in_container=True, mounts=table).note
