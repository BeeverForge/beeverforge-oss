"""Every host git call the platform makes with its own forge credential asks no credential helper
of the operator's, module by module (#744).

THE GAP THIS CLOSES. The repo cache and the two boxes were covered first
(`test_744_a_platform_credential_never_asks_the_operators_helper.py`). Fourteen other modules clone,
fetch, probe or push with the deployment's token in the URL, or push to an `origin` cloned from
one: the product role's writes, the knowledge pipeline, the onboarding, the tech-lead's checkouts,
the boxed job, the preview's probes and the context declaration. Each ran with the person's system
and user config in effect, so a helper there (macOS's `osxkeychain`) was asked to `store` the token
after a call that authenticated, or to `erase` it after one that did not.

HOW IT IS MEASURED. The recording helper of the first file sits in a temp global config. Each test
drives the module's own entry point against a loopback https forge:

- `served` is `git http-backend` behind Basic auth: 401 until a credential is shown, then the real
  smart-HTTP protocol over a bare repository from the bed. A clone, a fetch, a probe and a push
  each authenticate, so on the base git asks the helper to `store` the token after every one.
- `forge` answers 401 to everything, for an entry point whose later steps need more than a forge,
  so git asks the helper to `erase` the refused credential.

Either way, with the helper list cleared the record stays empty. One test per module, at least, and
every test names the module it drives.
"""

from __future__ import annotations

import http.server
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests import test_744_a_platform_credential_never_asks_the_operators_helper as first
from tests import the_git_bed

git_bed = the_git_bed.git_bed
helper = first.helper
forge = first.forge

SECRET = first.SECRET


def _asked(record: Path) -> list[str]:
    return first._asked(record)


# ── the forge that takes a credential ───────────────────────────────────────────────────────────

def _body(handler: http.server.BaseHTTPRequestHandler) -> bytes:
    """The request's body, sent with a length or in chunks."""
    if handler.headers.get("Transfer-Encoding", "").lower() != "chunked":
        return handler.rfile.read(int(handler.headers.get("Content-Length") or 0))
    out = b""
    while True:
        size = int(handler.rfile.readline().split(b";")[0].strip() or b"0", 16)
        if not size:
            handler.rfile.readline()
            return out
        out += handler.rfile.read(size)
        handler.rfile.readline()


def _backend(root: Path):
    """A handler serving the bare repositories under `root` through `git http-backend`, once a
    credential is shown."""

    class _Backend(first._Refuses):
        def _serve(self) -> None:
            if not self.headers.get("Authorization"):
                self._no()
                return
            path, _, query = self.path.partition("?")
            body = _body(self)
            env = {**os.environ, "GIT_PROJECT_ROOT": str(root), "GIT_HTTP_EXPORT_ALL": "1",
                   "PATH_INFO": path, "QUERY_STRING": query, "REQUEST_METHOD": self.command,
                   "CONTENT_TYPE": self.headers.get("Content-Type", ""),
                   "CONTENT_LENGTH": str(len(body)), "REMOTE_USER": "x-access-token",
                   "REMOTE_ADDR": "127.0.0.1",
                   "HTTP_CONTENT_ENCODING": self.headers.get("Content-Encoding", ""),
                   "GIT_PROTOCOL": self.headers.get("Git-Protocol", "")}
            done = subprocess.run(["git", "http-backend"], input=body, capture_output=True,
                                  env=env, check=False)
            head, _, payload = done.stdout.partition(b"\r\n\r\n")
            headers = [line.split(":", 1) for line in head.decode().splitlines() if ":" in line]
            status = next((v.strip() for k, v in headers if k.lower() == "status"), "200 OK")
            self.send_response(int(status.split()[0]))
            for k, v in headers:
                if k.lower() not in ("status", "content-length"):
                    self.send_header(k, v.strip())
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        do_GET = do_POST = _serve

    return _Backend


@pytest.fixture
def served(tmp_path, monkeypatch, git_bed):
    """A loopback https forge serving the bed's hosted door (`main` and the card's branch) at
    `/forge.git` to a credentialed request; yields its credentialed URL."""
    door = the_git_bed.a_hosted_door(git_bed, tmp_path / "door")
    for port in first._serve(_backend(door), tmp_path, monkeypatch):
        yield f"https://x-access-token:{SECRET}@127.0.0.1:{port}/forge.git"


def _main_of(url: str, tmp_path: Path) -> str:
    """The forge's `main`, read with no helper (so the record is left alone)."""
    done = subprocess.run(["git", "-c", "credential.helper=", "ls-remote", "--", url,
                           "refs/heads/main"], capture_output=True, text=True, check=True,
                          cwd=tmp_path, env=first.untraced())
    return done.stdout.split()[0]


