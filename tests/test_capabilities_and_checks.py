"""Capabilities across sources, turn-time concept checks, blind spots, the gap signal and the
traceability chain (#268 slice 3; ADR-0052 D19–D23).

THE BED IS THE MICROSERVICE FIXTURE OF THE BATTERY (`tests/fixtures/evaluation/quayside/`): a
context repository and four service repositories, made real git repositories here and served over
`file://`. The context repository carries what the platform's own writers published for them —
three per-source bundles (the platform service has none: the blind spot), the system map
(`.okf/system/`) and the flows the pipeline observed across them (`.okf/flows/`). The loader, the
module, the workspace, the caches, the checks and git are real; the model is a stub harness that
does what the prompt tells it, through the sandbox's `run`, at the paths the prompt names. So "the
role is handed what spans three services" is measured the way the role would read it.

What is pinned, in the acceptance's order:

  1. a question whose answer spans three services is handed, in the prompt and the files, the
     flow that spans them — its concept cites the code of all three, and the role opens each;
  2. a cited concept whose code moved is named stale — in the prompt, in the reading, in the answer;
  3. code no concept covers, read by a turn, raises exactly one `no-concept` request to the
     knowledge pipeline — never twice, never for what a concept or an exemption covers, never for a
     path outside `sources:` — and the pipeline, at its own entry, records it; the role writes no
     bundle;
  4. "is requirement N in production, and in which version?" is answered from the chain, and so are
     "what code serves this capability?" and "what does a change to this part touch?";
  5. a capability is never curated truth before a person of the product confirms it, and a link of
     a confirmed one that no longer holds is reported.

Then the pieces alone: the check never reads outside the tree it names, the flows are what the
pipeline observes of the fixture, the blind spots are bounded and said.
"""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.contracts import AgentRunResult
from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.knowledge import requests as asked
from beeverforge.product.module import ProductModule
from tests import the_git_bed
from tests.the_git_bed import a_served_tree

FIXTURE = Path(__file__).parent / "fixtures" / "evaluation" / "quayside"
REPOS = ("quayside-orders", "quayside-billing", "quayside-freight", "quayside-platform")
#: The three services REQ-0001 crosses, and the line of each that its part of the flow is.
THREE = {"quayside-orders": ("orders/placing.py", "def place(order: Order, quote, publish)"),
         "quayside-billing": ("billing/invoicing.py", "def on_order_placed(event: dict"),
         "quayside-freight": ("freight/quote.py", "def quote(origin_port: str")}
FLOW = "0001-an-order-is-invoiced-the-moment-it-is-placed"
FLOW_FILE = "concepts/flow/an-order-is-invoiced-the-moment-it-is-placed.md"


#: The worker's repository bed (`tests/the_git_bed.py`), this module's fixture as well.
git_bed = the_git_bed.git_bed

@pytest.fixture(autouse=True)
def _the_prompt_that_pastes(monkeypatch):
    """These guards read the sections the answer's prompt PASTES (the board, the capabilities, the
    flows, the chain). The lean prompt (lot 6, slice 2) sends the model to files instead, which
    `test_the_po_turn_is_lean_and_cached.py` holds, so the arm they were written against is the one
    `BEEVERFORGE_PRODUCT_LEAN=off` keeps."""
    monkeypatch.setenv("BEEVERFORGE_PRODUCT_LEAN", "off")


# ── the bed ─────────────────────────────────────────────────────────────────────────────────────

def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                          check=True, env={**os.environ, "GIT_NO_LAZY_FETCH": "1"})
    return done.stdout


def _commit(repo: Path, message: str) -> None:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", message)


class _Checkouts:
    """The loader's cache, answering the context repository's key with the fixture's own."""

    def __init__(self, context: Path) -> None:
        from beeverforge.runtime.repo_cache import RepoCache

        self._cache, self._context = RepoCache(), context

    def sync(self, project: str, clone_url: str, base_branch: str = ""):
        from beeverforge.product.loader import DOCS_CACHE_SUFFIX

        url = str(self._context) if project.endswith(DOCS_CACHE_SUFFIX) else clone_url
        return self._cache.sync(project, url, base_branch)


