"""The context box: create-or-use the repository, backfill it server-side, propose it — one PR.

The second half of the operator's box design — a box over the context repository, creating it
where there is none, where the prose backfill happens — with the both-shapes rule an enterprise
client added: some projects already keep a documentation repository (USED, never replaced), some
have none (CREATED, in their own organisation). What these hold:

  1. a declared docs repo is cloned and used — nothing is created;
  2. an undeclared one is created THROUGH the `product_init` row, which records it, and the
     project is RE-READ (the stale-object defect's third sighting, prevented) — never by the
     onboarding module itself, since recording it changes the installation (#741);
  3. the backfill runs server-side and says WHICH mode it took — deterministic with the why
     when no harness credential is present, never a silent downgrade;
  4. the PR carries product.yaml + the backfill documents, and the third declaration (each
     source repo's `docs_repo:` line) stays a printed todo — deliberately human;
  5. every temporary clone is removed.
"""

from __future__ import annotations

import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.onboarding import history
from beeverforge.onboarding import onboard as ob

#: `read_history` itself, kept before a test puts its clock elsewhere.
_READ_HISTORY = history.read_history


def _bare(tmp_path: Path, name: str, *, seed: dict[str, str] | None = None) -> Path:
    bare = tmp_path / f"{name}.git"
    subprocess.run(["git", "init", "--bare", "-b", "main", str(bare)], check=True,
                   capture_output=True)
    if seed:
        work = tmp_path / f"seed-{name}"
        work.mkdir()
        for rel, body in seed.items():
            target = work / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(body)
        for args in (["init", "-b", "main"], ["add", "-A"],
                     ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-m", "seed"],
                     ["remote", "add", "origin", str(bare)], ["push", "-u", "origin", "main"]):
            subprocess.run(["git", *args], cwd=work, check=True, capture_output=True)
    return bare


class _Forge:
    def __init__(self):
        self.opened: list[dict] = []
        self.created: list[str] = []

    def pr_for_head(self, head, *, repo=""):
        return ""

    def list_branches(self, repo="", *, prefix=""):
        return []

    def open_pr(self, *, head, base, title, body, repo=""):
        self.opened.append({"head": head, "base": base, "title": title, "body": body,
                            "repo": repo})
        return f"https://github.com/{repo}/pull/2"

    def create_repository(self, *, name, private=True, description=""):
        self.created.append(name)
        return f"acme/{name}", True

    def push_remote(self):
        return None


def _project(docs_repo: str = "") -> Project:
    return Project(name="dsk", repo_path="https://github.com/acme/api.git",
                   tracker=ProviderRef(kind="github", repo="acme/api"),
                   forge=ProviderRef(kind="github", repo="acme/api"),
                   product=ProductConfig(docs_repo=docs_repo) if docs_repo else None)


@pytest.fixture
def wired(tmp_path, monkeypatch):
    origins: dict[str, Path] = {}
    forge = _Forge()
    recorded: list[tuple[str, str]] = []

    monkeypatch.setattr("beeverforge.adapters.forge.registry.build_forge",
                        lambda *a, **kw: forge)
    monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for",
                        lambda view, repo, token=None: str(origins[repo]))

    class _Registry:
        def __init__(self):
            self._project = None

        def get(self, name):
            if self._project is None:
                raise KeyError(name)
            return self._project

        def set_docs_repo(self, name, docs_repo):
            recorded.append((name, docs_repo))
            self._project = _project(docs_repo)

    reg = _Registry()
    monkeypatch.setattr("beeverforge.registry.ProjectRegistry", lambda: reg)
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    return origins, forge, recorded


def test_a_declared_context_repo_is_USED_never_created(tmp_path, wired):
    origins, forge, recorded = wired
    origins["acme/api"] = _bare(tmp_path, "api",
                                seed={"pkg/app.py": "def main():\n    return 1\n"})
    origins["acme/dsk-context"] = _bare(
        tmp_path, "ctx", seed={".beeverforge/product.yaml":
                               "product: dsk\nsources: [acme/api]\n"})

    out = ob.onboard_product_context(_project("acme/dsk-context"), sources=["acme/api"])

    assert out.ok, out.detail
    assert forge.created == [], "a repository was created over one the client already had"
    assert recorded == [], "the registry was rewritten for a repo it already named"


