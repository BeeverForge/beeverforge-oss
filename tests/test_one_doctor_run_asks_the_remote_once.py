"""One run of the doctor asks a remote where a branch is once, whichever checks need it.

Each check that reads the code brings the checkout up, and each bring-up asked the remote for the
same branch's head again: thirteen questions in one run over a project registered by its address,
measured on a real repository, a second or more each against a hosted forge.

What one run was told ends with it. The next run asks again, a run in another thread asks for
itself, and a job is never handed a tree chosen by what a run remembered. The repositories are real
and the questions are counted where git is started.
"""
from __future__ import annotations

import contextvars
import dataclasses
import subprocess
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
import the_git_bed
from pinned_probes import a_fully_pinned_probe_set

from beeverforge import doctor, factory, namespace
from beeverforge.contracts.project import Project
from beeverforge.runtime import repo_cache
from beeverforge.runtime.repo_cache import RepoCache
from beeverforge.util import joined

git_bed = the_git_bed.git_bed

MANIFEST = "version: 1\nbase_branch: main\nvalidate: {test: pytest -q}\n"
#: Every probe that reads the code, each of which brought the checkout up for itself.
READ_THE_CODE = ("manifest", "checkout", "box_gate", "merge_gates", "takes", "ci_read",
                 "product_link", "inlined_documents")


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                          text=True).stdout.strip()


def _moved(repo: Path, text: str) -> str:
    """One more commit on `repo`'s branch, and its name."""
    (repo / "app.py").write_text(text)
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgSign=false",
         "commit", "-q", "-a", "-m", text)
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture
def shop(git_bed, tmp_path: Path) -> Path:
    return the_git_bed.a_repository_with_files(
        git_bed, tmp_path / "shop", {namespace.MANIFEST: MANIFEST, "app.py": "one\n"})


@pytest.fixture
def asked(monkeypatch) -> list[tuple[str, ...]]:
    """What each `ls-remote` asked for: the address, then the refs."""
    seen: list[tuple[str, ...]] = []
    real = repo_cache._git

    def git(args, *rest, **named):
        if "ls-remote" in args:
            seen.append(tuple(args[args.index("--") + 1:]))
        return real(args, *rest, **named)

    monkeypatch.setattr(repo_cache, "_git", git)
    return seen


def _during_a_run(*steps) -> list:
    """What `steps` answered, each asked from inside one run of the real `diagnose`."""
    said: list = []

    def probe() -> bool:
        said.extend(step() for step in steps)
        return True

    doctor.diagnose(a_fully_pinned_probe_set(docker_running=probe))
    assert len(said) == len(steps), "a step raised, and the doctor reported it as a finding"
    return said


def test_every_check_of_one_run_shares_one_question(shop, asked, monkeypatch):
    project = Project(name="shop", repo_path=f"file://{shop}")
    factory.resolve_repo_path(project)      # a checkout to compare with: the first clone asks none
    asked.clear()
    brought_up = []
    real = RepoCache.sync
    monkeypatch.setattr(RepoCache, "sync", lambda self, *a: brought_up.append(a) or real(self, *a))
    wired = doctor.probes_for(project)

    report = doctor.diagnose(a_fully_pinned_probe_set(
        **{name: getattr(wired, name) for name in READ_THE_CODE}))

    assert next(f for f in report.findings if f.check == "manifest").ok
    assert len(brought_up) > 5, "the checks no longer read the code, so this measures nothing"
    assert asked == [(f"file://{shop}", "HEAD")]


def test_the_next_run_asks_again_and_reads_what_moved(shop, asked):
    def tree() -> str:
        return (RepoCache().sync("shop", f"file://{shop}", "main") / "app.py").read_text()

    tree()
    asked.clear()
    assert _during_a_run(tree, tree) == ["one\n", "one\n"]
    _moved(shop, "two\n")
    assert _during_a_run(tree, tree) == ["two\n", "two\n"]
    assert len(asked) == 2


def test_a_run_in_another_thread_asks_for_itself(shop, asked):
    url = f"file://{shop}"
    said: list = []

    def overlapping() -> None:
        _moved(shop, "two\n")
        other = threading.Thread(target=lambda: said.extend(
            _during_a_run(lambda: repo_cache._the_remotes_tip(url, "main"))))
        other.start()
        other.join()

    before, _, after = _during_a_run(lambda: repo_cache._the_remotes_tip(url, "main"), overlapping,
                                     lambda: repo_cache._the_remotes_tip(url, "main"))
    assert before == after, "one run, one answer"
    assert said == [("main", _git(shop, "rev-parse", "HEAD"))] and said[0] != before
    assert len(asked) == 2


def test_a_thread_that_outlives_its_run_asks_for_itself(shop, asked):
    url = f"file://{shop}"
    kept: list[contextvars.Context] = []
    _during_a_run(lambda: repo_cache._the_remotes_tip(url, "main"),
                  lambda: kept.append(contextvars.copy_context()))
    now = _moved(shop, "two\n")

    assert kept[0].run(repo_cache._the_remotes_tip, url, "main") == ("main", now)