def test_a_modules_own_environment_is_kept_beside_the_cleared_helper(monkeypatch):
    """A module that builds its own environment (the knowledge pipeline, the preview) hands it to
    `signed`: its entries stay, the count is read from it, and the helper lands after them."""
    from beeverforge import gitcredential

    monkeypatch.delenv("GIT_CONFIG_COUNT", raising=False)
    own = {"PATH": os.environ.get("PATH", ""), "GIT_TERMINAL_PROMPT": "0",
           "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "beeverforge.probe",
           "GIT_CONFIG_VALUE_0": "kept"}

    argv, env = gitcredential.signed(
        ["git", "ls-remote", "--", f"https://x-access-token:{SECRET}@127.0.0.1:1/o/r.git"], own)

    assert argv == ["git", "ls-remote", "--", "https://127.0.0.1:1/o/r.git"]
    assert {k: env[k] for k in own if k != "GIT_CONFIG_COUNT"} == {
        k: v for k, v in own.items() if k != "GIT_CONFIG_COUNT"}
    assert (env["GIT_CONFIG_KEY_1"], env["GIT_CONFIG_VALUE_1"]) == ("credential.helper", "")
    assert gitcredential.signed(["git", "fetch", "--", "/srv/forge/o/r.git"], own) == (
        ["git", "fetch", "--", "/srv/forge/o/r.git"], own)


def test_the_served_forge_does_make_git_ask_the_helper_to_store_the_token(helper, served,
                                                                           tmp_path):
    """The measure works: a credentialed clone with the person's config in effect stores the
    token, so an empty record below is the cleared list and not a forge that asks for nothing."""
    subprocess.run(["git", "clone", "-q", "--", served, str(tmp_path / "c")], check=True,
                   capture_output=True, env=first.untraced())
    assert "store" in _asked(helper)


# ── product/authoring.py ────────────────────────────────────────────────────────────────────────

def test_the_product_roles_direct_write_never_asks_the_operators_helper(helper, served,
                                                                         tmp_path):
    """`record_distillate`: its clone and its push to the docs branch."""
    from beeverforge.product.authoring import record_distillate

    was = _main_of(served, tmp_path)
    done = record_distillate(docs_repo="o/docs", clone_url=served, path="conversations/a.md",
                             text="a distillate\n", after="")

    assert done.ok, done.detail
    assert _main_of(served, tmp_path) != was
    assert _asked(helper) == []


# ── product/capabilities.py ─────────────────────────────────────────────────────────────────────

def test_a_capabilitys_confirmation_never_asks_the_operators_helper(helper, served, tmp_path):
    """`confirm_in_repository`: its clone and its push to the docs branch."""
    from beeverforge.knowledge.flows import Flow
    from beeverforge.product.capabilities import confirm_in_repository

    done = confirm_in_repository(docs_repo="o/docs", clone_url=served, slug="checkout",
                                 flow=Flow(slug="checkout", title="Checkout"),
                                 confirmed_by="ines", today="2026-12-01", language="en")

    assert done.ok, done.detail
    assert _asked(helper) == []


# ── product/importing.py ────────────────────────────────────────────────────────────────────────

class _Forge:
    """The forge port as these writes ask it: nothing proposed, nothing open."""

    def list_branches(self, repo="", *, prefix=""):
        return []

    def pr_for_head(self, head, *, repo=""):
        return ""

    def open_pr(self, *, head, base, title, body, repo=""):
        return f"https://forge.invalid/{repo}/pull/1"


def test_an_imports_clone_never_asks_the_operators_helper(helper, served):
    """`land_import`: its clone of the base, which here has nothing new to land."""
    from beeverforge.product.importing import Brought, land_import

    done = land_import(docs_repo="o/docs", clone_url=served, forge=_Forge(),
                       brought=Brought(name="folder", digest="d744"), language="en",
                       today="2026-12-01")

    assert done.ok and done.existed, done.detail
    assert _asked(helper) == []


# ── product/onboard.py ──────────────────────────────────────────────────────────────────────────

def test_the_context_reachability_probe_never_asks_the_operators_helper(helper, served,
                                                                        monkeypatch):
    """`context_reachability`: its `ls-remote` with each credential that will try."""
    from beeverforge.product import onboard

    monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for",
                        lambda project, repo, token=None: served)
    monkeypatch.setattr(onboard, "_context_token", lambda project: "t")

    assert onboard.context_reachability(SimpleNamespace(name="p"), "o/docs") == (True, "")
    assert _asked(helper) == []


