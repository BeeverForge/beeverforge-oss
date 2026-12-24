"""#260: a product's first code repository is created when it does not exist.

The rule this file holds:

  1. `product_first_source` with `create` and `dry_run` returns the plan without making anything;
     with `yes` it makes the code repository in the product's forge organisation, empty or from
     the template the person names, and refuses by name when the credential cannot create one;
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


def _write_requirement(number: int, *, accepted: bool = False) -> None:
    from beeverforge.product.authoring import _set_status_accepted, render_requirement
    from beeverforge.product.role import RequirementDraft

    text = render_requirement(RequirementDraft(title=f"Export {number}",
                                              why="the month closes",
                                              must_be_true=["it exports"]), number=number)
    if accepted:
        text, _ = _set_status_accepted(text, accepted_by="ana", day="2026-10-21")
    _write_context_document(f"requirements/{number:04d}-export.md", text)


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
    from beeverforge import factory

    def no_checkout(_project):
        raise RuntimeError("there is no checkout behind the doubled forge's URL")

    monkeypatch.setattr(factory, "resolve_repo_path", no_checkout)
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

    out = _act("product_first_source", project="myapp", repo_path="myapp", create=True, yes=True,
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

    out = _act("product_first_source", project="myapp", repo_path="myapp", create=True, yes=True,
               template="acme/service-template", language="Python", framework="FastAPI",
               build="pip install -e .")

    assert out.ok, out.message
    assert forge.calls[0]["template"] == "acme/service-template"
    assert out.data["template"] == "acme/service-template" and out.data["plan"]["empty"] is False


def test_the_dry_run_returns_the_plan_and_creates_nothing(local_started, monkeypatch,
                                                          onboarding):
    forge = _hosted(local_started, monkeypatch, onboarding)
    before = (local_started / "registry.yaml").read_text()
    tip = _git("--git-dir", str(_context_bare()), "rev-parse", "main").stdout

    out = _act("product_first_source", project="myapp", repo_path="myapp", create=True,
               dry_run=True, template="acme/service-template", language="Python",
               framework="FastAPI", build="pip install -e .")

    assert out.ok and out.data["dry_run"] is True, out.message
    plan = out.data["plan"]
    assert plan["repository"] == "acme/myapp"
    assert plan["where"] == "https://github.com/acme/myapp.git"
    assert plan["template"] == "acme/service-template" and plan["empty"] is False
    assert plan["holds"] == {"language": "Python", "framework": "FastAPI",
                             "build": "pip install -e ."}
    assert all(word in out.message for word in ("acme/myapp", "https://github.com", "Python")), \
        out.message
    assert "dry run" in out.message.lower(), out.message
    assert forge.calls == [] and onboarding == []
    assert (local_started / "registry.yaml").read_text() == before
    assert _git("--git-dir", str(_context_bare()), "rev-parse", "main").stdout == tip


def test_on_this_machine_the_dry_run_makes_no_directory(local_started, monkeypatch,
                                                        onboarding):
    where = local_started / "planned-code"
    before = (local_started / "registry.yaml").read_text()
    tip = _git("--git-dir", str(_context_bare()), "rev-parse", "main").stdout

    out = _act("product_first_source", project="myapp", repo_path=str(where), create=True,
               dry_run=True, language="Python", framework="FastAPI", build="pip install -e .")

    assert out.ok and out.data["dry_run"] is True, out.message
    assert out.data["plan"]["repository"] == str(where)
    assert out.data["plan"]["where"] == str(where)
    assert out.data["plan"]["empty"] is True and out.data["plan"]["template"] == ""
    assert not where.exists(), "the dry run made the directory"
    assert onboarding == []
    assert (local_started / "registry.yaml").read_text() == before
    assert _git("--git-dir", str(_context_bare()), "rev-parse", "main").stdout == tip


def test_creating_without_the_yes_is_refused_and_creates_nothing(local_started, monkeypatch,
                                                                 onboarding):
    forge = _hosted(local_started, monkeypatch, onboarding)
    before = (local_started / "registry.yaml").read_text()
    tip = _git("--git-dir", str(_context_bare()), "rev-parse", "main").stdout

    out = _act("product_first_source", project="myapp", repo_path="myapp", create=True,
               language="Python", framework="FastAPI", build="pip install -e .")

    assert not out.ok and out.code == base.INVALID, (out.code, out.message)
    assert "needs `yes`" in out.message and "nothing was created" in out.message, out.message
    assert out.data["needs"] == "yes" and out.data["plan"]["repository"] == "acme/myapp"
    assert forge.calls == [] and onboarding == []
    assert (local_started / "registry.yaml").read_text() == before
    assert _git("--git-dir", str(_context_bare()), "rev-parse", "main").stdout == tip

    false_word = _act("product_first_source", project="myapp", repo_path="myapp", create=True,
                      yes="false", language="Python", framework="FastAPI",
                      build="pip install -e .")
    assert not false_word.ok and false_word.code == base.INVALID, false_word.message
    assert forge.calls == [] and (local_started / "registry.yaml").read_text() == before


def test_with_the_yes_it_creates_what_the_dry_run_planned(local_started, monkeypatch,
                                                          onboarding):
    forge = _hosted(local_started, monkeypatch, onboarding)
    params = {"project": "myapp", "repo_path": "myapp", "create": True,
              "template": "acme/service-template", "language": "Python",
              "framework": "FastAPI", "build": "pip install -e ."}
    planned = _act("product_first_source", **params, dry_run=True)
    assert planned.ok and forge.calls == [], planned.message

    out = _act("product_first_source", **params, yes=True)

    assert out.ok and out.data["created"], out.message
    assert out.data["plan"] == planned.data["plan"], (out.data["plan"], planned.data["plan"])
    assert out.data["entry"] == planned.data["plan"]["repository"] == "acme/myapp"
    assert out.data["repo_path"] == planned.data["plan"]["where"] \
        == "https://github.com/acme/myapp.git"
    assert out.data["holds"] == planned.data["plan"]["holds"]
    assert forge.calls == [{"name": "myapp", "private": True,
                            "description": forge.calls[0]["description"],
                            "template": "acme/service-template"}], forge.calls
    assert _registry(local_started)["myapp"]["repo_path"] == planned.data["plan"]["where"]


def test_a_repository_in_another_organisation_is_refused_before_anything_is_created(
        local_started, monkeypatch, onboarding):
    forge = _hosted(local_started, monkeypatch, onboarding)

    out = _act("product_first_source", project="myapp", repo_path="other/myapp", create=True, yes=True,
               language="Python", framework="FastAPI", build="pip install -e .")

    assert out.code == base.INVALID and "organisation" in out.message, out.message
    assert forge.calls == [] and _registry(local_started)["myapp"]["repo_path"] == ""


def test_a_repository_url_on_another_forge_is_refused_before_anything_is_created(
        local_started, monkeypatch, onboarding):
    forge = _hosted(local_started, monkeypatch, onboarding)

    out = _act("product_first_source", project="myapp",
               repo_path="https://gitlab.com/acme/myapp.git", create=True, yes=True,
               language="Python", framework="FastAPI", build="pip install -e .")

    assert not out.ok and out.code == base.INVALID, (out.code, out.message)
    assert "forge" in out.message, out.message
    assert forge.calls == [] and _registry(local_started)["myapp"]["repo_path"] == ""


def test_on_this_machine_an_address_on_another_forge_makes_no_directory(
        local_started, monkeypatch, onboarding):
    outside = local_started / "where-the-run-stands"
    outside.mkdir()
    monkeypatch.chdir(outside)

    out = _act("product_first_source", project="myapp",
               repo_path="https://github.com/acme/myapp.git", create=True, yes=True,
               language="Python", framework="FastAPI", build="pip install -e .")

    assert not out.ok and out.code == base.INVALID, (out.code, out.message)
    assert "forge" in out.message, out.message
    assert list(outside.iterdir()) == [], "a directory was made for an address on another forge"
    assert _registry(local_started)["myapp"]["repo_path"] == ""


def test_a_template_fills_a_directory_that_already_exists_and_is_empty(
        local_started, monkeypatch, onboarding):
    where = local_started / "new-code"
    where.mkdir()
    template = local_started / "skeleton"
    template.mkdir()
    (template / "README.md").write_text("# skeleton\n", encoding="utf-8")

    out = _act("product_first_source", project="myapp", repo_path=str(where), create=True, yes=True,
               template=str(template), language="Python", framework="FastAPI",
               build="pip install -e .")

    assert out.ok and out.data["created"], out.message
    assert (where / "README.md").read_text(encoding="utf-8") == "# skeleton\n"
    assert _registry(local_started)["myapp"]["repo_path"] == str(where)


def test_on_this_machine_create_makes_the_repository_at_the_path_named(
        local_started, monkeypatch, onboarding):
    where = local_started / "new-code"
    assert not where.exists()

    out = _act("product_first_source", project="myapp", repo_path=str(where), create=True, yes=True,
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

    out = _act("product_first_source", project="myapp", repo_path="myapp", create=True, yes=True,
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
    first = _act("product_first_source", project="myapp", repo_path="myapp", create=True, yes=True,
                 language="Python", framework="FastAPI", build="pip install -e .")
    assert first.ok, first.message
    tip = _git("--git-dir", str(_context_bare()), "rev-parse", "main").stdout
    calls = len(forge.calls)
    save(Proof(project="myapp", image="img:1", ok=True, findings=[]))

    again = _act("product_first_source", project="myapp", repo_path="myapp", create=True, yes=True,
                 language="Python", framework="FastAPI", build="pip install -e .")

    assert again.ok and again.data["found"] and not again.data["created"], again.message
    assert "found" in again.message.lower() or "already" in again.message.lower(), again.message
    assert "None" not in again.message, again.message
    assert len(forge.calls) == calls, "the forge was asked to create a second time"
    assert _git("--git-dir", str(_context_bare()), "rev-parse", "main").stdout == tip


# ── 2. what it is to hold, read or named ──────────────────────────────────────────────────────

def test_the_context_document_names_what_the_repository_holds_and_the_plan_repeats_it(
        local_started, monkeypatch, onboarding):
    _write_context_document("docs/architecture.md", HOLDS_DOC)
    _hosted(local_started, monkeypatch, onboarding)

    out = _act("product_first_source", project="myapp", repo_path="myapp", create=True, yes=True)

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

    out = _act("product_first_source", project="myapp", repo_path="myapp", create=True, yes=True)

    assert not out.ok and out.code == base.INVALID, out.message
    assert all(word in out.message.lower() for word in ("language", "framework", "build")), \
        out.message
    assert forge.calls == [] and (local_started / "registry.yaml").read_text() == before


def test_a_markdown_heading_in_the_context_document_names_what_the_repository_holds(
        local_started, monkeypatch, onboarding):
    _write_context_document(
        "docs/architecture.md",
        "# Architecture\n\n## Language: Python\n\n## Framework: FastAPI\n\n"
        "## Build: pip install -e .\n")
    _hosted(local_started, monkeypatch, onboarding)

    out = _act("product_first_source", project="myapp", repo_path="myapp", create=True, yes=True)

    assert out.ok, out.message
    assert out.data["plan"]["holds"] == {"language": "Python", "framework": "FastAPI",
                                         "build": "pip install -e ."}


def test_a_context_document_that_disagrees_with_a_complete_caller_is_refused_by_name(
        local_started, monkeypatch, onboarding):
    _write_context_document("docs/architecture.md", HOLDS_DOC)
    forge = _hosted(local_started, monkeypatch, onboarding)
    before = (local_started / "registry.yaml").read_text()

    out = _act("product_first_source", project="myapp", repo_path="myapp", create=True, yes=True,
               language="Ruby", framework="Rails", build="bundle install")

    assert not out.ok and out.code == base.CONFLICT, (out.code, out.message)
    assert all(word in out.message for word in ("language", "Python", "Ruby")), out.message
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

    out = _act("product_first_source", project="myapp", repo_path="myapp", create=True, yes=True,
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

    out = _act("product_first_source", project="myapp", repo_path="myapp", create=True, yes=True,
               language="Python", framework="FastAPI", build="pip install -e .")

    assert out.ok, out.message
    assert onboarding == [{"project": "myapp", "by": ADMIN, "skip_context": True}], onboarding
    assert out.data["onboarding"]["handle"] == "h1"
    assert "onboarding" in out.message.lower()


def test_on_this_machine_a_proven_box_opens_the_breakdown_before_the_manifest_merges(
        local_started, monkeypatch, onboarding):
    from beeverforge.box_prove import Proof, save
    from beeverforge.product.before_code import breakdown_wait, onboarding_missing_step
    from beeverforge.registry import ProjectRegistry

    where = local_started / "new-code"
    assert _act("product_first_source", project="myapp", repo_path=str(where), create=True, yes=True,
                language="Python", framework="FastAPI", build="pip install -e .").ok
    project = ProjectRegistry().get("myapp")
    assert onboarding_missing_step(project) == "manifest"

    save(Proof(project="myapp", image="img:1", ok=True, findings=[]))

    project = ProjectRegistry().get("myapp")
    assert onboarding_missing_step(project) == "", "a proven box still waits for the manifest"
    assert breakdown_wait(project, 1, "en") == "", "the breakdown still waits after the proof"


def test_an_onboarding_that_does_not_start_is_refused_with_its_data(
        local_started, monkeypatch, onboarding):
    _hosted(local_started, monkeypatch, onboarding)

    async def refused_here(*, project, by, **params):
        return actions.refused(base.INVALID, "the onboarding cannot run on this box")

    monkeypatch.setattr(catalog, "_onboard", refused_here)

    out = _act("product_first_source", project="myapp", repo_path="myapp", create=True, yes=True,
               language="Python", framework="FastAPI", build="pip install -e .")

    assert not out.ok and out.code == base.FAILED, (out.code, out.message)
    assert out.data["project"] == "myapp" and out.data["created"] is True
    assert out.data["onboarding_ok"] is False and out.data["reason"] == base.FAILED, out.data
    assert "Onboarding did not finish" in out.message and "cannot run" in out.message, out.message


def test_an_onboarding_that_failed_in_the_shell_is_reported_as_not_finished(
        local_started, monkeypatch, onboarding):
    _hosted(local_started, monkeypatch, onboarding)

    async def failed_document(*, project, by, **params):
        return actions.done("the onboarding of myapp failed at proof", ok=False,
                            state="onboarded",
                            steps=[{"step": "proof", "state": "failed", "said": "red"}])

    monkeypatch.setattr(catalog, "_onboard", failed_document)

    out = _act("product_first_source", project="myapp", repo_path="myapp", create=True, yes=True,
               language="Python", framework="FastAPI", build="pip install -e .")

    assert not out.ok and out.code == base.FAILED, (out.code, out.message)
    assert out.data["onboarding_ok"] is False and out.data["onboarding"]["ok"] is False
    assert out.data["created"] is True
    assert "Onboarding did not finish" in out.message, out.message


def test_every_door_into_the_breakdown_says_the_wait_while_the_box_is_unproven(
        local_started, monkeypatch, onboarding):
    from beeverforge.product import breaking, confirm, door
    from beeverforge.product import module as product_module
    from beeverforge.product.before_code import onboarding_missing_step
    from beeverforge.product.voice import breakdown_waits_for_onboarding
    from beeverforge.registry import ProjectRegistry
    from beeverforge.roles import breakdown

    where = local_started / "new-code"
    assert _act("product_first_source", project="myapp", repo_path=str(where), create=True, yes=True,
                language="Python", framework="FastAPI", build="pip install -e .").ok
    project = ProjectRegistry().get("myapp")
    step = onboarding_missing_step(project)
    assert step == "manifest"
    waits = breakdown_waits_for_onboarding(number=4, step=step)

    async def _no_engine():
        raise AssertionError("the engine was asked while the box was not proven")

    monkeypatch.setattr(door, "_engine", _no_engine)
    assert breaking.start_now(project, 4, actor="ana", asked_for=True) == breaking.WAITS
    assert confirm._confirm_breakdown(project, {"number": 4}, module=None, user="ana",
                                      lang="en") == waits
    assert confirm._also_broke_it_down(4, "ana", "Agreed.", "en", project) == f"Agreed.\n\n{waits}"

    _write_requirement(1, accepted=True)
    monkeypatch.setattr(product_module.ProductModule, "_role", lambda self: (_ for _ in ()).throw(
        AssertionError("a model was asked while the box was not proven")))
    results = breakdown.cards_of(ProjectRegistry().get("myapp"), 1, actor="ana", asked_for=True)
    assert [(r.ok, r.waits_for_code) for r in results] == [(False, True)]
    assert breakdown_waits_for_onboarding(number=1, step=step,
                                          language=None) in results[0].detail

    _write_requirement(2)
    accepted = _act("product_accept", project="myapp", number="2", yes=True)
    assert accepted.ok and accepted.data["waits_for_code"] and accepted.data["filed"] == []
    assert breakdown_waits_for_onboarding(number=2, step=step) in accepted.message


def test_the_breakdown_waits_for_the_box_proof_and_names_the_missing_step(
        local_started, monkeypatch, onboarding):
    from beeverforge.product import breaking

    started = []

    async def worker(*, project, number, by, asked_for):
        started.append((project, number, asked_for))
        return [{"ok": True, "ref": "#1", "detail": ""}]

    monkeypatch.setattr(catalog, "_broken_down_on_the_worker", worker)
    _hosted(local_started, monkeypatch, onboarding)
    assert _act("product_first_source", project="myapp", repo_path="myapp", create=True, yes=True,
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
        json={"params": {"project": "myapp", "repo_path": "myapp", "create": True, "yes": True,
                         "language": "Python", "framework": "FastAPI",
                         "build": "pip install -e ."}})

    assert r.status_code == 200, r.text
    assert r.json()["ok"] and r.json()["data"]["created"], r.text


def test_the_command_line_creates_through_the_same_row(local_started, monkeypatch, onboarding):
    _hosted(local_started, monkeypatch, onboarding)
    from typer.testing import CliRunner

    from beeverforge.cli import app as cli

    out = CliRunner().invoke(cli, [
        "product", "first-source", "myapp", "myapp", "--create", "--yes",
        "--language", "Python", "--framework", "FastAPI", "--build", "pip install -e ."])

    assert out.exit_code == 0, out.output
    assert "created" in out.output.lower() and "FastAPI" in out.output, out.output
    assert _registry(local_started)["myapp"]["repo_path"] == "https://github.com/acme/myapp.git"


# ── a repeat without the yes, and what a hosted repository is missing ──────────────────────────

def test_a_repeat_without_the_yes_starts_no_onboarding(local_started, monkeypatch, onboarding):
    where = local_started / "new-code"
    asked = dict(project="myapp", repo_path=str(where), create=True, language="Python",
                 framework="FastAPI", build="pip install -e .")
    assert _act("product_first_source", yes=True, **asked).ok
    onboarding.clear()

    out = _act("product_first_source", **asked)

    assert onboarding == [], "onboarding ran without the person's yes"
    assert not out.ok and out.data["needs"] == "yes" and out.data["found"] is True, out.message
    assert out.data["step"] == "manifest"

    from beeverforge.box_prove import Proof, save

    save(Proof(project="myapp", image="img:1", ok=True, findings=[]))
    proven = _act("product_first_source", **asked)
    assert proven.ok and proven.data["found"] is True and onboarding == [], proven.message


def test_a_template_is_not_said_to_be_applied_to_a_repository_found_there(
        local_started, monkeypatch, onboarding):
    _hosted(local_started, monkeypatch, onboarding, existing=True)

    out = _act("product_first_source", project="myapp", repo_path="myapp", create=True, yes=True,
               template="acme/starter", language="Python", framework="FastAPI",
               build="pip install -e .")

    assert out.ok, out.message
    assert "acme/starter was NOT applied" in out.message, out.message


def test_a_hosted_repository_with_no_manifest_is_missing_its_manifest(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from beeverforge import factory, namespace
    from beeverforge.product.before_code import onboarding_missing_step

    project = SimpleNamespace(name="myapp", repo_path="https://github.com/acme/myapp.git",
                              manifest_path=".beeverforge/project.yaml",
                              product=SimpleNamespace(awaiting_box_proof=True))
    monkeypatch.setattr(factory, "resolve_repo_path", lambda p: tmp_path)
    assert onboarding_missing_step(project) == "manifest"

    manifest = namespace.resolve(tmp_path, project.manifest_path, project="myapp")
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text("version: 1\n")
    assert onboarding_missing_step(project) == "box proof"

    def unfetched(p):
        raise RuntimeError("it could not be fetched")

    monkeypatch.setattr(factory, "resolve_repo_path", unfetched)
    assert onboarding_missing_step(project) == "box proof"


def test_the_breakdowns_door_looks_for_the_manifest_off_the_event_loop(monkeypatch):
    """On a hosted repository the look may fetch the code, which would hold every other request."""
    import asyncio
    import threading
    from types import SimpleNamespace

    from beeverforge.product import before_code, breaking

    looked: list[int] = []

    def look(project):
        looked.append(threading.get_ident())
        return "manifest"

    monkeypatch.setattr(before_code, "onboarding_missing_step", look)
    project = SimpleNamespace(name="myapp", repo_path="https://github.com/acme/myapp.git")

    async def ask():
        return threading.get_ident(), await breaking.start(project, 1, actor="ana", asked_for=True)

    loop, how = asyncio.run(ask())
    assert how == breaking.WAITS and looked and loop not in looked


@pytest.mark.parametrize("yes", [True, False])
def test_a_refusal_the_first_source_would_make_is_made_before_anything_is_created(
        local_started, monkeypatch, onboarding, yes):
    """A context that lists other sources refuses the first source: nothing is made first."""
    forge = _hosted(local_started, monkeypatch, onboarding)
    declared = yaml.safe_load(_git("--git-dir", str(_context_bare()), "show",
                                   "main:.beeverforge/product.yaml").stdout)
    _write_context_document(".beeverforge/product.yaml",
                            yaml.safe_dump({**declared, "sources": ["acme/other-web"]}))

    out = _act("product_first_source", project="myapp", repo_path="myapp", create=True, yes=yes,
               language="Python", framework="FastAPI", build="pip install -e .")

    assert out.code == base.CONFLICT and "already lists 'acme/other-web'" in out.message, out
    assert forge.calls == []
