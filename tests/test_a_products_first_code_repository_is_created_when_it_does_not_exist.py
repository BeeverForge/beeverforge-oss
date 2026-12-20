"""#260: a product's first code repository is created when it does not exist.

The rule this file holds:

  1. `product_first_source` with `create` makes the code repository in the product's forge
     organisation, empty or from the template the person names, and refuses by name when the
     credential cannot create one;
  2. what the repository is to hold (language, framework, build) is read from a document in the
     product's context, shown in the plan, never guessed — and the person names it when no
     document there does;
  3. onboarding runs on the new repository (manifest, box proof, map), and the breakdown waits
     until its box is proven, saying which onboarding step is missing until then;
  4. a second run finds the repository and says so, changing nothing twice;
  5. the command line and `POST /api/act` both reach the new parameters.

The registry, the action layer, the command line and the API are real. The forge that creates the
repository is a double over a bare context repository on this machine; the engine and the harness
are never called.
"""

from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from beeverforge import actions
from beeverforge.actions import base, catalog
from beeverforge.actions.base import Actor
from tests import the_git_bed

git_bed = the_git_bed.git_bed

ADMIN = Actor(id="ana", display="ana", via="cli", admin=True)
IDENTITY = (("GIT_AUTHOR_NAME", "t"), ("GIT_AUTHOR_EMAIL", "t@t"),
            ("GIT_COMMITTER_NAME", "t"), ("GIT_COMMITTER_EMAIL", "t@t"))
HOLDS_DOC = """# Architecture

- Language: Python
- Framework: FastAPI
- Build: pip install -e .
"""


def _act(name: str, /, **params):
    return asyncio.run(actions.perform(name, by=ADMIN, **params))


def _git(*args, cwd=None) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)


def _deployment(root: Path, monkeypatch) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("HOME", str(root))
    for var in ("BEEVERFORGE_PANEL_TOKEN", "BEEVERFORGE_PANEL_TOKENS",
                "BEEVERFORGE_PRODUCT_TOKEN", "BEEVERFORGE_PRODUCT_TOKENS"):
        monkeypatch.delenv(var, raising=False)
    from tests import one_machine as om

    om.a_deployment(root, monkeypatch=monkeypatch)
    for key, value in IDENTITY:
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(root / "checkouts"))
    from beeverforge import box_prove

    monkeypatch.setattr(box_prove, "PROOF_DIR", root / "proofs")
    return root


def _registry(root: Path) -> dict:
    return yaml.safe_load((root / "registry.yaml").read_text())["projects"]


def _rewrite_registry(root: Path, row: dict) -> None:
    path = root / "registry.yaml"
    data = yaml.safe_load(path.read_text())
    data["projects"]["myapp"] = row
    path.write_text(yaml.safe_dump(data))


@pytest.fixture
def local_started(tmp_path, monkeypatch):
    """`myapp` started before its code on this machine, through the row: its context repository
    is the bare repository the local forge owns, with `ana` its product owner."""
    root = _deployment(tmp_path / "machine", monkeypatch)
    out = _act("product_start", project="myapp", docs_repo="myapp-context")
    assert out.ok, out.message
    path = root / "registry.yaml"
    data = yaml.safe_load(path.read_text())
    data["projects"]["myapp"]["product"]["admins"] = ["ana"]
    path.write_text(yaml.safe_dump(data))
    return root


def _context_bare() -> Path:
    from beeverforge.adapters.forge.local import LocalForge

    return Path(LocalForge("myapp", "").clone_url("myapp-context"))


def _write_context_document(rel: str, text: str) -> None:
    """Commit `text` at `rel` into the context repository, as the person who owns it."""
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "context"
        _git("clone", "-q", str(_context_bare()), str(work))
        path = work / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        _git("add", "-A", cwd=work)
        _git("commit", "-qm", "the context says what the repository holds", cwd=work)
        _git("push", "-q", "origin", "HEAD:main", cwd=work)