@dataclass
class Bed:
    tmp: Path
    repos: dict[str, Path]
    context: Path
    project: Project

    def module(self, agent=None) -> ProductModule:
        from beeverforge.product.loader import load_product_context

        ctx = load_product_context(self.project, cache=_Checkouts(self.context))
        return ProductModule(self.project, context=ctx, agent=agent)

    def inbox(self) -> Path:
        return asked.inbox_for(self.project)

    def requests(self) -> list[dict]:
        path = self.inbox()
        if not path.is_file():
            return []
        return list(json.loads(path.read_text(encoding="utf-8"))["requests"].values())


@pytest.fixture()
def bed(tmp_path, monkeypatch, git_bed) -> Bed:
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "null")
    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    # the read model is #267's, and reads the engine; the tests that walk the chain hand one in
    monkeypatch.setattr("beeverforge.product.module._the_read_model", lambda module, root: {})
    made = tmp_path / "repositories"
    repos = {name: a_served_tree(git_bed, FIXTURE / "sources" / name, made / name)
             for name in REPOS}
    context = a_served_tree(git_bed, FIXTURE / "context", made / "quayside-context")
    # a person's confirmation is pushed to it, as to a forge
    _git(context, "config", "receive.denyCurrentBranch", "updateInstead")
    urls = {**{name: f"file://{path}" for name, path in repos.items()},
            "quayside-context": f"file://{context}"}

    def clone_url(self, repo):
        return urls.get(repo, f"file://{tmp_path}/nowhere/{repo}")

    monkeypatch.setattr(ProductModule, "_clone_url", clone_url)
    local = {"kind": "local", "repo": "quayside-orders", "options": {}}
    project = Project(name="quayside", repo_path=str(repos["quayside-orders"]),
                      tracker=ProviderRef(**local), forge=ProviderRef(**local),
                      ci=ProviderRef(kind="none", repo="quayside-orders", options={}),
                      product=ProductConfig(docs_repo="quayside-context", admins=["ines"]))
    return Bed(tmp=tmp_path, repos=repos, context=context, project=project)


class _Recording:
    """A harness that records the prompt and answers `answer`."""

    name = "recording"

    def __init__(self, answer: str = "ok") -> None:
        self.prompts: list[str] = []
        self.answer = answer

    def ask(self, *, sandbox, workspace, prompt, phase="ask"):
        self.prompts.append(prompt)
        return AgentRunResult(ok=True, summary=self.answer)


# ── 1. the question that spans three services ──────────────────────────────────────────────────


def test_the_flow_concept_is_checked_source_by_source_against_the_repository_each_names(bed):
    """The flow's sources lie in three repositories; checked against one, two of them would read
    as missing. Checked across, every one is fresh — and a source whose repository is not mounted
    is unverifiable, never looked for elsewhere."""
    from beeverforge.knowledge.check import FRESH, UNVERIFIABLE, check_across

    flows = FIXTURE / "context" / ".okf" / "flows"
    trees = {repo: FIXTURE / "sources" / repo for repo in THREE}
    [flow] = check_across(flows, trees).concepts
    assert flow.verdict == FRESH and len(flow.sources) == 3

    del trees["quayside-billing"]
    [flow] = check_across(flows, trees).concepts
    assert flow.verdict == UNVERIFIABLE
    [billing] = [s for s in flow.sources if s.path == "billing/invoicing.py"]
    assert billing.verdict == UNVERIFIABLE and "`quayside-billing` is not mounted" in billing.detail


# ── 3. the gap signal ───────────────────────────────────────────────────────────────────────────


