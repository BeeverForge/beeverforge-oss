"""A client outside the core reads a project's own guidelines: the documents its manifest names in
`docs.guidelines`, at one commit of the project's base branch, with the commit said.

They reach the executor and the reviewer inside the core, and no read returned them, so a client
that writes a project's cards could not follow the rules its builder and its reviewer are held to.

Driven through the real route over real git repositories: a local project's own checkout, and a
hosted one cloned into the repository cache.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from fastapi.testclient import TestClient

from beeverforge import namespace
from beeverforge.adapters.forge import registry
from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.registry import ProjectRegistry
from tests import the_git_bed

git_bed = the_git_bed.git_bed

READ = "/api/v1/product/{project}/guidelines"
FLOOR_TOKEN, PRODUCT_TOKEN = "floor-guidelines", "ana-guidelines"
STYLE, TESTING = "Name things in full.\n", "Tests first — «sempre».\n"
#: What a client's transport takes in one answer.
ONE_MIB = 1024 * 1024


def _git(at: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(at), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, f"git {' '.join(args)}: {done.stderr}"
    return done.stdout.strip()


def _manifest(guidelines=(), **more) -> str:
    return yaml.safe_dump({**more, "docs": {"guidelines": list(guidelines)}})


def _commit(repo: Path, files: dict[str, str | bytes], message: str = "a change") -> str:
    for name, text in files.items():
        at = repo / name
        at.parent.mkdir(parents=True, exist_ok=True)
        at.write_bytes(text if isinstance(text, bytes) else text.encode())
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


def _project(name: str, repo_path, kind: str = "local", **more) -> Project:
    ref = ProviderRef(kind=kind, repo=name if kind == "local" else f"acme/{name}")
    return Project(**{"name": name, "repo_path": str(repo_path), "tracker": ref, "forge": ref,
                      "product": ProductConfig(docs_repo="acme/context"), **more})


@pytest.fixture
def served(git_bed, tmp_path, monkeypatch):
    """One project whose repository holds two guidelines, its API served with the gate CLOSED."""
    monkeypatch.setenv("BEEVERFORGE_HOME", str(tmp_path / ".beeverforge"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_PANEL_TOKEN", FLOOR_TOKEN)
    monkeypatch.setenv("BEEVERFORGE_PRODUCT_TOKENS", f"{PRODUCT_TOKEN}:ana:Ana")
    repo = the_git_bed.a_repository_with_files(git_bed, tmp_path / "shop", {
        ".beeverforge/project.yaml": _manifest(["docs/style.md", "docs/testing.md"]),
        "docs/style.md": STYLE, "docs/testing.md": TESTING})
    ProjectRegistry().add(_project("shop", repo))
    from beeverforge.api.app import app

    client = TestClient(app, raise_server_exceptions=False)

    def get(project: str = "shop", token: str = PRODUCT_TOKEN):
        return client.get(READ.replace("{project}", project),
                          headers={"authorization": f"Bearer {token}"} if token else {})

    def said(project: str = "shop") -> dict:
        got = get(project)
        assert got.status_code == 200, got.text
        return got.json()

    return SimpleNamespace(repo=repo, tmp=tmp_path, get=get, said=said)


def _entry(path: str, text: str) -> dict:
    return {"path": path, "size": len(text), "text": text, "error": None}


# ── what it answers ──────────────────────────────────────────────────────────────────────────────

def test_each_named_document_is_answered_with_the_commit_it_was_read_at(served):
    assert served.said() == {"revision": _git(served.repo, "rev-parse", "main"),
                             "guidelines": [_entry("docs/style.md", STYLE),
                                            _entry("docs/testing.md", TESTING)]}


def test_of_two_guidelines_the_missing_one_says_so_and_the_other_is_answered(served):
    """And the contract a release publishes lists the read, at its one address."""
    _git(served.repo, "rm", "-q", "docs/style.md")
    _git(served.repo, "commit", "-q", "-m", "gone")

    missing, there = served.said()["guidelines"]

    assert (missing["path"], missing["size"], missing["text"]) == ("docs/style.md", None, None)
    assert "no file" in missing["error"]
    assert there == _entry("docs/testing.md", TESTING)
    contract = json.loads((Path(__file__).parent.parent / "docs/reference/integration-contract.json")
                          .read_text(encoding="utf-8"))
    listed = json.dumps(contract)
    assert f'"{READ}"' in listed and '"/api/product/{project}/guidelines"' not in listed


def test_a_document_that_is_not_text_is_named_and_the_others_are_answered(served):
    _commit(served.repo, {"docs/style.md": b"\xff\xfe\x00caf\xe9"})

    broken, there = served.said()["guidelines"]

    assert broken["text"] is None and broken["size"] is None and "UTF-8" in broken["error"]
    assert there == _entry("docs/testing.md", TESTING)


def test_a_project_that_declares_none_is_answered_an_empty_list(served):
    at = _commit(served.repo, {".beeverforge/project.yaml": _manifest()})

    assert served.said() == {"revision": at, "guidelines": []}


def test_a_repository_still_on_the_folders_former_name_is_read(served):
    _git(served.repo, "mv", namespace.DIR, namespace.FORMER_DIR)
    _git(served.repo, "commit", "-q", "-m", "the former name")

    assert [g["text"] for g in served.said()["guidelines"]] == [STYLE, TESTING]


def test_a_manifest_only_in_the_former_folder_beside_the_current_one_is_not_read(served):
    """The core refuses it by name everywhere else: the current folder is the one that is read."""
    _git(served.repo, "mv", namespace.DIR, namespace.FORMER_DIR)
    _commit(served.repo, {f"{namespace.DIR}/other.md": "x"})

    assert served.get().status_code == 503


def test_a_product_started_before_its_code_declares_none(served):
    ProjectRegistry().add(_project("idea", ""))

    assert served.said("idea") == {"revision": "", "guidelines": []}


def test_a_components_guideline_is_not_answered_as_the_projects(served):
    """The answer has no place to say which component a rule binds, so it would read as a rule of
    the whole project."""
    _commit(served.repo, {"docs/api.md": "the api's\n", ".beeverforge/project.yaml": _manifest(
        ["docs/style.md"], components={"api": {"path": "api/**", "stack": "python",
                                               "guidelines": ["docs/api.md"]}})})

    assert [g["path"] for g in served.said()["guidelines"]] == ["docs/style.md"]


# ── which commit ─────────────────────────────────────────────────────────────────────────────────

def test_it_reads_the_base_branch_and_not_a_jobs_branch_or_the_working_tree(served):
    base = _git(served.repo, "rev-parse", "main")
    _git(served.repo, "checkout", "-q", "-b", "beeverforge/7")
    _commit(served.repo, {"docs/style.md": "WHAT A JOB WROTE\n", "docs/new.md": "ITS OWN\n",
                          ".beeverforge/project.yaml": _manifest(["docs/style.md", "docs/new.md"])})
    (served.repo / "docs/testing.md").write_text("NOT COMMITTED\n")

    assert served.said() == {"revision": base, "guidelines": [_entry("docs/style.md", STYLE),
                                                              _entry("docs/testing.md", TESTING)]}


MANIFEST = ".beeverforge/project.yaml"
BOTH = ["docs/style.md", "docs/testing.md"]


def _unknown(got) -> str:
    assert got.status_code == 503, got.text
    assert "unknown, not none" in got.json()["detail"]
    return got.json()["detail"]


def test_with_no_main_and_no_declared_base_no_branch_is_guessed(served):
    """A job here is refused, since `main` names nothing: so is the read, whatever is checked out."""
    _git(served.repo, "branch", "-m", "main", "trunk")
    _unknown(served.get())
    _git(served.repo, "checkout", "-q", "-b", "beeverforge/7")
    _commit(served.repo, {"docs/style.md": "WHAT A JOB WROTE\n"})

    assert "base_branch" in _unknown(served.get()), "it says what settles it"


@pytest.mark.parametrize("committed", [True, False], ids=["committed", "uncommitted"])
@pytest.mark.parametrize("edit", [
    _manifest(["docs/new.md"], base_branch="develop"), _manifest(["docs/new.md"]),
    "docs: [unclosed", None], ids=["changed", "dropped", "broken", "deleted"])
def test_what_is_checked_out_does_not_move_the_base(served, edit, committed):
    base = _commit(served.repo, {MANIFEST: _manifest(BOTH, base_branch="trunk")})
    _git(served.repo, "branch", "-m", "main", "trunk")
    for other in ("develop", "beeverforge/7"):
        _git(served.repo, "checkout", "-q", "-b", other, "trunk")
        _commit(served.repo, {"docs/style.md": f"WHAT {other} SAYS\n"})
    if edit is None:
        (served.repo / MANIFEST).unlink()
    else:
        (served.repo / MANIFEST).write_text(edit)
    if committed:
        _commit(served.repo, {})

    assert served.said() == {"revision": base, "guidelines": [_entry("docs/style.md", STYLE),
                                                              _entry("docs/testing.md", TESTING)]}


def test_a_manifest_nobody_can_read_speaks_for_no_branch(served):
    _git(served.repo, "checkout", "-q", "-b", "trunk")
    trunk = _commit(served.repo, {MANIFEST: _manifest(BOTH, base_branch="trunk")})
    _git(served.repo, "checkout", "-q", "main")
    _commit(served.repo, {MANIFEST: "docs: [unclosed"})

    assert served.said()["revision"] == trunk


def _named_by_the_registry(name: str, repo_path, branch: str, kind: str = "local") -> None:
    ref = ProviderRef(kind=kind, repo=name if kind == "local" else f"acme/{name}",
                      options={"base_branch": branch})
    ProjectRegistry().add(_project(name, repo_path, kind=kind, tracker=ref))


def test_two_branches_that_each_name_themselves_are_settled_by_the_registry(served):
    _git(served.repo, "checkout", "-q", "-b", "develop")
    develop = _commit(served.repo, {MANIFEST: _manifest(BOTH, base_branch="develop")})

    said = _unknown(served.get())
    _named_by_the_registry("named", served.repo, "develop")

    assert "develop" in said and "main" in said
    assert served.said("named")["revision"] == develop


@pytest.fixture
def hosted(served, monkeypatch):
    """The same repository behind a forge: the core reads it from its own cached clone."""
    ProjectRegistry().add(_project("web", "https://github.com/acme/web.git", kind="github"))
    real = registry.clone_url_for
    monkeypatch.setattr(registry, "clone_url_for", lambda p, repo="", *, token=None: (
        f"file://{served.repo}" if p.forge.kind == "github" else real(p, repo, token=token)))
    return served


def test_a_hosted_project_is_read_from_the_forge_as_it_stands_now(hosted):
    first = hosted.said("web")
    merged = _commit(hosted.repo, {"docs/style.md": "AS MERGED\n"})

    assert first["guidelines"][0] == _entry("docs/style.md", STYLE)
    assert hosted.said("web") == {"revision": merged,
                                  "guidelines": [_entry("docs/style.md", "AS MERGED\n"),
                                                 _entry("docs/testing.md", TESTING)]}


@pytest.fixture(params=["local", "github"])
def either(request, hosted):
    """A project whose registry names the branch asked for, on a local repository or behind a
    forge: `either(branch)` answers what is read of it."""
    def said(branch: str):
        _named_by_the_registry("named", hosted.repo if request.param == "local" else
                               "https://github.com/acme/named.git", branch, kind=request.param)
        return hosted.get("named")
    return SimpleNamespace(repo=hosted.repo, get=said)


def test_the_registry_says_where_the_manifest_is_read_and_the_manifest_names_the_base(either):
    """As a job has it: the registry's branch is where its manifest is read, and the job is cut
    from the `base_branch` that manifest declares."""
    _git(either.repo, "checkout", "-q", "-b", "develop")
    develop = _commit(either.repo, {"docs/style.md": "DEVELOP'S\n"})
    _git(either.repo, "checkout", "-q", "main")
    _commit(either.repo, {MANIFEST: _manifest([], base_branch="develop")})

    got = either.get("main")

    assert got.status_code == 200, got.text
    assert (got.json()["revision"], len(got.json()["guidelines"])) == (develop, 2)


def test_a_manifest_that_declares_no_base_means_main_wherever_it_is_read(either):
    main = _git(either.repo, "rev-parse", "main")
    _git(either.repo, "checkout", "-q", "-b", "release")
    _commit(either.repo, {"docs/style.md": "THE RELEASE'S\n"})

    got = either.get("release")

    assert got.status_code == 200, got.text
    assert got.json()["revision"] == main


def test_a_branch_the_registry_names_and_nobody_has_is_a_503(either):
    _unknown(either.get("nowhere"))


@pytest.mark.parametrize("base", ["main", "develop"], ids=["the default", "declared"])
def test_a_forge_that_stops_answering_is_a_503_and_not_the_clone_it_left(hosted, base):
    _commit(hosted.repo, {MANIFEST: _manifest(BOTH, base_branch=base)})
    _git(hosted.repo, "branch", "develop")
    first = hosted.said("web")
    away = hosted.repo.rename(hosted.tmp / "away")

    _unknown(hosted.get("web"))

    away.rename(hosted.repo)
    assert hosted.said("web") == first


def test_a_declared_base_the_forge_lacks_is_a_503_and_never_another_branch(hosted):
    _commit(hosted.repo, {".beeverforge/project.yaml": _manifest(["docs/style.md"],
                                                                 base_branch="nowhere")})
    for project in ("web", "shop"):
        got = hosted.get(project)
        assert got.status_code == 503, got.text
        assert "unknown, not none" in got.json()["detail"]


@pytest.mark.parametrize("how", ["no manifest", "not yaml", "no repository"])
def test_what_could_not_be_read_is_a_503_and_never_an_empty_list(served, how):
    if how == "no repository":
        ProjectRegistry().add(_project("shop2", served.tmp / "nowhere"))
    else:
        _commit(served.repo, {".beeverforge/project.yaml": "docs: [unclosed"})
        if how == "no manifest":
            _git(served.repo, "rm", "-q", "-r", ".beeverforge")
            _git(served.repo, "commit", "-q", "-m", "gone")

    got = served.get("shop2" if how == "no repository" else "shop")

    assert got.status_code == 503, got.text
    assert "unknown, not none" in got.json()["detail"]
    assert str(served.tmp) not in got.text and "/tmp" not in got.text, "a path of the server's"


# ── who may read it ──────────────────────────────────────────────────────────────────────────────

def test_the_product_and_the_floor_read_it_and_nobody_else(served):
    assert served.get(token=FLOOR_TOKEN).status_code == 200
    for token in ("", "nobody-issued-this"):
        got = served.get(token=token)
        assert (got.status_code, got.json()["detail"]) == (401, "unauthorized")


def test_an_unknown_project_and_one_with_no_product_role_are_the_one_404(served):
    off = ProductConfig(docs_repo="acme/context", enabled=False)
    for name, product in (("quiet", None), ("hushed", off)):
        ProjectRegistry().add(_project(name, served.repo, product=product))
        registered = served.get(name)
        ProjectRegistry().remove(name)
        unknown = served.get(name)
        assert registered.status_code == unknown.status_code == 404
        assert registered.content == unknown.content
        assert unknown.json()["detail"] == f"no project named {name!r} in this deployment"


# ── nothing outside the repository ───────────────────────────────────────────────────────────────

def test_a_path_that_leaves_the_repository_is_refused_and_never_read(served):
    secret = "SECRET-OUTSIDE-THE-TREE"
    vault = served.tmp / "vault"
    vault.mkdir()
    (vault / "secret.md").write_text(secret)
    (served.repo / ".git/info/secret.md").write_text(secret)
    (served.repo / ".gitignore").write_text(".env\n")
    (served.repo / ".env").write_text(secret)
    for link, to in (("abs.md", vault / "secret.md"), ("up.md", "../../vault/secret.md"),
                     ("dir", vault), ("loop.md", "loop.md")):
        (served.repo / "docs" / link).symlink_to(to)
    outside = ["../vault/secret.md", str(vault / "secret.md"), "docs/../../vault/secret.md",
               "docs/abs.md", "docs/up.md", "docs/dir/secret.md"]
    others = [".git/info/secret.md", ".env", "docs/loop.md", "docs/a\0b.md", "docs", "."]
    _commit(served.repo, {".beeverforge/project.yaml": _manifest(
        [*outside, *others, "docs/style.md"])})

    got = served.get()

    assert got.status_code == 200, got.text
    assert secret not in got.text
    *refused, there = got.json()["guidelines"]
    assert [g["path"] for g in refused] == [*outside, *others]
    for entry in refused:
        assert entry["text"] is None and entry["size"] is None and entry["error"], entry
        assert ("outside the repository" in entry["error"]) == (entry["path"] in outside), entry
        assert "Error" not in entry["error"], "a class name is no reason a person reads"
    assert there == _entry("docs/style.md", STYLE)


def test_a_link_that_stays_inside_the_repository_is_followed(served):
    (served.repo / "docs/also.txt").symlink_to("../HOUSE")
    _commit(served.repo, {"HOUSE": "the house rule\n",
                          ".beeverforge/project.yaml": _manifest(["docs/also.txt"])})

    assert served.said()["guidelines"] == [_entry("docs/also.txt", "the house rule\n")]


def test_a_parent_step_after_a_directory_link_uses_the_target_directory(served):
    path = "docs/current/../HOUSE"
    (served.repo / "docs/current").symlink_to("../versions/v2", target_is_directory=True)
    _commit(served.repo, {
        "versions/v2/README": "current version",
        "versions/HOUSE": "the rule for all versions",
        "docs/HOUSE": "a different rule",
        ".beeverforge/project.yaml": _manifest([path, "docs/style.md"]),
    })

    assert served.said()["guidelines"] == [
        _entry(path, "the rule for all versions"), _entry("docs/style.md", STYLE),
    ]


# ── how large ────────────────────────────────────────────────────────────────────────────────────

def test_a_document_past_the_bound_is_named_with_its_size_and_not_sent(served):
    """64,000 characters, counted as characters: `é` is one, not its two bytes."""
    _commit(served.repo, {"docs/style.md": "é" * 64_000, "docs/testing.md": "é" * 64_001})

    whole, long = served.said()["guidelines"]

    assert whole == _entry("docs/style.md", "é" * 64_000)
    assert long == {"path": "docs/testing.md", "size": 64_001, "text": None, "error": None}


@pytest.mark.parametrize("char", ["a", "\x01", "文", "😀"], ids=["ascii", "escaped", "cjk", "astral"])
def test_the_whole_answer_stays_under_what_a_client_takes(served, char):
    """Measured on the bytes that leave, where one character is one to six of them. What did not
    fit is named with its size, and a short document after it is still sent."""
    names = [f"docs/{n:02}.md" for n in range(40)]
    _commit(served.repo, {**dict.fromkeys(names, char * 60_000), ".beeverforge/project.yaml":
                          _manifest([*names, "docs/style.md"])})

    got = served.get()
    *long, short = got.json()["guidelines"]

    assert ONE_MIB // 3 < len(got.content) <= 800_000
    sent = [g for g in long if g["text"] is not None]
    assert 0 < len(sent) < len(long) and long[:len(sent)] == sent
    assert all(g["size"] == 60_000 and g["error"] is None for g in long)
    assert short == _entry("docs/style.md", STYLE)


def test_more_names_than_an_answer_holds_are_refused_and_none_is_dropped_in_silence(served):
    _commit(served.repo, {".beeverforge/project.yaml": _manifest(
        [f"docs/{'n' * 200}-{n}.md" for n in range(4_000)])})

    got = served.get()

    assert got.status_code == 503 and "4000 guidelines" in got.json()["detail"], got.text[:300]