class _CreatingForge:
    """The forge port over the local bare context repository: it records what it was asked to
    create, can refuse by name, and answers "found" on a second ask."""

    def __init__(self, context: Path, *, existing: bool = False, refusal: str = ""):
        self.context = context
        self.existing = existing
        self.refusal = refusal
        self.calls: list[dict] = []
        self.made: set[str] = set()

    def create_repository(self, *, name, private=True, description="", template=""):
        self.calls.append({"name": name, "private": private, "description": description,
                           "template": template})
        if self.refusal:
            raise RuntimeError(self.refusal)
        full = f"acme/{name}"
        if self.existing or full in self.made:
            return full, False
        self.made.add(full)
        return full, True

    def clone_url(self, repo, *, token=None):
        return str(self.context) if "context" in (repo or "") \
            else f"https://github.com/{repo}.git"

    def list_branches(self, repo="", *, prefix=""):
        return []

    def pr_for_head(self, head, *, repo=""):
        return ""

    def open_pr(self, *, head, base, title, body, repo=""):
        return ""

    def pr_status(self, *, pr, repo=""):
        return "open"


def _hosted_started(local_started: Path, monkeypatch, *, existing: bool = False,
                    refusal: str = "") -> _CreatingForge:
    """`myapp` on a hosted forge whose owner is `acme`, its context served from the local bare
    repository by the doubled forge."""
    forge = _CreatingForge(_context_bare(), existing=existing, refusal=refusal)
    from beeverforge.adapters.forge import registry as forges
    from beeverforge.product import before_code, onboard

    monkeypatch.setattr(forges, "build_forge", lambda *a, **kw: forge)
    monkeypatch.setattr(onboard, "_context_token", lambda _project: None)
    # the code repository's URL is the doubled forge's; reading a manifest from it is not this
    # test's question (there is no checkout behind the URL)
    monkeypatch.setattr(before_code, "_waiting", lambda _project: ())
    row = _registry(local_started)["myapp"]
    row["repo_path"] = ""
    row["tracker"] = {"kind": "github", "repo": None, "options": {}}
    row["forge"] = None
    row["ci"] = None
    row["product"]["docs_repo"] = "acme/myapp-context"
    _rewrite_registry(local_started, row)
    return forge


@pytest.fixture
def onboarding(monkeypatch):
    """The onboarding row's body recorded: what repository it was handed and whether the context
    was left alone."""
    calls: list[dict] = []

    async def recorded(*, project, by, **params):
        calls.append({"project": project, "by": by, **params})
        return actions.done("onboarding is running on the worker", state="running", handle="h1",
                            steps=[{"step": "manifest", "state": "done", "said": "proposed"},
                                   {"step": "proof", "state": "running", "said": "proving"}])

    monkeypatch.setattr(catalog, "_onboard", recorded)
    return calls


def _hosted(local_started, monkeypatch, onboarding, *, existing=False, refusal=""):
    forge = _hosted_started(local_started, monkeypatch, existing=existing, refusal=refusal)
    return forge


# ── 1. creating the repository ────────────────────────────────────────────────────────────────

def test_create_makes_the_repository_in_the_products_organisation_and_records_it(
        local_started, monkeypatch, onboarding):
    forge = _hosted(local_started, monkeypatch, onboarding)

    out = _act("product_first_source", project="myapp", repo_path="myapp", create=True,
               language="Python", framework="FastAPI", build="pip install -e .")

    assert out.ok and out.data["created"] and not out.data["found"], out.message
    assert out.data["entry"] == "acme/myapp" and out.data["repo_path"] \
        == "https://github.com/acme/myapp.git"
    assert forge.calls == [{"name": "myapp", "private": True, "description": forge.calls[0][
        "description"], "template": ""}], forge.calls
    row = _registry(local_started)["myapp"]
    assert row["repo_path"] == "https://github.com/acme/myapp.git"
    assert row["tracker"]["repo"] == "acme/myapp"
    assert row["product"]["awaiting_box_proof"] is True
    assert out.data["plan"]["holds"] == {"language": "Python", "framework": "FastAPI",
                                         "build": "pip install -e ."}
    assert out.data["plan"]["template"] == "" and out.data["plan"]["empty"] is True


def test_a_named_template_is_the_one_the_forge_is_asked_for(local_started, monkeypatch,
                                                            onboarding):
    forge = _hosted(local_started, monkeypatch, onboarding)

    out = _act("product_first_source", project="myapp", repo_path="myapp", create=True,
               template="acme/service-template", language="Python", framework="FastAPI",
               build="pip install -e .")

    assert out.ok, out.message
    assert forge.calls[0]["template"] == "acme/service-template"
    assert out.data["template"] == "acme/service-template" and out.data["plan"]["empty"] is False