def test_an_undeclared_context_repo_is_not_created_by_the_onboarding_module(tmp_path, wired):
    """Creating it records it in the registry, which is the installation's and a row's (#741): a
    project handed here with none is told which row makes one, and nothing is created."""
    origins, forge, recorded = wired
    origins["acme/api"] = _bare(tmp_path, "api",
                                seed={"pkg/app.py": "def main():\n    return 1\n"})

    out = ob.onboard_product_context(_project(), sources=["acme/api"])

    assert not out.ok and "product_init" in out.detail, out.detail
    assert forge.created == [] and recorded == [], "the module made a repository itself"


def test_onboard_creates_an_undeclared_context_repo_through_its_row_and_rereads_the_project(
        tmp_path, monkeypatch):
    """`onboard` performs `product_init` with `create_context`: the repository is created with a
    derived name and recorded — in the real registry, in a file of this test's own — and the
    context half then runs on the project as re-read, so the backfill lands in the repository just
    made, said as created."""
    from types import SimpleNamespace

    from typer.testing import CliRunner

    from beeverforge import cli
    from beeverforge.registry import ProjectRegistry

    origins: dict[str, Path] = {}
    forge = _Forge()
    monkeypatch.setattr("beeverforge.adapters.forge.registry.build_forge",
                        lambda *a, **kw: forge)
    monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for",
                        lambda view, repo, token=None: str(origins[repo]))
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    ProjectRegistry().add(_project())
    origins["acme/api"] = _bare(tmp_path, "api",
                                seed={"pkg/app.py": "def main():\n    return 1\n"})
    origins["acme/dsk-context"] = _bare(tmp_path, "ctx")  # born empty, like a created repo
    proven = SimpleNamespace(ok=True, detail="nothing to propose", pr="", proof="proven",
                             questions=[], manifest_already_there=True, repo="acme/api")
    monkeypatch.setattr(ob, "onboard_source_repo", lambda *a, **kw: proven)

    out = CliRunner().invoke(cli.app, ["onboard", "dsk", "--yes"])

    assert out.exit_code == 0, out.output
    assert forge.created == ["dsk-context"], "the name must be derived, never free text"
    assert ProjectRegistry().get("dsk").product.docs_repo == "acme/dsk-context", (
        "created and NOT recorded is theatre")
    assert "✓ acme/dsk-context (created)" in out.output, out.output
    shown = subprocess.run(["git", "show", "--name-only", "--format=", "main"],
                           cwd=origins["acme/dsk-context"], capture_output=True, text=True)
    assert ".beeverforge/product.yaml" in shown.stdout, "the backfill missed the repository made"


def test_the_pr_carries_declaration_backfill_and_the_human_todo(tmp_path, wired):
    """A context repo WITH history gets the review shape: a branch, a PR, its base untouched."""
    origins, forge, _ = wired
    origins["acme/api"] = _bare(tmp_path, "api",
                                seed={"pkg/app.py": "def main():\n    return 1\n"})
    origins["acme/dsk-context"] = _bare(tmp_path, "ctx", seed={"README.md": "docs live here\n"})

    out = ob.onboard_product_context(_project("acme/dsk-context"), sources=["acme/api"])

    assert out.ok, out.detail
    assert out.documents, "the backfill wrote nothing"
    assert out.todo, "the source repo's docs_repo: line must stay a printed todo"
    shown = subprocess.run(["git", "show", "--name-only", "--format=",
                            "beeverforge/onboard-dsk"],
                           cwd=origins["acme/dsk-context"], capture_output=True, text=True)
    assert ".beeverforge/product.yaml" in shown.stdout
    assert any(d in shown.stdout for d in out.documents), (
        f"the backfill documents are not in the pushed commit: {shown.stdout}")
    assert forge.opened and forge.opened[0]["base"] == "main", (
        "the PR must target the repository's own base")