def test_a_job_that_waits_beside_a_run_is_not_handed_what_the_run_remembered(shop, monkeypatch):
    """Those who wait for one checkout share the sync that began after they asked. A run's later
    syncs begin after a waiting job asked and still stand on the head the run was told BEFORE it,
    so a job sharing one would work on a commit older than its question."""
    clock = iter(range(100, 200))
    monkeypatch.setattr(joined, "time", SimpleNamespace(monotonic=lambda: float(next(clock))))
    cache, url = RepoCache(), f"file://{shop}"

    def sync() -> str:
        return (cache.sync("shop", url, "main") / "app.py").read_text()

    asked_at: list[float] = []

    def a_job_asks_and_waits() -> str:
        _moved(shop, "two\n")
        asked_at.append(float(next(clock)))
        return ""

    def its_turn_comes() -> str:
        monkeypatch.setattr(joined, "time", SimpleNamespace(monotonic=lambda: asked_at[0]))
        return contextvars.Context().run(sync)

    sync()
    assert _during_a_run(sync, a_job_asks_and_waits, sync, its_turn_comes) \
        == ["one\n", "", "one\n", "two\n"]


def test_two_branches_and_two_repositories_are_two_questions(shop, asked, git_bed, tmp_path):
    main = _git(shop, "rev-parse", "HEAD")
    _git(shop, "switch", "-q", "-c", "next")
    onward = _moved(shop, "next\n")
    _git(shop, "switch", "-q", "main")
    other = the_git_bed.a_card_repository(git_bed, tmp_path / "other")
    _git(other, "branch", "-m", "main", "trunk")
    here, there = f"file://{shop}", f"file://{other}"

    def everything() -> list:
        return [repo_cache._the_remotes_tip(here, "main"), repo_cache._the_remotes_tip(here, "next"),
                repo_cache.remote_default_branch(here), repo_cache.remote_default_branch(there)]

    first, again = _during_a_run(everything, everything)
    assert first == again == [("main", main), ("next", onward), "main", "trunk"]
    assert len(asked) == len(set(asked)) == 4


def test_a_run_mints_one_token_so_its_checks_ask_with_one_address(monkeypatch):
    """A deployment signed in as a GitHub App mints a token at each use, and the token is part of
    the address: every check's question would be a new one."""
    from beeverforge.adapters import github_app

    minted: list[str] = []

    def mint(**_who):
        minted.append(f"minted-{len(minted)}")
        return minted[-1], 0.0

    monkeypatch.setattr(github_app, "mint_installation_token", mint)
    for name, value in (("ID", "1"), ("KEY_CONTENT", "not a key"), ("INSTALLATION_ID", "2")):
        monkeypatch.setenv(f"BEEVERFORGE_GH_APP_{name}", value)
    addresses: list[str] = []
    monkeypatch.setattr(RepoCache, "sync",
                        lambda self, key, url, base="": addresses.append(url) or Path("."))
    project = Project(name="shop", repo_path="https://github.com/acme/shop.git")

    def resolve() -> Path:
        return factory.resolve_repo_path(project)

    _during_a_run(resolve, resolve)
    assert minted == ["minted-0"] and len(set(addresses)) == 1 and "minted-0" in addresses[0]
    _during_a_run(resolve)
    assert len(minted) == 2, "the next run signs in for itself"
    resolve()
    resolve()
    assert len(minted) == 4, "outside a run a token is minted at each use, as before"


def test_an_adapter_that_signs_in_for_itself_signs_in_with_the_runs_token(monkeypatch):
    """The board and forge checks hand each adapter a provider of its own, which mints when it is
    first used; `token_from_env` is the third way to the same mint."""
    from beeverforge.adapters import github_app

    minted: list[str] = []

    def mint(**_who):
        minted.append(f"minted-{len(minted)}")
        return minted[-1], time.time() + 3600

    monkeypatch.setattr(github_app, "mint_installation_token", mint)
    monkeypatch.delenv("BEEVERFORGE_BOT_TOKEN", raising=False)
    for name, value in (("ID", "1"), ("KEY_CONTENT", "not a key"), ("INSTALLATION_ID", "2")):
        monkeypatch.setenv(f"BEEVERFORGE_GH_APP_{name}", value)
    project = Project(name="shop", repo_path="https://github.com/acme/shop.git")

    def a_checks_adapter() -> str:
        return factory.bot_token_provider_for(project, "forge")()

    ways = (a_checks_adapter, a_checks_adapter, factory.github_app_token_from_env,
            github_app.token_from_env)
    assert _during_a_run(*ways) == ["minted-0"] * 4 and len(minted) == 1
    assert _during_a_run(a_checks_adapter) == ["minted-1"], "the next run signs in for itself"
    held = factory.bot_token_provider_for(project, "forge")
    assert held() == held() == "minted-2", "outside a run a provider keeps its own, as before"
    assert a_checks_adapter() == "minted-3"


def test_the_probe_names_above_are_the_doctors():
    assert set(READ_THE_CODE) <= {f.name for f in dataclasses.fields(doctor.Probes)}