def test_a_repository_in_another_organisation_is_refused_before_anything_is_created(
        local_started, monkeypatch, onboarding):
    forge = _hosted(local_started, monkeypatch, onboarding)

    out = _act("product_first_source", project="myapp", repo_path="other/myapp", create=True,
               language="Python", framework="FastAPI", build="pip install -e .")

    assert out.code == base.INVALID and "organisation" in out.message, out.message
    assert forge.calls == [] and _registry(local_started)["myapp"]["repo_path"] == ""


def test_on_this_machine_create_makes_the_repository_at_the_path_named(
        local_started, monkeypatch, onboarding):
    where = local_started / "new-code"
    assert not where.exists()

    out = _act("product_first_source", project="myapp", repo_path=str(where), create=True,
               language="Python", framework="FastAPI", build="pip install -e .")

    assert out.ok and out.data["created"], out.message
    assert (where / ".git").is_dir(), "no git repository was made at the path"
    assert _registry(local_started)["myapp"]["repo_path"] == str(where)


def test_a_credential_that_cannot_create_is_refused_by_name_and_nothing_is_recorded(
        local_started, monkeypatch, onboarding, caplog):
    refusal = "HTTP 403: Resource not accessible by integration"
    forge = _hosted(local_started, monkeypatch, onboarding, refusal=refusal)
    before = (local_started / "registry.yaml").read_text()
    tip = _git("--git-dir", str(_context_bare()), "rev-parse", "main").stdout

    out = _act("product_first_source", project="myapp", repo_path="myapp", create=True,
               language="Python", framework="FastAPI", build="pip install -e .")

    assert not out.ok and "403" in out.message and "myapp" in out.message, out.message
    assert "first-source" in out.message
    assert (local_started / "registry.yaml").read_text() == before
    assert _git("--git-dir", str(_context_bare()), "rev-parse", "main").stdout == tip
    assert forge.calls


def test_a_second_run_finds_the_repository_and_says_so_without_creating_twice(
        local_started, monkeypatch, onboarding):
    from beeverforge.box_prove import Proof, save

    forge = _hosted(local_started, monkeypatch, onboarding)
    first = _act("product_first_source", project="myapp", repo_path="myapp", create=True,
                 language="Python", framework="FastAPI", build="pip install -e .")
    assert first.ok, first.message
    tip = _git("--git-dir", str(_context_bare()), "rev-parse", "main").stdout
    calls = len(forge.calls)
    save(Proof(project="myapp", image="img:1", ok=True, findings=[]))

    again = _act("product_first_source", project="myapp", repo_path="myapp", create=True,
                 language="Python", framework="FastAPI", build="pip install -e .")

    assert again.ok and again.data["found"] and not again.data["created"], again.message
    assert "found" in again.message.lower() or "already" in again.message.lower(), again.message
    assert len(forge.calls) == calls, "the forge was asked to create a second time"
    assert _git("--git-dir", str(_context_bare()), "rev-parse", "main").stdout == tip


# ── 2. what it is to hold, read or named ──────────────────────────────────────────────────────

def test_the_context_document_names_what_the_repository_holds_and_the_plan_repeats_it(
        local_started, monkeypatch, onboarding):
    _write_context_document("docs/architecture.md", HOLDS_DOC)
    _hosted(local_started, monkeypatch, onboarding)

    out = _act("product_first_source", project="myapp", repo_path="myapp", create=True)

    assert out.ok, out.message
    plan = out.data["plan"]
    assert plan["holds"] == {"language": "Python", "framework": "FastAPI",
                             "build": "pip install -e ."}
    assert all("docs/architecture.md" in where for where in plan["sources"].values()), plan
    assert "Framework: FastAPI" in out.message or "framework: FastAPI" in out.message, out.message


def test_with_no_document_and_no_names_the_plan_refuses_and_guesses_nothing(
        local_started, monkeypatch, onboarding):
    forge = _hosted(local_started, monkeypatch, onboarding)
    before = (local_started / "registry.yaml").read_text()

    out = _act("product_first_source", project="myapp", repo_path="myapp", create=True)

    assert not out.ok and out.code == base.INVALID, out.message
    assert all(word in out.message.lower() for word in ("language", "framework", "build")), \
        out.message
    assert forge.calls == [] and (local_started / "registry.yaml").read_text() == before