def test_a_repo_born_empty_gets_its_first_commit_on_the_base_not_a_zero_diff_pr(tmp_path,
                                                                                wired):
    """No PR is possible against a base with no commits — the forge refuses it. The declaration
    IS the empty repository's first content, pushed plainly to the base and said in those words
    (adversarial review, 2026-08-13)."""
    origins, forge, _ = wired
    origins["acme/api"] = _bare(tmp_path, "api",
                                seed={"pkg/app.py": "def main():\n    return 1\n"})
    origins["acme/dsk-context"] = _bare(tmp_path, "ctx")  # born empty, like a created repo

    out = ob.onboard_product_context(_project("acme/dsk-context"), sources=["acme/api"])

    assert out.ok, out.detail
    assert not forge.opened, "a pull request was attempted against a commitless base"
    assert "first commit" in out.detail, out.detail
    shown = subprocess.run(["git", "show", "--name-only", "--format=", "main"],
                           cwd=origins["acme/dsk-context"], capture_output=True, text=True)
    assert ".beeverforge/product.yaml" in shown.stdout
    assert any(d in shown.stdout for d in out.documents), (
        f"the backfill documents are not on the base: {shown.stdout}")


def test_an_open_context_review_is_found_not_force_pushed_over(tmp_path, wired):
    """--force onto a branch with an OPEN review destroys the reviewer's commits — the port is
    asked first, and an open proposal is RETURNED, its branch untouched (adversarial review,
    2026-08-13)."""
    origins, forge, _ = wired
    origins["acme/api"] = _bare(tmp_path, "api",
                                seed={"pkg/app.py": "def main():\n    return 1\n"})
    origins["acme/dsk-context"] = _bare(tmp_path, "ctx", seed={"README.md": "docs\n"})
    forge.pr_for_head = lambda head, repo="": "https://github.com/acme/dsk-context/pull/9"
    forge.pr_status = lambda *, pr, repo="": "active"

    before = subprocess.run(["git", "rev-parse", "main"], cwd=origins["acme/dsk-context"],
                            capture_output=True, text=True).stdout

    out = ob.onboard_product_context(_project("acme/dsk-context"), sources=["acme/api"])

    assert out.ok, out.detail
    assert out.pr == "https://github.com/acme/dsk-context/pull/9"
    assert not forge.opened, "a second review was opened over the existing one"
    after = subprocess.run(["git", "rev-parse", "main"], cwd=origins["acme/dsk-context"],
                           capture_output=True, text=True).stdout
    assert before == after, "the repository was pushed to despite the open review"


def test_a_context_this_run_pushed_is_a_change_and_one_found_open_is_not(tmp_path, wired):
    """`changed` is what lets an onboarding run twice say that the second changed nothing (#237):
    true when this run pushed to the context repository, false when it found the review open."""
    origins, forge, _ = wired
    origins["acme/api"] = _bare(tmp_path, "api",
                                seed={"pkg/app.py": "def main():\n    return 1\n"})
    origins["acme/dsk-context"] = _bare(tmp_path, "ctx", seed={"README.md": "docs live here\n"})

    pushed = ob.onboard_product_context(_project("acme/dsk-context"), sources=["acme/api"])

    assert pushed.ok and pushed.changed is True, pushed.detail

    forge.pr_for_head = lambda head, repo="": "https://github.com/acme/dsk-context/pull/9"
    forge.pr_status = lambda *, pr, repo="": "active"
    found = ob.onboard_product_context(_project("acme/dsk-context"), sources=["acme/api"])

    assert found.ok and found.changed is False, found.detail


def _the_backfill_runs_at(monkeypatch, when: datetime) -> None:
    """Both clocks the backfill reads, put where the test says: the instant it stamps on what it
    generates (`generated_at`), and the day its history window is counted back from (the
    documents say `from <date>`)."""
    monkeypatch.setattr(ob, "_now_iso", lambda: when.strftime("%Y-%m-%dT%H:%M:%SZ"))
    monkeypatch.setattr(history, "read_history",
                        lambda repo, **kw: _READ_HISTORY(repo, **{**kw, "now": when}))


def _window_start(when: datetime) -> str:
    return (when - timedelta(days=history.DEFAULT_WINDOW_DAYS)).date().isoformat()


def _refs(bare: Path) -> str:
    return subprocess.run(["git", "for-each-ref"], cwd=bare, capture_output=True, text=True,
                          check=True).stdout


