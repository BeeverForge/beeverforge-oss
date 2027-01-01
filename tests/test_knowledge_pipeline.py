# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from beeverforge.knowledge.pipeline import okf_subpath

_ENV = {
    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
}


_SUBPATH = okf_subpath("owner/repo")


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True,
                          text=True, env={**_ENV, "HOME": str(cwd)}).stdout


def _client_repo(tmp: Path, branch: str = "main") -> tuple[Path, Path]:
    """A bare 'remote' + a working clone with some product code on `branch`.

    `branch` IS A PARAMETER because every client in this file used to be on `main`, and that is
    the one shape where a re-clone at the literal `main` cannot fail — so the suite was green over
    a refresh that died on its first line for everybody else."""
    remote = tmp / "remote.git"
    subprocess.run(["git", "init", "--bare", "-q", "-b", branch, str(remote)], check=True)
    work = tmp / "work"
    subprocess.run(["git", "clone", "-q", str(remote), str(work)], check=True)
    (work / "core").mkdir()
    (work / "core" / "__init__.py").write_text('"""Core domain."""\n')
    (work / "core" / "rules.py").write_text("def decide(x):\n    return x\n")
    _git(work, "add", "-A")
    _git(work, "commit", "-qm", "init")
    _git(work, "push", "-q", "origin", branch)
    return remote, work


def _context_repo(tmp: Path, *, name: str = "context", with_docs: bool = True,
                  branch: str = "main") -> Path:
    """A bare 'remote' standing in for the project's context repository.

    `with_docs=True` (the common case — a project already onboarded) seeds it with a `docs/` file
    on `branch`, so tests can assert that publishing a bundle never disturbs it — the two now
    share one branch, where the old orphan-branch design made that structurally impossible to even
    ask. `with_docs=False` is a genuinely EMPTY bare repo — no commits YET, but with a real default
    branch name — exactly the state `create_context_repository` leaves a freshly created repo in.

    `-b <branch>` MATTERS even with zero commits: a real forge (GitHub/Azure/GitLab) tracks a
    repository's default branch name from creation, before any push. `git init --bare` with no
    `-b` does not — its symbolic HEAD stays wherever `init.defaultBranch` happens to point until
    the FIRST commit exists, so a raw bare repo silently does not reproduce what a real forge
    guarantees; omitting `-b` here reproduced a bug that only a git-server quirk, not the pipeline,
    would ever trigger.

    `branch` IS A PARAMETER for the same reason `_client_repo`'s is: every context repo in this
    file used to default to `main`, which is the one name a GUESSED `--branch main` clone can
    never fail to find — so a suite that only ever used `main` could not tell "the branch is
    discovered" from "the branch is guessed and happens to be right"."""
    remote = tmp / f"{name}.git"
    subprocess.run(["git", "init", "--bare", "-q", "-b", branch, str(remote)], check=True)
    if with_docs:
        seed = tmp / f"{name}-seed"
        subprocess.run(["git", "clone", "-q", str(remote), str(seed)], check=True)
        _git(seed, "checkout", "-qb", branch)
        (seed / "docs").mkdir()
        (seed / "docs" / "survey.md").write_text("# Survey\n")
        _git(seed, "add", "-A")
        _git(seed, "commit", "-qm", "onboarding: survey")
        _git(seed, "push", "-q", "origin", branch)
        shutil.rmtree(seed)
    return remote


class _Forge:
    def __init__(self, repo: str) -> None:
        # `kind` BECAUSE THE REAL `ProviderRef` HAS IT. A double that omits a field the contract
        # carries proves the double: this one passed for as long as nothing asked which vendor the
        # project was on, and the day the clone URL moved behind the forge registry it resolved to
        # `""` and raised. Same shape as `Ticket.state`, which a whole suite validated against
        # fakes that invented it.
        self.repo, self.kind, self.options = repo, "github", {}