def test_seeding_a_context_repository_never_asks_the_operators_helper(helper, served,
                                                                      monkeypatch, tmp_path):
    """`seed_context_repository`: its clone, and its push to the `origin` that clone wrote down,
    which carries the same credential."""
    from beeverforge.product import onboard

    class _Creating:
        def create_repository(self, *, name, private=True, description=""):
            return f"o/{name}", False

        def clone_url(self, name):
            return served

    monkeypatch.setattr("beeverforge.adapters.forge.registry.build_forge",
                        lambda project: _Creating())
    was = _main_of(served, tmp_path)

    created, where = onboard.seed_context_repository(SimpleNamespace(name="p"), "docs",
                                                     sources=["o/api"])

    assert where == served
    assert _main_of(served, tmp_path) != was
    assert _asked(helper) == []


# ── product/before_code.py ──────────────────────────────────────────────────────────────────────

def test_listing_a_source_in_the_context_never_asks_the_operators_helper(helper, forge,
                                                                         monkeypatch, tmp_path):
    """`_list_in_context`: its clone of the context repository, which the forge refuses."""
    from beeverforge.product import before_code, onboard

    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "journal"))
    monkeypatch.setattr(onboard, "context_clone_url",
                        lambda project, repo: first._credentialed(forge))
    project = SimpleNamespace(name="p", language="en",
                              product=SimpleNamespace(docs_repo="o/docs"))

    with pytest.raises(before_code.Refused, match="could not be read"):
        before_code._list_in_context(project, project, "o/api")
    assert _asked(helper) == []


def test_listing_a_source_in_a_context_that_takes_the_credential_never_asks_the_helper(
        helper, served, monkeypatch, tmp_path):
    """`_list_in_context` on its success path: the clone, and the push of the listing to the
    `origin` that clone wrote down, both authenticated, so on the base git asks the helper to
    `store` the token after each."""
    from beeverforge.product import before_code, onboard

    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "journal"))
    monkeypatch.setattr(onboard, "context_clone_url", lambda project, repo: served)
    project = SimpleNamespace(name="p", language="en",
                              product=SimpleNamespace(docs_repo="o/docs"))
    was = _main_of(served, tmp_path)

    assert before_code._list_in_context(project, project, "o/api") is True
    assert _main_of(served, tmp_path) != was
    assert _asked(helper) == []


# ── knowledge/pipeline.py ───────────────────────────────────────────────────────────────────────

def test_the_knowledge_pipelines_fetch_never_asks_the_operators_helper(helper, served):
    """`fetch_bundle`: its clone of the context repository, read (and holding no bundle yet)."""
    from beeverforge.knowledge import pipeline

    fetched = pipeline.fetch_bundle(served, subpath=pipeline.okf_subpath("o/api"))

    assert fetched == pipeline.Fetched(None)
    assert _asked(helper) == []


def test_the_knowledge_pipelines_publish_never_asks_the_operators_helper(helper, served,
                                                                         tmp_path):
    """`_publish_dir`: its clone, and its push to the `origin` that clone wrote down."""
    from beeverforge.knowledge import pipeline

    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / "index.md").write_text("# the module map\n")

    said = pipeline._publish_dir(bundle, served, subpath=pipeline.okf_subpath("o/api"),
                                 message="the module map", what="module map",
                                 author=("bot", "bot@beeverforge.invalid"))

    assert said == pipeline.PUBLISHED
    assert _asked(helper) == []


# ── onboarding/onboard.py ───────────────────────────────────────────────────────────────────────

def test_the_context_onboardings_clone_never_asks_the_operators_helper(helper, forge,
                                                                       monkeypatch):
    """`onboard_product_context`: its clone of the declared context repository."""
    from beeverforge.onboarding import onboard as ob
    from beeverforge.product import onboard

    monkeypatch.setattr(onboard, "context_clone_url",
                        lambda project, repo: first._credentialed(forge))
    project = SimpleNamespace(name="p", product=SimpleNamespace(docs_repo="o/docs"))

    out = ob.onboard_product_context(project, sources=["o/api"])

    assert out.detail.startswith("could not clone o/docs"), out.detail
    assert _asked(helper) == []


# ── onboarding/propose_manifest.py ──────────────────────────────────────────────────────────────