def _merged(forge, ctx: Path) -> None:
    """The review the first run opened merges: the base now holds what its branch held, and the
    forge answers `merged` for it."""
    branch = forge.opened[0]["head"]
    subprocess.run(["git", "update-ref", "refs/heads/main", f"refs/heads/{branch}"], cwd=ctx,
                   check=True, capture_output=True)
    forge.pr_for_head = lambda head, repo="": "https://github.com/acme/dsk-context/pull/2"
    forge.pr_status = lambda *, pr, repo="": "merged"


def test_a_context_onboarded_again_after_its_review_merged_changes_nothing_and_opens_nothing(
        tmp_path, wired, monkeypatch):
    """The other half of running twice (#237): the first run's review was MERGED, so no review is
    open for the second to find. A day later the backfill reads the same sources. The documents
    it wrote are kept as the base has them, the first run's `from <date>` included, and what it
    regenerates beside them differs only in the time stamped on it. Nothing is pushed, nothing is
    opened, and the run says it changed nothing."""
    origins, forge, _ = wired
    origins["acme/api"] = _bare(tmp_path, "api",
                                seed={"pkg/app.py": "def main():\n    return 1\n"})
    ctx = origins["acme/dsk-context"] = _bare(tmp_path, "ctx", seed={"README.md": "docs\n"})
    project = _project("acme/dsk-context")

    today = datetime.now(UTC).replace(microsecond=0)
    _the_backfill_runs_at(monkeypatch, today)
    first = ob.onboard_product_context(project, sources=["acme/api"])
    assert first.ok and first.changed is True and len(forge.opened) == 1, first.detail
    _merged(forge, ctx)
    for written in (today.strftime("%Y-%m-%dT%H:%M:%SZ"), f"from {_window_start(today)}"):
        assert subprocess.run(["git", "grep", "-l", written, "main"], cwd=ctx,
                              capture_output=True, text=True).stdout, (
            f"the backfill wrote no {written!r}: this test holds nothing about it")
    refs = _refs(ctx)

    _the_backfill_runs_at(monkeypatch, today + timedelta(days=1, minutes=90))
    second = ob.onboard_product_context(project, sources=["acme/api"])

    assert second.ok and second.changed is False, second.detail
    assert "nothing new to write" in second.detail, second.detail
    assert len(forge.opened) == 1, "a second review was opened for a diff of dates and times"
    assert _refs(ctx) == refs, "the second run pushed to the repository"
    assert second.documents, "the second run read no source: it had nothing to regenerate"


def test_a_context_whose_source_moved_after_the_merge_is_proposed_again(
        tmp_path, wired, monkeypatch):
    """The twin of the test above, and why "only the time differs" is asked of every file: once
    the source says something new, the second run is a proposal, stamps and all."""
    origins, forge, _ = wired
    api = origins["acme/api"] = _bare(tmp_path, "api",
                                      seed={"pkg/app.py": "def main():\n    return 1\n"})
    ctx = origins["acme/dsk-context"] = _bare(tmp_path, "ctx", seed={"README.md": "docs\n"})
    project = _project("acme/dsk-context")

    today = datetime.now(UTC).replace(microsecond=0)
    _the_backfill_runs_at(monkeypatch, today)
    assert ob.onboard_product_context(project, sources=["acme/api"]).changed is True
    _merged(forge, ctx)
    work = tmp_path / "seed-api"
    (work / "billing").mkdir()
    (work / "billing" / "invoice.py").write_text("def total(lines):\n    return sum(lines)\n")
    for args in (["add", "-A"],
                 ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-m", "billing"],
                 ["push", "origin", "main"]):
        subprocess.run(["git", *args], cwd=work, check=True, capture_output=True)
    assert api.exists()

    later = today + timedelta(days=1, minutes=90)
    _the_backfill_runs_at(monkeypatch, later)
    second = ob.onboard_product_context(project, sources=["acme/api"])

    assert second.ok and second.changed is True, second.detail
    assert len(forge.opened) == 2, "a source that moved was not proposed again"
    shown = subprocess.run(["git", "grep", "-c", later.strftime("%Y-%m-%dT%H:%M:%SZ"),
                            forge.opened[1]["head"]], cwd=ctx, capture_output=True, text=True)
    assert shown.stdout, "the proposal does not carry the time it was generated at"