class _Tracker:
    def __init__(self, repo: str) -> None:
        self.repo, self.kind, self.options = repo, "github", {}


class _Product:
    def __init__(self, docs_repo: str) -> None:
        self.docs_repo = docs_repo


class _Project:
    def __init__(self, name: str, repo: str, repo_path: str = "/work/does-not-exist",
                docs_repo: str | None = "owner/repo-context") -> None:
        self.name, self.forge, self.tracker = name, _Forge(repo), _Tracker(repo)
        # The registry value: on the WORKER it names no real directory, which is exactly the
        # condition that made the refresh die on its first line. The fake carries it so the test
        # exercises the real shape rather than a friendlier one.
        self.repo_path = repo_path
        # `None` stands for a project never onboarded at all — `.product` itself absent, not just
        # `docs_repo` blank — the state a project that predates `create_context_repository` is in.
        self.product = _Product(docs_repo) if docs_repo is not None else None

    def model_copy(self, *, update: dict):
        """The real `Project` is a pydantic model and the activity uses `model_copy` to point the
        manifest loader at the SYNCED checkout. A fake without it hid that call entirely."""
        clone = _Project(self.name, self.forge.repo, self.repo_path,
                         self.product.docs_repo if self.product else None)
        for key, value in (update or {}).items():
            setattr(clone, key, value)
        return clone


def _word(outcome: str) -> str:
    """The refresh's outcome word, without the sentence a source with no concepts adds after
    `; ` (#493) — for a test about the map, not about the concepts."""
    return outcome.split("; ", 1)[0]


def _patch_activity(monkeypatch, tmp_path: Path, source_remote: Path, context_remote: Path,
                    *, enabled: bool = True, base_branch: str = "",
                    docs_repo: str | None = "owner/repo-context"):
    from beeverforge.runtime.temporal import activities as acts

    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    # THE SEAM THE ACTIVITY ACTUALLY USES. This patched `entrypoint.clone_url`, which the
    # knowledge refresh stopped importing when the clone URL became a forge question — so the
    # patch went inert and the test started cloning for real. A monkeypatch that no longer
    # intercepts anything is a test that silently changed what it exercises.
    from beeverforge.adapters.forge import registry as forge_registry

    def _clone_url_for(project, repo: str = "", *, token=None):
        # dispatches by repo identity, the same way the real forge registry would resolve two
        # different repositories to two different URLs — the source and the context repo are
        # NEVER the same remote once this activity is doing its real job.
        return str(context_remote) if (docs_repo and repo == docs_repo) else str(source_remote)

    monkeypatch.setattr(forge_registry, "clone_url_for", _clone_url_for)
    monkeypatch.setattr(acts.ProjectRegistry, "get",
                        lambda self, name: _Project(name, "owner/repo", docs_repo=docs_repo))

    # THE REAL MANIFEST, not a hand-built double. The double carried `base_branch="main"` — the
    # schema default spelled as if a client had written it — so this harness could not tell a
    # manifest that DECLARES `main` from one that says nothing, which is precisely the collapse
    # that let the re-sync below re-clone a `master` client at a branch it does not have. A double
    # that invents a field's value proves the double (adversarial review, 2026-08-20).
    import beeverforge.loader
    from beeverforge.contracts import Manifest
    declared = {"base_branch": base_branch} if base_branch else {}
    monkeypatch.setattr(beeverforge.loader, "load_manifest",
                        lambda project: Manifest(version=1, knowledge_map=enabled, **declared))
    return acts


def test_the_folder_of_a_repository_written_as_an_address_carries_no_userinfo():
    """The folder's name is published in the context repository."""
    folder = okf_subpath("https://ana:madeup-word@host.example.test/acme/web").name

    assert folder == "https:----host.example.test--acme--web"
    assert okf_subpath("ssh://git@host.example.test/acme/web").name == (
        "ssh:----git@host.example.test--acme--web")
    assert okf_subpath("acme/web").name == "acme--web"