def test_a_manifests_proposal_never_asks_the_operators_helper(helper, served):
    """`clone_for_proposal` and `propose`: the clone, and the push of the proposal branch."""
    import shutil

    from beeverforge.onboarding import propose_manifest

    checkout, why = propose_manifest.clone_for_proposal(clone_url=served, base="main")
    assert checkout is not None, why
    try:
        (checkout / ".beeverforge.yaml").write_text("setup: []\n")
        done = propose_manifest.propose(checkout=checkout, manifest_path=".beeverforge.yaml",
                                        repo="o/r", clone_url=served, base="main",
                                        forge=_Forge(), project_name="p")
    finally:
        shutil.rmtree(checkout, ignore_errors=True)

    assert done.ok, done.detail
    assert _asked(helper) == []


# ── techlead/conversation.py and techlead/diagnosis.py ─────────────────────────────────────────

@pytest.fixture
def addressed(served, monkeypatch):
    """The forge registry hands out the served forge's credentialed URL for any repository."""
    monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for",
                        lambda project, repo, token=None: served)
    monkeypatch.setattr("beeverforge.credentials.forge_token_for", lambda project: "t")
    return served


def _a_project() -> object:
    from beeverforge.contracts.project import Project, ProviderRef

    return Project(name="p", repo_path="https://forge.invalid/o/r.git",
                   tracker=ProviderRef(kind="github", repo="o/r"),
                   forge=ProviderRef(kind="github", repo="o/r"))


def test_the_tech_leads_conversation_checkout_never_asks_the_operators_helper(helper,
                                                                              addressed):
    """`conversation.clone_repo`: its clone of the project's repository."""
    import shutil

    from beeverforge.techlead import conversation

    tmp, cloned = conversation.clone_repo(_a_project())
    shutil.rmtree(tmp, ignore_errors=True)

    assert cloned
    assert _asked(helper) == []


def test_the_tech_leads_diagnosis_checkout_never_asks_the_operators_helper(helper, addressed):
    """`diagnosis._checkout`: its clone of the project's repository."""
    import shutil

    from beeverforge.techlead import diagnosis

    tmp, cloned = diagnosis._checkout(_a_project(), "main")
    shutil.rmtree(tmp, ignore_errors=True)

    assert cloned
    assert _asked(helper) == []


# ── runtime/boxed_job.py ────────────────────────────────────────────────────────────────────────

def test_the_boxed_jobs_clone_never_asks_the_operators_helper(helper, served, monkeypatch,
                                                              tmp_path):
    """`boxed_job._clone`: its clone of the job's repository."""
    from beeverforge import gitcredential
    from beeverforge.runtime import boxed_job

    monkeypatch.setattr(boxed_job, "clone_url", lambda cfg, token: (
        served if token else gitcredential.plain(served)))
    cfg = boxed_job.BoxConfig(project="p", issue="1", repo="o/r")

    boxed_job._clone(cfg, tmp_path / "job", token="t")

    assert (tmp_path / "job" / "README.md").exists()
    assert _asked(helper) == []


# ── preview/demand.py ───────────────────────────────────────────────────────────────────────────

def test_the_previews_head_probe_never_asks_the_operators_helper(helper, served, tmp_path):
    """`demand.ls_remote`: the probe of a pushed branch's head."""
    from beeverforge.preview import demand

    assert demand.ls_remote(served, "main") == _main_of(served, tmp_path)
    assert _asked(helper) == []


# ── adapters/preview/compose.py ─────────────────────────────────────────────────────────────────

def test_the_previews_checkout_never_asks_the_operators_helper(helper, served, tmp_path):
    """`compose._checkout`: the clone of a source's base, and the fetch of its change."""
    from beeverforge.adapters.preview import compose

    source = compose.TreeSource(repo="o/r", dir="r", source=served, base_branch="main",
                                branch=the_git_bed.CARD_BRANCH)
    out: dict = {}
    workdir = tmp_path / "work"
    for sub in ("base", "change"):
        (workdir / sub).mkdir(parents=True)

    compose._checkout([source], out, workdir=str(workdir), fetch={"o/r": served})

    assert "r" in out
    assert _asked(helper) == []


# ── actions/catalog.py ──────────────────────────────────────────────────────────────────────────

def test_the_declaration_steps_clone_never_asks_the_operators_helper(helper, forge, monkeypatch,
                                                                     tmp_path):
    """`catalog._the_declaration_step`: its clone of the context repository."""
    from beeverforge.actions import catalog
    from beeverforge.product import onboard

    monkeypatch.setattr(onboard, "context_clone_url",
                        lambda project, repo: first._credentialed(forge))

    step = catalog._the_declaration_step(SimpleNamespace(name="p"), "o/docs", tmp_path / "ctx",
                                         sources=[], write=True, made_now=False, shown={},
                                         withhold=[])

    assert step["state"] == "failed", step
    assert _asked(helper) == []