def test_the_person_names_only_what_the_document_does_not(tmp_path, monkeypatch, onboarding):
    root = _deployment(tmp_path / "machine", monkeypatch)
    assert _act("product_start", project="myapp", docs_repo="myapp-context").ok
    _write_context_document("docs/architecture.md", "Language: Python\n")
    _hosted_started(root, monkeypatch)
    path = root / "registry.yaml"
    data = yaml.safe_load(path.read_text())
    data["projects"]["myapp"]["product"]["admins"] = ["ana"]
    path.write_text(yaml.safe_dump(data))

    out = _act("product_first_source", project="myapp", repo_path="myapp", create=True,
               framework="FastAPI", build="pip install -e .")

    assert out.ok, out.message
    assert out.data["plan"]["holds"] == {"language": "Python", "framework": "FastAPI",
                                         "build": "pip install -e ."}
    assert "architecture.md" in out.data["plan"]["sources"]["language"]
    assert "person" in out.data["plan"]["sources"]["framework"] or \
        "named" in out.data["plan"]["sources"]["framework"]


# ── 3. onboarding runs, and the breakdown waits until the box is proven ────────────────────────

def test_onboarding_runs_on_the_created_repository_without_touching_the_context(
        local_started, monkeypatch, onboarding):
    _hosted(local_started, monkeypatch, onboarding)

    out = _act("product_first_source", project="myapp", repo_path="myapp", create=True,
               language="Python", framework="FastAPI", build="pip install -e .")

    assert out.ok, out.message
    assert onboarding == [{"project": "myapp", "by": ADMIN, "skip_context": True}], onboarding
    assert out.data["onboarding"]["handle"] == "h1"
    assert "onboarding" in out.message.lower()


def test_the_breakdown_waits_for_the_box_proof_and_names_the_missing_step(
        local_started, monkeypatch, onboarding):
    from beeverforge.product import breaking

    started = []

    async def worker(*, project, number, by, asked_for):
        started.append((project, number, asked_for))
        return [{"ok": True, "ref": "#1", "detail": ""}]

    monkeypatch.setattr(catalog, "_broken_down_on_the_worker", worker)
    _hosted(local_started, monkeypatch, onboarding)
    assert _act("product_first_source", project="myapp", repo_path="myapp", create=True,
                language="Python", framework="FastAPI", build="pip install -e .").ok
    # a requirement exists in the context and is accepted while the box is not proven
    out = _act("product_break_down", project="myapp", number="1", yes=True)

    assert not out.ok and out.data.get("reason") != base.NO_CODE_YET, out.message
    assert "box" in out.message.lower() and "proof" in out.message.lower() or \
        "proven" in out.message.lower(), out.message
    assert started == []
    from beeverforge.registry import ProjectRegistry

    project = ProjectRegistry().get("myapp")
    assert breaking.start_now(project, 1, actor="ana", asked_for=True) == breaking.WAITS

    from beeverforge.box_prove import Proof, save
    from beeverforge.registry import ProjectRegistry

    save(Proof(project="myapp", image="img:1", ok=True, findings=[]))
    from beeverforge.product.before_code import onboarding_missing_step

    project = ProjectRegistry().get("myapp")
    assert onboarding_missing_step(project) == "", "a proven box still waits"
    from beeverforge.product.before_code import breakdown_wait

    assert breakdown_wait(project, 1, "en") == "", "the breakdown still waits after the proof"


# ── 4. both transports ─────────────────────────────────────────────────────────────────────────

def test_the_panel_route_creates_through_the_same_row(local_started, monkeypatch, onboarding):
    _hosted(local_started, monkeypatch, onboarding)

    r = TestClient(__import__("beeverforge.api.app", fromlist=["app"]).app).post(
        "/api/act/product_first_source",
        json={"params": {"project": "myapp", "repo_path": "myapp", "create": True,
                         "language": "Python", "framework": "FastAPI",
                         "build": "pip install -e ."}})

    assert r.status_code == 200, r.text
    assert r.json()["ok"] and r.json()["data"]["created"], r.text


def test_the_command_line_creates_through_the_same_row(local_started, monkeypatch, onboarding):
    _hosted(local_started, monkeypatch, onboarding)
    from typer.testing import CliRunner

    from beeverforge.cli import app as cli

    out = CliRunner().invoke(cli, [
        "product", "first-source", "myapp", "myapp", "--create",
        "--language", "Python", "--framework", "FastAPI", "--build", "pip install -e ."])

    assert out.exit_code == 0, out.output
    assert "created" in out.output.lower() and "FastAPI" in out.output, out.output
    assert _registry(local_started)["myapp"]["repo_path"] == "https://github.com/acme/myapp.git"