def test_a_path_the_stream_reader_may_have_cut_is_not_read_as_a_file():
    from beeverforge.product.module import _opened_in_stream

    def stream(target: str) -> str:
        return json.dumps({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "Read", "input": {"file_path": target}}]}})

    assert _opened_in_stream("claude_code", stream("src/a/x.py")) == ["src/a/x.py"]
    assert _opened_in_stream("claude_code", stream("/" + "d" * 240 + "/x.py")) == []
    assert _opened_in_stream("unknown-harness", stream("src/a/x.py")) == []
    # a shell command is not a read the stream can vouch for — the reply's evidence names it
    shell = json.dumps({"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "Bash", "input": {"command": "src/a/x.py"}}]}})
    assert _opened_in_stream("claude_code", shell) == []


def test_the_pipeline_takes_the_request_at_its_own_entry_and_records_it(tmp_path, monkeypatch):
    """THE PIPELINE'S HALF: the knowledge refresh — after a merge, on the schedule — takes what was
    asked about its repository, merges it into the manifest it publishes as a `no-concept` gap, and
    marks it taken; the round after publishes nothing for it."""
    from beeverforge.knowledge.okf import OKF_MANIFEST_FILE, parse_manifest
    from beeverforge.runtime.temporal.io import KnowledgeRefreshInput
    from tests.test_knowledge_pipeline import (
        _SUBPATH,
        _client_repo,
        _context_repo,
        _patch_activity,
        _word,
    )
    from tests.test_knowledge_pipeline import _git as git
    from tests.test_the_merge_re_authors_what_it_invalidated import _seed_concepts

    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    remote, work = _client_repo(tmp_path)
    context = _context_repo(tmp_path, with_docs=True)
    acts = _patch_activity(monkeypatch, tmp_path, remote, context)
    inp = KnowledgeRefreshInput(project="p", issue="1")
    assert _word(acts._do_refresh_knowledge(inp)) == "published"
    _seed_concepts(context, work, tmp_path)
    acts._do_refresh_knowledge(inp)                      # the inventory joins the seeded bundle
    assert acts._do_refresh_knowledge(inp) == "unchanged"

    project = acts.ProjectRegistry().get("p")
    inbox = asked.inbox_for(project)
    assert asked.request(inbox, repo="owner/repo", path="core/__init__.py", at="2026-09-24T10")
    assert not asked.request(inbox, repo="owner/repo", path="core/__init__.py", at="2026-09-24T11")

    assert acts._do_refresh_knowledge(inp) == "published"
    manifest = parse_manifest(git(context, "show", f"main:{_SUBPATH}/{OKF_MANIFEST_FILE}"))
    gaps = [(g.kind, g.path) for g in manifest.gaps if g.kind == "no-concept"]
    assert gaps == [("no-concept", "core/__init__.py")]
    assert asked.pending(inbox, "owner/repo") == []
    assert acts._do_refresh_knowledge(inp) == "unchanged"


def test_a_request_about_a_file_described_since_is_not_recorded(tmp_path):
    """Asked on Monday, described on Tuesday: the pipeline records nothing for it, and a request
    already in the manifest is the same gap — merged by key, answered stays answered."""
    from beeverforge.knowledge.contracts import Concept, ConceptSource, OkfManifest
    from beeverforge.knowledge.gaps import record_in_bundle
    from beeverforge.knowledge.okf import read_manifest, write_okf

    bundle = tmp_path / "bundle"
    write_okf(bundle, manifest=OkfManifest(), concepts=[
        Concept(type="policy", title="Rules", sources=[ConceptSource(path="core/rules.py")])])
    described, open_ = asked.gap_for("core/rules.py"), asked.gap_for("core/other.py")

    assert record_in_bundle(bundle, [described, open_, open_]) == [open_]
    assert [g.path for g in read_manifest(bundle).gaps] == ["core/other.py"]
    assert record_in_bundle(bundle, [open_]) == []


# ── 4. the chain ────────────────────────────────────────────────────────────────────────────────

def _model(*, job: dict | None, tag: str | None = "req-12", card_state: str = "closed",
           cites: int = 1):
    """A read model of the product holding REQ-0001, the card that executes it and its job."""
    from beeverforge.product.model import ProductModel

    member = "quayside-orders"
    card = {"ref": "12", "title": "Invoice the order when it is placed", "state": card_state,
            "state_reason": "completed" if card_state == "closed" else "",
            "body": f"## Objective\n\nInvoice it.\n\n## Source\n\nREQ-{cites:04d} — the promise.\n"}
    return ProductModel(
        key="repo:quayside-context", members=[member],
        now={member: {"jobs": [], "pulls": {}, "loops": []}},
        history={member: {"board": {"cards": [card]},
                          "finished": [job] if job else [],
                          "release": None if tag is None else {"latest_tag": tag}}},
        meaning={member: {"cards": {"12": card}}},
        requirements=[{"number": 1, "title": "An order is invoiced the moment it is placed",
                       "status": "accepted", "superseded_by": None,
                       "affects": ["quayside-orders`, `quayside-billing`, `quayside-freight"],
                       "path": "requirements/0001-an-order-is-invoiced-when-placed.md",
                       "asked_by": "ines"}])


_DONE = {"issue": "12", "state": "done", "status": "closed", "close_time": "2026-09-20T10:00",
         "action": {"pr_url": "https://forge.example/quayside-orders/pull/31"}}


def _chain(model, sight=None):
    from beeverforge.product import chain

    return chain.Chain(model=model, sight=sight, declared=list(REPOS))


def test_is_requirement_n_in_production_is_answered_from_the_chain():
    """THE ACCEPTANCE: REQ-0001 → card 12, whose `## Source` cites it → its job, `done` — released
    to production and verified — → the release tag the client-approved release of card 12 is
    tagged with. In production, in `req-12`, and each link said."""
    from beeverforge.product.chain import IN_PRODUCTION

    trace = _chain(_model(job=_DONE)).requirement(1)
    assert trace.verdict == IN_PRODUCTION and trace.version == "req-12"
    assert "quayside-orders#12's job ended `done` at 2026-09-20T10:00" in trace.because
    assert [(s.member, s.ref) for s in trace.steps] == [("quayside-orders", "12")]


@pytest.mark.parametrize("job, tag, verdict, version, said", [
    (_DONE, "v1.4.0", "in production", "",
     "the newest release tag of quayside-orders is `v1.4.0` (the tag of this release is not on "
     "record)"),
    ({**_DONE, "state": "merged", "deploy": "deployed"}, "v1.4.0", "in production", "",
     "the deploy watch saw it deployed"),
    ({**_DONE, "state": "merged", "deploy": "deploy_failed"}, "v1.4.0",
     "merged, not seen in production", "", "the deploy watch says deploy_failed"),
    (None, "v1.4.0", "on the board, not built", "", "closed as completed — the board's word, not "
                                                    "a release"),
])
def test_each_verdict_names_the_link_it_rests_on_and_a_version_only_when_recorded(
        job, tag, verdict, version, said):
    trace = _chain(_model(job=job, tag=tag)).requirement(1)
    assert (trace.verdict, trace.version) == (verdict, version)
    assert said in trace.because


def test_a_requirement_no_card_executes_is_said_and_an_unread_model_is_unknown():
    from beeverforge.product.chain import NO_CARD, UNREAD

    assert _chain(_model(job=_DONE, cites=7)).requirement(1).verdict == NO_CARD
    assert _chain(None).requirement(1) is None
    text = _chain(None).render()
    assert "The product's read model could not be built for this message" in text
    assert UNREAD == "unknown — the board or the jobs could not be read"


def test_what_code_serves_a_capability_and_what_a_change_touches(bed):
    """The other two questions: the code that serves the flow of REQ-0001 is in all three
    services; a change to the freight calculation touches the freight service and the orders
    service that calls it, and REQ-0001."""
    module = bed.module(agent=_Recording())
    module._workspace()
    serving = _chain(_model(job=_DONE), module.sight()).serving(FLOW)

    assert serving["confirmed"] is False
    assert serving["components"] == ["billing — code in `quayside-billing` `.`",
                                     "freight — code in `quayside-freight` `.`",
                                     "orders — code in `quayside-orders` `.`"]
    assert {c.split("`")[1] for c in serving["code"]} == set(THREE)
    touched = _chain(_model(job=_DONE), module.sight()).touched_by("The freight calculation")
    assert touched["components"] == ["freight"]
    assert touched["called_by"] == ["orders (grpc, env FREIGHT_ADDR)"]
    assert touched["requirements"] == [1]
    billing = _chain(_model(job=_DONE), module.sight()).touched_by("billing")
    assert (billing["called_by"], billing["hears_from"]) == (
        [], ["orders (event, channel order.placed)"])


# ── 5. a capability is curated only once a person confirms it ──────────────────────────────────


def test_confirmed_with_nobody_beside_it_is_not_a_confirmation(bed):
    """A file that says `confirmed` and records nobody, or no day, is read as observed — a status
    nobody can attribute is not a confirmation — and the finding is logged."""
    from beeverforge.product.capabilities import load_capabilities

    folder = bed.context / "capabilities"
    folder.mkdir()
    (folder / "checkout.md").write_text("---\ntitle: Checkout\nstatus: confirmed\n---\n\n# X\n")
    caps, findings = load_capabilities(bed.context)
    assert [(c.slug, c.status, c.curated) for c in caps] == [("checkout", "observed", False)]
    assert [f.code for f in findings] == ["unattributed"]


def test_a_person_who_may_not_act_cannot_confirm_and_nothing_is_written(bed):
    before = _git(bed.context, "rev-parse", "HEAD")
    result = bed.module().confirm_capability(FLOW, actor="somebody-else")
    assert not result.ok
    assert _git(bed.context, "rev-parse", "HEAD") == before


def test_a_person_of_the_product_confirms_and_the_capability_becomes_the_products(bed):
    """The one act: an admin of the product confirms the observed flow; the capability is written
    at the product level with who and when."""
    from beeverforge.product.capabilities import load_capabilities

    result = bed.module().confirm_capability(FLOW, actor="ines")
    assert result.ok, result.detail
    assert result.ref == f"capabilities/{FLOW}.md"
    [cap], findings = load_capabilities(bed.context)
    assert findings == [] and cap.curated
    assert (cap.confirmed_by, cap.requirements, cap.components) == (
        "ines", [1], ["billing", "freight", "orders"])
    assert {c.repo for c in cap.concepts} == set(THREE)

    again = bed.module().confirm_capability(FLOW, actor="ines")
    assert again.ok and again.existed


@pytest.mark.parametrize("slug", ["../requirements/0001-an-order-is-invoiced-when-placed",
                                  ".okf/flows/flows", "an order", ""])
def test_a_capability_is_named_never_addressed_by_a_path(bed, slug):
    """The slug is typed by a person and names the file the confirmation writes: anything that is
    not a plain name — a path that climbs into the requirements, one into `.okf/` — is refused
    before anything is read or written."""
    from beeverforge.product.capabilities import confirm_in_repository
    from beeverforge.product.voice import record_said

    before = _git(bed.context, "rev-parse", "HEAD")
    module = bed.module()
    result = module.confirm_capability(slug, actor="ines")
    # in the project's language (#513), where it was this Portuguese sentence in every one
    assert not result.ok and result.detail == record_said("not_a_capability",
                                                          language=module.project.language)
    # and the write itself, in the language its caller hands it (#538), where it was this
    # Portuguese sentence whatever the module had said
    for language in ("pt-BR", "en"):
        direct = confirm_in_repository(docs_repo="quayside-context", clone_url="file:///nowhere",
                                       slug=slug, flow=None, confirmed_by="ines",
                                       language=language)
        assert not direct.ok and direct.detail == record_said("not_a_capability",
                                                              language=language)
    assert _git(bed.context, "rev-parse", "HEAD") == before


@pytest.mark.asyncio
async def test_the_catalogue_row_confirms_only_with_a_yes(bed, monkeypatch):
    from beeverforge.actions import catalog
    from beeverforge.actions.base import Actor

    monkeypatch.setattr(catalog, "_product_module",
                        lambda _n, **_k: (bed.module(), bed.project, None))
    ines = Actor(id="ines", display="Ines", via="panel", admin=True)
    refused = await catalog._product_confirm_capability(project="quayside",
                                                        capability=FLOW, by=ines)
    assert not refused.ok and refused.code == catalog.INVALID
    assert not (bed.context / "capabilities").exists()
    done = await catalog._product_confirm_capability(project="quayside", capability=FLOW,
                                                     by=ines, yes=True)
    assert done.ok, done.message
    assert (bed.context / "capabilities" / f"{FLOW}.md").is_file()


# ── blind spots, said out loud ─────────────────────────────────────────────────────────────────


def test_the_blind_spots_are_bounded_and_the_cut_is_counted():
    from beeverforge.product.sight import MAX_LINES, _bounded

    shown, cut = _bounded([f"line {i}" for i in range(MAX_LINES + 5)])
    assert len(shown) == MAX_LINES and cut == 5
    shown, cut = _bounded(["x" * 1500, "y" * 1500, "z"])
    assert shown == ["x" * 1500] and cut == 2


# ── the pieces, alone ──────────────────────────────────────────────────────────────────────────

def test_the_check_never_reads_outside_the_tree_it_names(tmp_path):
    """A concept is a file somebody wrote into the context repository; its `path` can climb out, or
    name a link that leads out. Neither is opened: missing from this checkout, said why."""
    from beeverforge.knowledge.check import MISSING, check_concepts
    from beeverforge.knowledge.contracts import Concept, ConceptSource, OkfManifest
    from beeverforge.knowledge.okf import write_okf

    secret = tmp_path / "secret.txt"
    secret.write_text("never read")
    tree = tmp_path / "tree"
    (tree / "pkg").mkdir(parents=True)
    (tree / "pkg" / "link.py").symlink_to(secret)
    bundle = tmp_path / "bundle"
    write_okf(bundle, manifest=OkfManifest(), concepts=[
        Concept(type="policy", title="Climbs", sources=[
            ConceptSource(path="../secret.txt", fingerprint="0" * 64)]),
        Concept(type="policy", title="Links", sources=[
            ConceptSource(path="pkg/link.py", fingerprint="0" * 64)])])

    report = check_concepts(bundle, tree)
    for concept in report.concepts:
        assert concept.verdict == MISSING, concept
        assert concept.sources[0].detail == "outside this checkout — not read", concept


def test_the_flows_are_what_the_pipeline_observes_of_the_fixture(tmp_path):
    """THE FIXTURE IS THE PLATFORM'S OWN OUTPUT: the flows under the context repository are what
    `observe` derives from its requirements, its system map and its bundles — byte for byte."""
    from beeverforge.knowledge.flows import observe, write_flows
    from beeverforge.product.corpus import load_corpus
    from beeverforge.product.sight import bundles_of, read_system
    from beeverforge.product.sources import declared

    context = FIXTURE / "context"
    repos = declared(context).repos
    flows, concepts = observe(load_corpus(context / "requirements").requirements, sources=repos,
                              bundles=bundles_of(context, repos), system=read_system(context),
                              generated_at="2026-09-24T00:00:00Z")
    write_flows(flows, concepts, tmp_path / "flows")
    published = context / ".okf" / "flows"
    for path in sorted((tmp_path / "flows").rglob("*")):
        if path.is_file():
            rel = path.relative_to(tmp_path / "flows")
            assert path.read_text() == (published / rel).read_text(), rel
    [flow] = flows.flows
    assert (flow.slug, flow.sources, flow.not_linked) == (FLOW, list(THREE), [])


def test_the_system_refresh_publishes_the_flows_beside_the_map_and_converges(tmp_path,
                                                                           monkeypatch):
    """The pipeline writes the flows, never a role: the refresh that derives the system map
    observes the flows from the published bundles and requirements and publishes them at
    `.okf/flows/`, under the product's semaphore, with a commit of their own — and the round after
    publishes nothing."""
    import yaml

    from beeverforge.knowledge.flows import FLOWS_FILE
    from beeverforge.knowledge.system import refresh
    from tests.test_the_system_layer_is_published import _commits, _published
    from tests.test_the_system_layer_is_published import product as bed_of

    project, remotes, root, tmp = bed_of.__wrapped__(tmp_path, monkeypatch)
    context = remotes["quayside-context"]
    clone = _published(context, tmp / "strip")
    _git(clone, "rm", "-rq", ".okf/flows")
    _git(clone, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "no flows yet")
    _git(clone, "push", "-q", "origin", "main")

    assert refresh.refresh_system(project, root=root) == refresh.PUBLISHED
    seen = _published(context, tmp / "seen")
    flows = yaml.safe_load((seen / ".okf" / "flows" / FLOWS_FILE).read_text())
    assert [f["slug"] for f in flows["flows"]] == [FLOW]
    assert (seen / ".okf" / "flows" / FLOW_FILE).is_file()
    assert _commits(context)[0] == f"chore(okf): refresh the flows across sources @ " \
                                   f"{flows['derived_key']}"
    before = _commits(context)
    assert refresh.refresh_system(project, root=root) == refresh.UNCHANGED
    assert _commits(context) == before


def test_the_per_source_concepts_of_the_fixture_are_fresh_against_its_code():
    from beeverforge.knowledge.check import FRESH, check_concepts

    for repo in THREE:
        report = check_concepts(FIXTURE / "context" / ".okf" / "repos" / repo,
                                FIXTURE / "sources" / repo)
        assert [c.verdict for c in report.concepts] == [FRESH], repo


def test_a_flow_says_what_it_could_not_link():
    """A source of the flow with no bundle, or with no concept naming another part of it, and no
    system map at all — each said on the flow, never a silent partial flow."""
    from beeverforge.knowledge.flows import observe

    req = SimpleNamespace(number=4, title="Shipping", slug="shipping", status="accepted",
                          superseded_by=None, affects=["quayside-orders, quayside-platform"])
    flows, _ = observe([req], sources=list(REPOS),
                       bundles={"quayside-orders": FIXTURE / "context" / ".okf" / "repos" /
                                "quayside-orders", "quayside-platform": None}, system=None)
    [flow] = flows.flows
    assert flow.not_linked == [
        "no concept of `quayside-orders` names another part of this flow",
        "`quayside-platform` has no knowledge bundle published — what it does in this flow is "
        "not described",
        "no system map is published — its components and interfaces are not linked"]


def test_a_flow_concept_names_the_repository_of_every_source_it_cites(tmp_path):
    """A source's own bundle writes its citations without a repository — it is about one — and
    the flow that gathers them names the repository of each, or its check would not know where to
    look."""
    from beeverforge.knowledge.contracts import Concept, ConceptSource, OkfManifest
    from beeverforge.knowledge.flows import observe
    from beeverforge.knowledge.okf import write_okf

    bundles = {}
    for repo, other in (("acme-a", "acme-b"), ("acme-b", "acme-a")):
        bundles[repo] = tmp_path / repo
        write_okf(bundles[repo], manifest=OkfManifest(), concepts=[Concept(
            type="workflow", title=f"{repo} part", depends_on=[other],
            sources=[ConceptSource(path="src/part.py", fingerprint="f" * 64)])])
    req = SimpleNamespace(number=2, title="Across", slug="across", status="accepted",
                          superseded_by=None, affects=["acme-a", "acme-b"])
    _, [concept] = observe([req], sources=["acme-a", "acme-b"], bundles=bundles, system=None)
    assert sorted((s.repo, s.path) for s in concept.sources) == [("acme-a", "src/part.py"),
                                                                 ("acme-b", "src/part.py")]


def test_a_proposed_requirement_is_not_a_flow():
    """A flow is observed from what is built or promised, never from a request nobody agreed to."""
    from beeverforge.knowledge.flows import observe

    req = SimpleNamespace(number=9, title="Refunds", slug="refunds", status="proposed",
                          superseded_by=None, affects=["quayside-orders", "quayside-billing"])
    flows, concepts = observe([req], sources=list(REPOS), bundles={}, system=None)
    assert flows.flows == [] and concepts == []


def test_the_turn_is_read_from_the_reply_only_where_it_lies_in_a_mount(tmp_path):
    from beeverforge.product.sight import where_read

    root = tmp_path / "view"
    (root / "src" / "a" / "pkg").mkdir(parents=True)
    (root / "src" / "a" / "pkg" / "x.py").write_text("x = 1\n")
    (root / "docs").mkdir()
    (root / "docs" / "y.md").write_text("y\n")
    got = where_read(["src/a/pkg/x.py:3-4", str(root / "src" / "a" / "pkg" / "x.py"),
                      "docs/y.md", "src/a/../../docs/y.md", "/etc/hosts", "src/a/pkg"],
                     root=root, mounts={"acme/a": root / "src" / "a"})
    assert got == [("acme/a", "pkg/x.py")]


def test_a_path_outside_the_view_is_not_even_resolved(tmp_path, monkeypatch):
    """Nothing outside `sources:` is looked at — a link's target included: a path that names a
    place outside the view is dropped before anything asks the filesystem about it."""
    from beeverforge.product.sight import where_read

    root = tmp_path / "view"
    (root / "src" / "a").mkdir(parents=True)
    asked_about: list[str] = []
    real = Path.resolve

    def resolve(self, *args, **kwargs):
        asked_about.append(str(self))
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", resolve)
    where_read(["/etc/hosts", "src/a/../../../outside.py", "../elsewhere/x.py"], root=root,
               mounts={"acme/a": root / "src" / "a"})
    outside = [p for p in asked_about if not p.startswith(str(root))
               and not str(root).startswith(p)]
    assert outside == [], outside
