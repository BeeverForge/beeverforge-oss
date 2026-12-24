"""A branch this platform proposed on, left with no open pull request (abandoned, or merged), holds an
older reading of the repository. A new onboarding writes its own over it and opens the request on
that, instead of opening a request on the old content."""

from __future__ import annotations

import subprocess

from the_git_bed import a_repository_with_files

from beeverforge.onboarding import propose_manifest as pm

git_bed = __import__("the_git_bed").git_bed


class _Forge:
    def __init__(self):
        self.opened = []

    def pr_for_head(self, head, repo=""):
        return ""

    def pr_status(self, pr, repo=""):
        return ""

    def list_branches(self, repo=""):
        return [pm.BRANCH, "main"]

    def open_pr(self, *, head, base, title, body, repo=""):
        self.opened.append(head)
        return "https://example.test/pr/9"


def _bot_commit(message, *, cwd):
    """A commit as the platform makes its own."""
    rc, out = pm._git(["commit", "-qm", message], cwd=cwd)
    assert rc == 0, out


def _git(*args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout


def test_the_branch_is_overwritten_with_the_new_manifest_and_the_request_opens_on_it(
        tmp_path, git_bed):
    origin = a_repository_with_files(git_bed, tmp_path / "origin", {"a.txt": "x"})
    _git("checkout", "-q", "-b", pm.BRANCH, cwd=origin)
    (origin / "m.yaml").write_text("old: true\n")
    _git("add", "m.yaml", cwd=origin)
    _bot_commit("an older proposal", cwd=origin)
    _git("checkout", "-q", "-", cwd=origin)
    work = tmp_path / "work"
    _git("clone", "-q", str(origin), str(work), cwd=tmp_path)
    (work / "m.yaml").write_text("new: true\n")
    forge = _Forge()

    out = pm.propose(checkout=work, manifest_path="m.yaml", repo="r", clone_url=str(origin),
                     base="main", forge=forge, project_name="p")

    assert out.ok and out.url and not out.existed, out
    assert forge.opened == [pm.BRANCH]
    assert _git("show", f"{pm.BRANCH}:m.yaml", cwd=origin) == "new: true\n"


def test_a_branch_that_holds_the_same_manifest_is_finished_and_not_pushed_again(tmp_path, git_bed):
    origin = a_repository_with_files(git_bed, tmp_path / "origin", {"a.txt": "x"})
    _git("checkout", "-q", "-b", pm.BRANCH, cwd=origin)
    (origin / "m.yaml").write_text("new: true\n")
    _git("add", "m.yaml", cwd=origin)
    _bot_commit("the same proposal", cwd=origin)
    tip = _git("rev-parse", pm.BRANCH, cwd=origin)
    _git("checkout", "-q", "-", cwd=origin)
    work = tmp_path / "work"
    _git("clone", "-q", str(origin), str(work), cwd=tmp_path)
    (work / "m.yaml").write_text("new: true\n")
    forge = _Forge()

    out = pm.propose(checkout=work, manifest_path="m.yaml", repo="r", clone_url=str(origin),
                     base="main", forge=forge, project_name="p")

    assert out.ok and out.existed and forge.opened == [pm.BRANCH]
    assert _git("rev-parse", pm.BRANCH, cwd=origin) == tip, "nothing was pushed again"


def test_a_branch_a_person_corrected_is_never_overwritten_and_the_new_one_goes_beside_it(
        tmp_path, git_bed):
    origin = a_repository_with_files(git_bed, tmp_path / "origin", {"a.txt": "x"})
    _git("checkout", "-q", "-b", pm.BRANCH, cwd=origin)
    (origin / "m.yaml").write_text("old: true\n")
    _git("add", "m.yaml", cwd=origin)
    _bot_commit("an older proposal", cwd=origin)
    (origin / "m.yaml").write_text("corrected: by a person\n")
    _git("-c", "user.name=A Person", "-c", "user.email=person@example.test", "commit", "-qam",
         "fix the test command", cwd=origin)
    tip = _git("rev-parse", pm.BRANCH, cwd=origin)
    _git("checkout", "-q", "-", cwd=origin)
    work = tmp_path / "work"
    _git("clone", "-q", str(origin), str(work), cwd=tmp_path)
    (work / "m.yaml").write_text("new: true\n")
    forge = _Forge()

    out = pm.propose(checkout=work, manifest_path="m.yaml", repo="r", clone_url=str(origin),
                     base="main", forge=forge, project_name="p")

    beside = pm.BRANCH + pm.BESIDE_A_PERSONS
    assert out.ok and out.ref == beside and forge.opened == [beside]
    assert pm.BRANCH in out.detail and "corrected by hand" in out.detail
    assert _git("rev-parse", pm.BRANCH, cwd=origin) == tip, "the person's branch was not touched"
    assert _git("show", f"{beside}:m.yaml", cwd=origin) == "new: true\n"


def test_an_older_map_in_a_folder_under_the_same_manifest_is_an_older_proposal(tmp_path, git_bed):
    origin = a_repository_with_files(git_bed, tmp_path / "origin", {"a.txt": "x"})
    _git("checkout", "-q", "-b", pm.BRANCH, cwd=origin)
    (origin / "m.yaml").write_text("same: true\n")
    (origin / "map").mkdir()
    (origin / "map" / "one.txt").write_text("older map\n")
    _git("add", ".", cwd=origin)
    _bot_commit("an older proposal", cwd=origin)
    _git("checkout", "-q", "-", cwd=origin)
    work = tmp_path / "work"
    _git("clone", "-q", str(origin), str(work), cwd=tmp_path)
    (work / "m.yaml").write_text("same: true\n")
    (work / "map").mkdir()
    (work / "map" / "one.txt").write_text("newer map\n")
    forge = _Forge()

    out = pm.propose(checkout=work, manifest_path="m.yaml", extra_paths=["map"], repo="r",
                     clone_url=str(origin), base="main", forge=forge, project_name="p")

    assert out.ok and not out.existed
    assert _git("show", f"{pm.BRANCH}:map/one.txt", cwd=origin) == "newer map\n"