def test_a_context_born_empty_onboarded_again_changes_nothing(tmp_path, wired, monkeypatch):
    """A repository born empty got the declaration and the backfill as its first commit, on the
    base. Onboarded again within the same second, the tree is exactly that commit: nothing is
    committed, pushed or proposed, and the step is not said failed for having nothing to commit."""
    origins, forge, _ = wired
    origins["acme/api"] = _bare(tmp_path, "api",
                                seed={"pkg/app.py": "def main():\n    return 1\n"})
    ctx = origins["acme/dsk-context"] = _bare(tmp_path, "ctx")
    project = _project("acme/dsk-context")
    _the_backfill_runs_at(monkeypatch, datetime.now(UTC).replace(microsecond=0))

    first = ob.onboard_product_context(project, sources=["acme/api"])
    assert first.ok and first.changed is True, first.detail
    refs = _refs(ctx)

    second = ob.onboard_product_context(project, sources=["acme/api"])

    assert second.ok and second.changed is False, second.detail
    assert not forge.opened, "a review was opened for a context that was already there"
    assert _refs(ctx) == refs, "the second run pushed to the repository"


def test_without_a_harness_credential_the_backfill_says_deterministic_and_why(
        tmp_path, wired, monkeypatch):
    """THE BINARY IS PINNED PRESENT, and without that this guard asserts a fact about the machine
    running it rather than about the platform.

    The downgrade used to be one sentence for two causes. Splitting it (2026-08-29) made each
    accurate — and made WHICH one fires depend on whether the harness happens to be installed. On a
    developer's laptop `claude` is on PATH, the credential branch runs, and the word this asserts
    appears; on a CI runner it is not, the binary branch runs, and the guard fails for a reason that
    has nothing to do with the code. `main` was red for hours on exactly that, and every local run
    was green.

    So the environment is fixed here: the binary exists, no credential is set, and the cause under
    test is the one the test's name claims. The other cause has its own guard in
    `test_the_backfill_names_the_real_reason.py`, which pins `shutil.which` the same way."""
    import shutil

    monkeypatch.setattr(shutil, "which", lambda binary: "/usr/local/bin/" + binary)

    origins, _, _ = wired
    origins["acme/api"] = _bare(tmp_path, "api",
                                seed={"pkg/app.py": "def main():\n    return 1\n"})
    origins["acme/dsk-context"] = _bare(tmp_path, "ctx")

    out = ob.onboard_product_context(_project("acme/dsk-context"), sources=["acme/api"])

    assert out.backfill.startswith("deterministic"), out.backfill
    assert "credential" in out.backfill, "the WHY of the downgrade must be stated"
    # STRENGTHENED 2026-08-29: "no credential" is a diagnosis, not a remedy. Until this line the
    # sentence could not say WHICH credential, because the check was two hardcoded Anthropic
    # variables while the harness came from `harness_kind(project, "techlead")` — so a `codex`
    # deployment was told it had no credential and never which one to set.
    assert "ANTHROPIC_API_KEY" in out.backfill or "CLAUDE_CODE_OAUTH_TOKEN" in out.backfill, \
        "the downgrade must name the variable that would fix it, not just its absence"


def test_every_temporary_clone_is_removed(tmp_path, wired, monkeypatch):
    origins, _, _ = wired
    origins["acme/api"] = _bare(tmp_path, "api",
                                seed={"pkg/app.py": "def main():\n    return 1\n"})
    origins["acme/dsk-context"] = _bare(tmp_path, "ctx")
    made: list[Path] = []
    import tempfile as real_tempfile

    real_mkdtemp = real_tempfile.mkdtemp

    def _remember(*a, **kw):
        path = real_mkdtemp(*a, **kw)
        if "beeverforge-" in path:
            made.append(Path(path))
        return path

    monkeypatch.setattr("tempfile.mkdtemp", _remember)
    ob.onboard_product_context(_project("acme/dsk-context"), sources=["acme/api"])

    assert made, "nothing was cloned, so this proves nothing"
    leaked = [p for p in made if p.exists()]
    assert not leaked, f"temporary clones survived: {leaked}"
