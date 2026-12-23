"""A card that delivers a document delivers it INTO THE PRODUCT'S CONTEXT REPOSITORY (T7, WRITE).

DECIDED by the product's architect and the operator: design records are product documents, and
they live in the product's context repository. What it cost before, on one project in one week:
every design record or assessment a business person asked for ran as a code delivery — it took
the lane, opened a pull request in the code repository, waited for a merge, and set off the deploy
of the whole application for one markdown file; one card stayed "not delivered" for three days
because that deploy failed.

What is pinned here:

  1. WHAT A CARD DELIVERS is decided from the card before it starts (`delivery.delivery_of`): code,
     documents, or both. A project with no context repository, or whose product keeps no design
     records there yet, delivers code exactly as before.
  2. IT IS SAID ON THE CARD before it starts: the start check writes `delivers:` in its front matter
     through the card's door, with one comment; the parser reads it back.
  3. THE BUILDER WRITES THE DOCUMENTS IN ITS OWN WORKSPACE'S OUTBOX, told so by its brief; the lent
     product stays read only. A card of documents only: nothing committed, no gate, no pull request,
     the documents read by the review and handed back (`DOCUMENTS_READY`) — or held, carried, when
     the review did not find they meet every criterion. A card of code and a document: the code by
     its pull request (the outbox never in it), the document carried to be filed when it merges.
  4. THE DOCUMENTS DOOR (`authoring.file_delivered_documents`), on a real repository: one commit by
     the factory citing the card, only where a delivered document may go, idempotent.
  5. THE FILING ON THE WORKER (`activities.file_documents`) records each document as the card's,
     and the delivery's announcement names it with its link.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from beeverforge.adapters.agent.base import DELIVERY_HEADING, AgentContext, ticket_brief
from beeverforge.adapters.tracker.parse import parse_ticket_body
from beeverforge.contracts import AcceptanceCheck, AgentRunResult, JobState, Manifest, ReviewResult
from beeverforge.contracts.product import ProductDocs, records_folder
from beeverforge.contracts.run import PR_NOTES_FILE, DeliveredDocument
from beeverforge.contracts.ticket import AcceptanceCriterion, Ticket
from beeverforge.product import delivery
from beeverforge.product.authoring import file_delivered_documents, with_delivers
from beeverforge.product.delivery import BOTH, CODE, DOCUMENTS, OUTBOX, delivery_of
from tests import the_git_bed
from tests.a_product_with_its_context import (
    Forge,
    Tracker,
    a_code_repository,
    a_project,
)

git_bed = the_git_bed.git_bed

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "design_records"
RECORDS = "design-records"
NEW_RECORD = f"{RECORDS}/0004-the-price-history-is-kept-a-week.md"


def _card(title: str, objective: str = "Write it down.", *, criteria=("It is written.",),
          delivers: str | None = None, proves=None, ref: str = "#31") -> Ticket:
    return Ticket(id=ref, title=title, objective=objective, repo="acme/shop", delivers=delivers,
                  acceptance_criteria=[AcceptanceCriterion(text=c, verified_by=(proves or {}).get(c))
                                       for c in criteria])


# ── 1. what a card delivers ────────────────────────────────────────────────────────────────────

def test_a_project_with_no_context_repository_delivers_code_whatever_the_card_asks():
    card = _card("ADR proposal: cache the prices", delivers=DOCUMENTS)
    assert delivery_of(card, context=False, records_dir=RECORDS).kind == CODE


def test_a_product_that_keeps_no_records_in_its_context_repository_delivers_a_record_as_code():
    """WRITE BEFORE MOVE: until a product's records are there, a record card writes its record in
    the code repository by its pull request, as before — never half here, half there. THE FOLDER
    IS THE ONE SWITCH: a card that says it delivers documents is code until then too."""
    decided = delivery_of(_card("ADR proposal: cache the prices"), context=True, records_dir="")
    assert decided.kind == CODE and not decided.files_documents
    for said in (DOCUMENTS, BOTH):
        assert delivery_of(_card("ADR proposal", delivers=said), context=True,
                           records_dir="").kind == CODE


@pytest.mark.parametrize("card,named", [
    (_card("ADR proposal: cache the prices"), ()),
    (_card("Record the decision", "Write a design record for the price history."), ()),
    (_card("Keep a week of prices", f"Write {NEW_RECORD}."), (NEW_RECORD,)),
    (_card("Amend ADR-0002 to say two minutes", "The cache keeps prices two minutes."), ()),
])
def test_a_record_card_delivers_documents(card, named):
    decided = delivery_of(card, context=True, records_dir=RECORDS)
    assert decided.kind == DOCUMENTS and decided.files_documents
    assert decided.named == named and decided.why and not decided.said


@pytest.mark.parametrize("card,sign", [
    (_card("ADR proposal: cache the prices", "Write it, and cache in src/prices.py."),
     "src/prices.py"),
    (_card("ADR proposal: cache the prices", criteria=("The cache holds a minute.",),
           proves={"The cache holds a minute.": "gate:test"}), "gate:test"),
])
def test_a_record_card_that_also_changes_code_delivers_both(card, sign):
    decided = delivery_of(card, context=True, records_dir=RECORDS)
    assert decided.kind == BOTH and sign in decided.why


@pytest.mark.parametrize("card", [
    _card("Cache the prices as ADR-0002 says", "Prices are cached."),
    _card("Fix the totals", "The totals add up."),
])
def test_a_code_card_citing_a_record_delivers_code(card):
    assert delivery_of(card, context=True, records_dir=RECORDS).kind == CODE


@pytest.mark.parametrize("said", [CODE, DOCUMENTS, BOTH])
def test_what_the_card_says_wins(said):
    decided = delivery_of(_card("ADR proposal: cache the prices", delivers=said), context=True,
                          records_dir=RECORDS)
    assert decided.kind == said and decided.said


def test_the_records_folder_is_declared_by_the_product_and_one_that_cannot_be_used_is_said():
    assert records_folder(ProductDocs(product="shop")) == (RECORDS, "")
    assert records_folder(ProductDocs(product="shop", records_dir="adr/")) == ("adr", "")
    for bad in ("../elsewhere", "requirements", "conversations", ".beeverforge", "/abs"):
        folder, why = records_folder(ProductDocs(product="shop", records_dir=bad))
        assert folder == "" and why, bad


# ── 2. said on the card ────────────────────────────────────────────────────────────────────────

def test_delivers_is_written_in_the_front_matter_and_read_back():
    body = "---\nrequester: \"ana\"\nproves_with: [\"read\"]\n---\n## Objective\n\nWrite it.\n"
    written = with_delivers(body, DOCUMENTS)
    card = parse_ticket_body(id="#31", title="t", body=written, repo="acme/shop")
    assert card.delivers == DOCUMENTS and card.requester == "ana"
    assert card.acceptance_criteria == [] and "Write it." in written
    assert parse_ticket_body(id="#31", title="t", body=with_delivers("plain", BOTH),
                             repo="r").delivers == BOTH
    assert parse_ticket_body(id="#31", title="t", body="---\ndelivers: soon\n---\n",
                             repo="r").delivers is None
    with pytest.raises(ValueError):
        with_delivers(body, "later")


# ── 3. the run ─────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def context(git_bed, tmp_path, monkeypatch):
    """The product's context repository, keeping its design records in `design-records/`."""
    repo = the_git_bed.a_served_tree(git_bed, FIXTURE / "context", tmp_path / "context")
    monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for",
                        lambda project, repo_name="", *, token=None: str(repo))
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("BEEVERFORGE_WORK_DIR", str(tmp_path / "work"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    return repo


class _Writes:
    """A builder that writes what it is told to, where it is told to, and records its brief."""

    def __init__(self, files: dict[str, str]) -> None:
        self.files = files
        self.brief = ""
        self.context: AgentContext | None = None

    def execute(self, *, sandbox, workspace, context) -> AgentRunResult:
        self.context, self.brief = context, ticket_brief(context)
        for rel, text in self.files.items():
            target = Path(workspace.path) / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        return AgentRunResult(ok=True, summary="wrote it", cost_usd=0.01)

    def repair(self, *, sandbox, workspace, context, failure_log) -> AgentRunResult:
        return AgentRunResult(ok=True, summary="nothing to change")


class _Reviewer:
    """The independent review, reading what it is handed and judging every criterion."""

    def __init__(self, *, decision: str = "approved", status: str = "passed") -> None:
        self.decision, self.status = decision, status
        self.read: list[str] = []

    def review(self, *, sandbox, workspace, review_input) -> ReviewResult:
        self.read.append(review_input.diff)
        return ReviewResult(decision=self.decision, score=90, summary="read against the card",
                            acceptance=[AcceptanceCheck(criterion=c.text, status=self.status,
                                                        evidence="read: section 2")
                                        for c in review_input.ticket.acceptance_criteria])


def _runner(repo: Path, card: Ticket, agent, reviewer, tmp_path: Path, *, project=None,
            validate=None):
    from beeverforge.adapters.sandbox import WorktreeSandbox
    from beeverforge.observability import NullEventSink
    from beeverforge.orchestrator import JobRunner

    return JobRunner(tracker=Tracker(card), forge=Forge(), agent=agent,
                     sandbox=WorktreeSandbox(root=tmp_path / "wt"),
                     manifest=Manifest(validate=validate or {"test": "true"},
                                       review_mode="advisory"),
                     repo_path=repo, reviewer=reviewer, events=NullEventSink(),
                     project=project if project is not None else a_project(tmp_path))


def _on_the_origin(repo: Path, branch: str) -> bool:
    origin = subprocess.run(["git", "-C", str(repo), "remote", "get-url", "origin"],
                            capture_output=True, text=True, check=True).stdout.strip()
    return subprocess.run(["git", "-C", origin, "rev-parse", "--verify", "--quiet", branch],
                          capture_output=True).returncode == 0


RECORD_TEXT = "# ADR-0004: The price history is kept a week\n\nAs ADR-0002 says, prices are " \
              "cached a minute; the history keeps seven days of them.\n"
A_RECORD_CARD = _card("ADR proposal: keep a week of price history",
                      "Write the design record for the price history.",
                      criteria=("The record says how long the history is kept.",))


def test_a_card_of_documents_only_hands_them_back_read_with_nothing_committed_or_opened(
        git_bed, context, tmp_path):
    repo = a_code_repository(git_bed, tmp_path / "repo")
    agent = _Writes({f"{OUTBOX}/{NEW_RECORD}": RECORD_TEXT})
    reviewer = _Reviewer()
    runner = _runner(repo, A_RECORD_CARD, agent, reviewer, tmp_path)

    result = runner.run("#31")

    assert result.state is JobState.DOCUMENTS_READY, result.note
    assert result.delivers == DOCUMENTS
    assert result.documents == [DeliveredDocument(path=NEW_RECORD, text=RECORD_TEXT)]
    assert runner.forge.opened is None, "a card of documents only opened a pull request"
    assert not _on_the_origin(repo, result.branch), "a card of documents only pushed a branch"
    assert result.validations == [], "a gate ran on a code repository the card does not change"
    assert reviewer.read and f"+++ b/{NEW_RECORD}" in reviewer.read[0], \
        "the review did not read the document"
    # THE BRIEF SAID WHERE TO WRITE IT, and the records folder
    assert DELIVERY_HEADING in agent.brief and f"`{OUTBOX}/{RECORDS}/" in agent.brief
    assert "no pull request in the code repository" in agent.brief
    # …AND IT WAS SAID ON THE CARD, since nothing wrote it there before the run
    assert any("no pull request in the code repository" in c for c in runner.tracker.comments)


def test_a_document_the_review_does_not_find_meets_the_card_is_held_and_kept(
        git_bed, context, tmp_path):
    repo = a_code_repository(git_bed, tmp_path / "repo")
    agent = _Writes({f"{OUTBOX}/{NEW_RECORD}": RECORD_TEXT})
    runner = _runner(repo, A_RECORD_CARD, agent, _Reviewer(decision="rejected", status="failed"),
                     tmp_path)

    result = runner.run("#31")

    assert result.state is JobState.ON_HOLD
    assert "Nothing was filed" in result.note and NEW_RECORD in result.note
    assert [d.path for d in result.documents] == [NEW_RECORD], "the written document was lost"
    assert runner.forge.opened is None


def test_a_card_of_documents_with_no_review_is_held_nothing_read_it(git_bed, context, tmp_path):
    repo = a_code_repository(git_bed, tmp_path / "repo")
    agent = _Writes({f"{OUTBOX}/{NEW_RECORD}": RECORD_TEXT})
    result = _runner(repo, A_RECORD_CARD, agent, None, tmp_path).run("#31")
    assert result.state is JobState.ON_HOLD and "review is off" in result.note
    assert result.documents, "the written document was lost"


def test_a_card_of_documents_that_wrote_nothing_delivered_nothing(git_bed, context, tmp_path):
    repo = a_code_repository(git_bed, tmp_path / "repo")
    result = _runner(repo, A_RECORD_CARD, _Writes({}), _Reviewer(), tmp_path).run("#31")
    assert result.state is JobState.NEEDS_REFINEMENT and "changed nothing" in result.note


def test_a_document_written_in_the_code_repository_instead_is_held_and_named(git_bed, context,
                                                                             tmp_path):
    repo = a_code_repository(git_bed, tmp_path / "repo")
    agent = _Writes({"docs/adr/0004-history.md": RECORD_TEXT})
    result = _runner(repo, A_RECORD_CARD, agent, _Reviewer(), tmp_path).run("#31")
    assert result.state is JobState.ON_HOLD
    assert "docs/adr/0004-history.md" in result.note and f"`{OUTBOX}/`" in result.note


# THE CHANGE NOTES FILE IS NOT A DOCUMENT AND NOT A CODE CHANGE. The executor's brief asks every
# pass to leave its notes for the pull request in `PR_NOTES_FILE`, a card of documents included; the
# outbox is a different folder, and the file is the platform's, never the builder's change.

def test_the_change_notes_file_is_never_delivered_as_a_document(git_bed, context, tmp_path):
    repo = a_code_repository(git_bed, tmp_path / "repo")
    agent = _Writes({f"{OUTBOX}/{NEW_RECORD}": RECORD_TEXT, PR_NOTES_FILE: "the notes\n"})
    runner = _runner(repo, A_RECORD_CARD, agent, _Reviewer(), tmp_path)

    result = runner.run("#31")

    assert result.state is JobState.DOCUMENTS_READY, result.note
    assert result.documents == [DeliveredDocument(path=NEW_RECORD, text=RECORD_TEXT)]


def test_a_card_of_documents_that_wrote_only_its_change_notes_delivered_nothing(
        git_bed, context, tmp_path):
    repo = a_code_repository(git_bed, tmp_path / "repo")
    agent = _Writes({PR_NOTES_FILE: "the notes\n"})
    result = _runner(repo, A_RECORD_CARD, agent, _Reviewer(), tmp_path).run("#31")
    assert result.state is JobState.NEEDS_REFINEMENT and "changed nothing" in result.note, \
        result.note


@pytest.mark.parametrize("where", ["requirements/0009-sneaky.md", f"{RECORDS}/0004-x.sh",
                                   ".beeverforge/product.yaml"])
def test_a_document_where_none_may_be_filed_is_held(git_bed, context, tmp_path, where):
    repo = a_code_repository(git_bed, tmp_path / "repo")
    agent = _Writes({f"{OUTBOX}/{where}": "text\n"})
    result = _runner(repo, A_RECORD_CARD, agent, _Reviewer(), tmp_path).run("#31")
    assert result.state is JobState.ON_HOLD and "may not be filed" in result.note
    assert where in result.note


def test_an_outbox_past_its_bound_is_held_and_says_which_file(git_bed, context, tmp_path,
                                                              monkeypatch):
    monkeypatch.setattr(delivery, "FILE_MAX_BYTES", 10)
    repo = a_code_repository(git_bed, tmp_path / "repo")
    agent = _Writes({f"{OUTBOX}/{NEW_RECORD}": RECORD_TEXT})
    result = _runner(repo, A_RECORD_CARD, agent, _Reviewer(), tmp_path).run("#31")
    assert result.state is JobState.ON_HOLD and NEW_RECORD in result.note
    assert "cannot be carried" in result.note


def test_a_card_of_code_and_a_record_opens_its_pull_request_without_the_outbox(git_bed, context,
                                                                               tmp_path):
    from tests.a_product_with_its_context import pushed_paths

    repo = a_code_repository(git_bed, tmp_path / "repo")
    card = _card("ADR proposal: keep a week of price history",
                 "Write the design record, and keep the history in src/history.py.",
                 criteria=("The record says how long the history is kept.",))
    agent = _Writes({f"{OUTBOX}/{NEW_RECORD}": RECORD_TEXT, "src/history.py": "DAYS = 7\n"})
    reviewer = _Reviewer()
    runner = _runner(repo, card, agent, reviewer, tmp_path)

    result = runner.run("#31")

    assert result.state is JobState.PR_OPEN, result.note
    assert result.delivers == BOTH and [d.path for d in result.documents] == [NEW_RECORD]
    assert pushed_paths(repo, result.branch) == ["src/history.py"], \
        "the outbox reached the code repository's pull request"
    assert f"+++ b/{NEW_RECORD}" in reviewer.read[0] and "src/history.py" in reviewer.read[0], \
        "one review did not read the code and the document"
    assert "filed when that pull request merges" in agent.brief


@pytest.mark.parametrize("says", [None, DOCUMENTS])
def test_a_record_card_of_a_product_that_keeps_no_records_there_is_run_as_before(
        git_bed, tmp_path, monkeypatch, says):
    """NOTHING OF T7 CHANGES A PROJECT UNTIL ITS RECORDS ARE MOVED. The fixture of
    builder-has-the-product: a context repository with no records folder. A record card — even
    one that says it delivers documents — is run as code: the same brief (no delivery section,
    no records cited or named), no comment on the card, the review handed the code's diff and no
    record of the context repository, a pull request in the code repository."""
    from tests.a_product_with_its_context import a_context_repository, pushed_paths

    ctx = a_context_repository(git_bed, tmp_path / "context")
    monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for",
                        lambda project, repo_name="", *, token=None: str(ctx.path))
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("BEEVERFORGE_WORK_DIR", str(tmp_path / "work"))
    repo = a_code_repository(git_bed, tmp_path / "repo")
    agent = _Writes({"docs/adr/0004-history.md": RECORD_TEXT})
    reviewer = _Reviewer()
    card = A_RECORD_CARD.model_copy(update={"delivers": says})
    runner = _runner(repo, card, agent, reviewer, tmp_path)

    result = runner.run("#31")

    assert result.state is JobState.PR_OPEN and result.delivers == "" and not result.documents
    assert pushed_paths(repo, result.branch) == ["docs/adr/0004-history.md"]
    assert DELIVERY_HEADING not in agent.brief and agent.context.delivery is None
    assert agent.context.records_index == [] and not any(d.cited for d in agent.context.documents)
    assert "Design records" not in agent.brief and OUTBOX not in agent.brief
    assert not any(OUTBOX in c or "product's documents (`" in c for c in runner.tracker.comments)
    assert OUTBOX not in reviewer.read[0] and "+++ b/docs/adr/0004-history.md" in reviewer.read[0]


# ── 4. the Documents door ──────────────────────────────────────────────────────────────────────

def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                          check=True).stdout.strip()


@pytest.fixture
def served(git_bed, tmp_path):
    """A bare context repository the door clones and pushes to, as a forge would serve it."""
    return the_git_bed.a_bare_origin(git_bed, FIXTURE / "context", tmp_path / "context.git")


def _file(served: Path, documents: dict[str, str]):
    return file_delivered_documents(docs_repo="acme/shop-context", clone_url=str(served),
                                    documents=documents,
                                    message="#31: keep a week\n\nDelivered by card #31.\n\nCard: #31")


def test_the_door_files_them_in_one_commit_citing_the_card_and_again_files_nothing(served):
    before = _git(served, "rev-parse", "main")
    first = _file(served, {NEW_RECORD: RECORD_TEXT, "docs/history.md": "# History\n"})
    assert first.ok and not first.existed, first.detail
    assert _git(served, "rev-list", "--count", f"{before}..main") == "1"
    assert first.ref == _git(served, "rev-parse", "main")
    assert "Card: #31" in _git(served, "log", "-1", "--format=%B", "main")
    assert _git(served, "show", f"main:{NEW_RECORD}") + "\n" == RECORD_TEXT
    again = _file(served, {NEW_RECORD: RECORD_TEXT, "docs/history.md": "# History\n"})
    assert again.ok and again.existed and again.ref == first.ref
    assert _git(served, "rev-list", "--count", f"{before}..main") == "1", "filed twice"


@pytest.mark.parametrize("path", ["requirements/0009-x.md", ".beeverforge/product.yaml",
                                  f"{RECORDS}/0004-x.py", "../outside.md", "notes/x.md"])
def test_the_door_files_nothing_where_a_delivered_document_may_not_go(served, path):
    before = _git(served, "rev-parse", "main")
    written = _file(served, {NEW_RECORD: RECORD_TEXT, path: "x\n"})
    assert not written.ok and written.refusal == "not_valid" and "nothing was filed" in \
        written.detail and path.split("/")[-1] in written.detail
    assert _git(served, "rev-parse", "main") == before


def test_a_base_that_refuses_the_commit_is_said_and_nothing_changed(served):
    hook = served / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\necho protected branch >&2\nexit 1\n")
    hook.chmod(0o755)
    written = _file(served, {NEW_RECORD: RECORD_TEXT})
    assert not written.ok and "direct commit" in written.detail


# ── 5. the filing on the worker, and the announcement ──────────────────────────────────────────

def test_the_filing_records_each_document_as_the_cards_and_the_announcement_links_it(
        served, tmp_path, monkeypatch):
    from beeverforge.memory.ledger import Loop
    from beeverforge.product.documents import provenance
    from beeverforge.product.key import product_key
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import FileDocumentsInput

    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for",
                        lambda project, repo_name="", *, token=None: str(served))
    monkeypatch.setattr(acts, "_delivered_by_the_card", acts._delivered_by_the_card)
    project = a_project(tmp_path, docs_repo="acme/shop-context")
    read: list = []
    monkeypatch.setattr("beeverforge.product.documents.ingest.ingest",
                        lambda *a, **k: read.append(k.get("paths")))

    filed = acts._file_the_documents(project, FileDocumentsInput(
        project="shop", issue="31", title="Keep a week of price history",
        documents=[DeliveredDocument(path=NEW_RECORD, text=RECORD_TEXT)]))

    assert filed.ok and filed.paths == [NEW_RECORD] and filed.commit, filed.detail
    # WHAT IS CITED OPENS THE PANEL'S OWN PAGE (T4): the Documents page with the record open
    from beeverforge.product.documents_view import doc_id

    assert filed.links and filed.links[0].endswith(
        f"/p/shop/product/documents?d={doc_id(NEW_RECORD)}"), filed.links
    line = provenance.read(product_key(project))[NEW_RECORD]
    assert line["source"] == "delivered" and line["card"] == "#31"
    provenance.record(product_key(project), "docs/another-cards.md", by="the factory",
                      source=provenance.DELIVERED, card="#32")
    assert provenance.delivered_by(product_key(project), "31") == [NEW_RECORD], \
        "another card's document is said to be this card's"

    from beeverforge.lifecycle import loops

    monkeypatch.setattr("beeverforge.product.board.read_board", lambda project, **_k: ([], ""))
    loop = Loop(kind="delivery", subject="#31", context={"issues": "#31"})
    said = loops.with_its_documents(project, loop)
    assert said.context["documents"] == NEW_RECORD
    assert said.context["documents_at"] == filed.links[0]


def test_a_filing_with_no_context_repository_is_refused_in_one_sentence(tmp_path):
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import FileDocumentsInput

    filed = acts._file_the_documents(a_project(tmp_path, docs_repo=""), FileDocumentsInput(
        project="shop", issue="31", documents=[DeliveredDocument(path=NEW_RECORD, text="x")]))
    assert not filed.ok and "no context repository" in filed.detail


def test_the_card_comment_says_no_pull_request_merge_or_deploy_in_its_language():
    from beeverforge.techlead import voice as tl_voice

    for lang in ("en", "pt-BR", "pt-PT"):
        said = tl_voice.say(tl_voice.NARRATION, "delivers.documents", lang, repo="acme/docs",
                            folder=RECORDS)
        assert "acme/docs" in said and f"{RECORDS}/" in said and said != "delivers.documents"
    said = {"delivers.documents", "delivers.both", "documents.filed", "documents.unfiled",
            "documents.filed-with-the-code"}
    assert said <= set(tl_voice.NARRATION)
    assert all({"en", "pt-BR"} <= set(tl_voice.NARRATION[k]) for k in said)


# ── a pause, or a hold a person resumes, loses nothing the builder wrote ───────────────────────

class _WritesThenPauses:
    """The pause path the walking skeleton proves (`PartialThenPauseAgent`): a first pass writes
    part of the record and hits the usage limit; the resumed pass finds it in its outbox and
    finishes it."""

    def __init__(self) -> None:
        self.calls = 0
        self.found = ""
        self.brief = ""

    def execute(self, *, sandbox, workspace, context) -> AgentRunResult:
        self.calls += 1
        target = Path(workspace.path) / OUTBOX / NEW_RECORD
        if self.calls == 1:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("# ADR-0004: The price history is kept a week\n")
            return AgentRunResult(ok=False, pause_reason="rate_limit", retry_at="16:00",
                                  resume_handle="sess-abc")
        self.brief = ticket_brief(context)
        self.found = target.read_text() if target.is_file() else ""
        target.write_text(self.found + "\nThe history keeps seven days of prices.\n")
        return AgentRunResult(ok=True, summary="finished the record", cost_usd=0.01)

    def repair(self, *, sandbox, workspace, context, failure_log) -> AgentRunResult:
        return AgentRunResult(ok=True)


def test_a_paused_run_carries_its_outbox_and_the_resumed_run_starts_from_it(git_bed, context,
                                                                            tmp_path):
    repo = a_code_repository(git_bed, tmp_path / "repo")
    agent = _WritesThenPauses()
    runner = _runner(repo, A_RECORD_CARD, agent, _Reviewer(), tmp_path)

    paused = runner.run("#31")

    assert paused.state is JobState.PAUSED and paused.resume_handle == "sess-abc"
    assert [d.path for d in paused.documents] == [NEW_RECORD], "the pause lost what was written"
    assert paused.delivers == DOCUMENTS

    done = _runner(repo, A_RECORD_CARD, agent, _Reviewer(), tmp_path).run(
        "#31", resume_handle=paused.resume_handle, outbox=paused.documents)

    assert agent.found.startswith("# ADR-0004"), "the resumed run did not start from the outbox"
    assert f"`{OUTBOX}/{NEW_RECORD}`: they are back in the outbox" in agent.brief
    assert done.state is JobState.DOCUMENTS_READY, done.note
    assert "seven days" in done.documents[0].text and "# ADR-0004" in done.documents[0].text


def test_a_hold_carries_the_outbox_too(git_bed, context, tmp_path):
    """A hold a person resumes runs the builder again: what it wrote is carried, as a pause's is."""
    repo = a_code_repository(git_bed, tmp_path / "repo")
    agent = _Writes({f"{OUTBOX}/{NEW_RECORD}": RECORD_TEXT})
    held = _runner(repo, A_RECORD_CARD, agent, _Reviewer(decision="rejected", status="failed"),
                   tmp_path).run("#31")
    assert held.state is JobState.ON_HOLD and [d.path for d in held.documents] == [NEW_RECORD]

    class _Reads(_Writes):
        def execute(self, *, sandbox, workspace, context):
            self.seen = (Path(workspace.path) / OUTBOX / NEW_RECORD).read_text()
            return super().execute(sandbox=sandbox, workspace=workspace, context=context)

    again = _Reads({})
    _runner(repo, A_RECORD_CARD, again, _Reviewer(), tmp_path).run("#31", outbox=held.documents)
    assert again.seen == RECORD_TEXT, "the resumed run did not start from what the first wrote"


def test_a_code_card_writes_nothing_back(git_bed, tmp_path, monkeypatch):
    """A card that delivers code has no outbox to write back, whatever it is handed."""
    from tests.a_product_with_its_context import a_context_repository

    ctx = a_context_repository(git_bed, tmp_path / "context")
    monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for",
                        lambda project, repo_name="", *, token=None: str(ctx.path))
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("BEEVERFORGE_WORK_DIR", str(tmp_path / "work"))
    repo = a_code_repository(git_bed, tmp_path / "repo")

    class _Looks(_Writes):
        def execute(self, *, sandbox, workspace, context):
            self.there = (Path(workspace.path) / OUTBOX).exists()
            return super().execute(sandbox=sandbox, workspace=workspace, context=context)

    agent = _Looks({"src/x.py": "X = 1\n"})
    result = _runner(repo, _card("Fix the totals", "The totals add up."), agent, None,
                     tmp_path).run("#31", outbox=[DeliveredDocument(path=NEW_RECORD, text="x")])
    assert result.state is JobState.PR_OPEN and agent.there is False


def test_a_builder_that_stopped_unfinished_is_held_with_what_it_wrote(git_bed, context, tmp_path):
    """Any hold of a card that delivers documents carries its outbox — here the executor's own
    stop, which no recovery pass finished."""

    class _WritesThenStops(_Writes):
        def execute(self, *, sandbox, workspace, context):
            super().execute(sandbox=sandbox, workspace=workspace, context=context)
            return AgentRunResult(ok=False, summary="stopped before the end")

        def recover(self, *, sandbox, workspace, context, brief):
            return AgentRunResult(ok=False, summary="still not finished")

    repo = a_code_repository(git_bed, tmp_path / "repo")
    held = _runner(repo, A_RECORD_CARD, _WritesThenStops({f"{OUTBOX}/{NEW_RECORD}": RECORD_TEXT}),
                   _Reviewer(), tmp_path).run("#31")
    assert held.state is JobState.ON_HOLD and "agent stopped" in held.note
    assert [d.path for d in held.documents] == [NEW_RECORD] and held.delivers == DOCUMENTS


@pytest.mark.parametrize("where", ["a file", "a folder", "the outbox itself"])
def test_a_link_in_the_outbox_is_refused_by_name_and_never_followed(tmp_path, where):
    """NOTHING OF THE HOST IS CARRIED: a link the builder leaves in its outbox — a file, a folder,
    or the outbox itself — refuses the filing and is named; a linked folder was skipped in silence,
    and a linked outbox walked."""
    from beeverforge.product import delivery

    host = tmp_path / "host"
    host.mkdir()
    (host / "0002-host.md").write_text("# NOT A DOCUMENT OF THE PRODUCT\n")
    box = tmp_path / "ws"
    real = box / "real-outbox" if where == "the outbox itself" else box / OUTBOX
    (real / "design-records").mkdir(parents=True)
    (real / "design-records" / "0001-a.md").write_text("# A\n")
    if where == "a file":
        (real / "design-records" / "0002-host.md").symlink_to(host / "0002-host.md")
    elif where == "a folder":
        (real / "docs").symlink_to(host)
    else:
        (box / OUTBOX).symlink_to(host)

    documents, why = delivery.collect(box / OUTBOX)

    assert documents == [], [d.path for d in documents]
    named = {"a file": "design-records/0002-host.md", "a folder": "docs",
             "the outbox itself": OUTBOX}[where]
    assert named in why and ("link" in why or "not a regular file" in why), why


# ── what nothing read is never filed; a paused card of documents pushes nothing; a link reaches
#    no host file; a repository that cannot be read is a stop, never "keeps no records" ───────────

_BOTH_CARD = _card("ADR proposal: keep a week of price history",
                   "Write the design record, and keep the history in src/history.py.",
                   criteria=("The record says how long the history is kept.",))
_BOTH_FILES = {f"{OUTBOX}/{NEW_RECORD}": RECORD_TEXT, "src/history.py": "DAYS = 7\n"}


@pytest.mark.parametrize("reviewer", [
    _Reviewer(decision="rejected", status="failed"),   # an advisory project: the PR still opens
    _Reviewer(decision="rejected", status="passed"),   # rejected, every criterion read as met
    _Reviewer(decision="approved", status="failed"),   # approved, yet a criterion was not met
    None,                                              # nobody read it (review off)
], ids=["rejected", "rejected-all-met", "a-criterion-failed", "no-review"])
def test_a_record_of_a_card_of_code_and_a_record_that_nothing_found_correct_is_held_not_carried(
        git_bed, context, tmp_path, reviewer):
    """The ADR says nothing is filed that nothing read. A `both` card used to carry its record to
    the merge whatever the review said, so a record every reader would have refused was filed."""
    repo = a_code_repository(git_bed, tmp_path / "repo")
    runner = _runner(repo, _BOTH_CARD, _Writes(dict(_BOTH_FILES)), reviewer, tmp_path)

    result = runner.run("#31")

    assert result.state is JobState.ON_HOLD, result.note
    assert [d.path for d in result.documents] == [NEW_RECORD], "the written record was lost"
    assert "Nothing was pushed" in result.note and NEW_RECORD in result.note
    assert runner.forge.opened is None, "a pull request opened for a record nobody found correct"
    assert not _on_the_origin(repo, result.branch)


def test_a_paused_card_of_documents_only_pushes_no_branch_and_keeps_its_outbox(
        git_bed, context, tmp_path):
    repo = a_code_repository(git_bed, tmp_path / "repo")
    agent = _WritesThenPauses()
    runner = _runner(repo, A_RECORD_CARD, agent, _Reviewer(), tmp_path)

    paused = runner.run("#31")

    assert paused.state is JobState.PAUSED
    assert not _on_the_origin(repo, paused.branch), "a card of documents only pushed a branch"
    assert [d.path for d in paused.documents] == [NEW_RECORD]


def test_an_outbox_that_is_a_link_is_refused_and_carries_no_host_file(git_bed, context,
                                                                      tmp_path):
    """A box's workspace is the host's clone: a link the builder makes reaches the host."""
    elsewhere = tmp_path / "another-products-docs"
    (elsewhere / RECORDS).mkdir(parents=True)
    (elsewhere / RECORDS / "0001-private.md").write_text("# another client's record\n")

    class _Links(_Writes):
        def execute(self, *, sandbox, workspace, context):
            (Path(workspace.path) / OUTBOX).symlink_to(elsewhere, target_is_directory=True)
            return AgentRunResult(ok=True, summary="wrote it", cost_usd=0.01)

    repo = a_code_repository(git_bed, tmp_path / "repo")
    runner = _runner(repo, A_RECORD_CARD, _Links({}), _Reviewer(), tmp_path)

    result = runner.run("#31")

    assert result.state is JobState.ON_HOLD, result.note
    assert "link" in result.note and not result.documents
    assert result.state is not JobState.DOCUMENTS_READY


def test_a_link_inside_the_outbox_is_refused_whichever_it_points_at(tmp_path):
    outbox = tmp_path / OUTBOX
    (outbox / RECORDS).mkdir(parents=True)
    other = tmp_path / "other"
    other.mkdir()
    (other / "x.md").write_text("x")
    (outbox / RECORDS / "folder").symlink_to(other, target_is_directory=True)
    found, why = delivery.collect(outbox)
    assert found == [] and "link" in why and f"{RECORDS}/folder" in why
    # …and the outbox itself
    root = tmp_path / "root"
    root.symlink_to(other, target_is_directory=True)
    found, why = delivery.collect(root)
    assert found == [] and "link" in why


def test_the_documents_an_earlier_attempt_wrote_are_not_written_through_a_link(
        git_bed, context, tmp_path):
    from beeverforge.adapters.sandbox.base import Workspace

    repo = a_code_repository(git_bed, tmp_path / "repo")
    runner = _runner(repo, A_RECORD_CARD, _Writes({}), _Reviewer(), tmp_path)
    runner._delivery = delivery.Delivery(kind=DOCUMENTS, records_dir=RECORDS)
    runner._outbox_carried = [DeliveredDocument(path=NEW_RECORD, text=RECORD_TEXT)]
    work, host = tmp_path / "ws", tmp_path / "host-side"
    work.mkdir()
    host.mkdir()
    (work / OUTBOX).symlink_to(host, target_is_directory=True)
    ws = Workspace(path=work, branch="b", base_branch="main", host_path=work)

    runner._write_back_the_outbox(A_RECORD_CARD, ws)

    assert list(host.rglob("*.md")) == [], "a document was written through a link"


def test_a_record_card_whose_context_repository_cannot_be_read_is_held_not_run_as_code(
        git_bed, tmp_path, monkeypatch):
    """`unreadable` is a stop with its reason, never `keeps no records` (which runs the card as
    code: a pull request, a merge and a deploy for what the card said is a document)."""
    nowhere = tmp_path / "does-not-exist"
    monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for",
                        lambda project, repo_name="", *, token=None: str(nowhere))
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("BEEVERFORGE_WORK_DIR", str(tmp_path / "work"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    repo = a_code_repository(git_bed, tmp_path / "repo")
    card = A_RECORD_CARD.model_copy(update={"delivers": DOCUMENTS})
    agent = _Writes({"docs/adr/0004-history.md": RECORD_TEXT})
    runner = _runner(repo, card, agent, _Reviewer(), tmp_path)

    result = runner.run("#31")

    assert result.state is JobState.ON_HOLD, result.note
    assert runner.forge.opened is None and agent.brief == "", "the builder ran as for code"
    assert "context repository" in result.note and "could not be read" in result.note


def test_a_code_card_whose_context_repository_cannot_be_read_still_runs_as_code(
        git_bed, tmp_path, monkeypatch):
    nowhere = tmp_path / "does-not-exist"
    monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for",
                        lambda project, repo_name="", *, token=None: str(nowhere))
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("BEEVERFORGE_WORK_DIR", str(tmp_path / "work"))
    repo = a_code_repository(git_bed, tmp_path / "repo")
    result = _runner(repo, _card("Fix the totals", "The totals add up."),
                     _Writes({"src/x.py": "X = 1\n"}), None, tmp_path).run("#31")
    assert result.state is JobState.PR_OPEN, result.note


@pytest.mark.parametrize("key", ["delivers.documents", "delivers.both", "documents.filed",
                                 "documents.filed-with-the-code", "documents.unfiled"])
def test_what_a_card_says_of_its_documents_is_said_in_all_three_languages(key):
    from beeverforge.techlead import voice

    said = {lang: voice.say(voice.NARRATION, key, lang, repo="r", folder="f", commit="c",
                            paths="p", issue="1", why="w")
            for lang in ("en", "pt-BR", "pt-PT")}
    assert said["en"] != said["pt-BR"], f"{key} is said alike in English and Portuguese"
    assert "pt-PT" in voice.NARRATION[key], f"{key} has no European Portuguese of its own"
    assert "mergeado" not in said["pt-PT"] and "fica sabendo" not in said["pt-PT"]
    assert all(key not in text for text in said.values()), "the key itself was served"


# ── the bounded repair a rejection earns in a blocking project ────────────────────────────────

class _RejectsOnceThenApproves:
    def __init__(self) -> None:
        self.read: list[str] = []

    def review(self, *, sandbox, workspace, review_input) -> ReviewResult:
        from beeverforge.contracts.review import Finding

        self.read.append(review_input.diff)
        first = len(self.read) == 1
        return ReviewResult(
            decision="rejected" if first else "approved", score=40 if first else 90,
            summary="read against the card",
            findings=[Finding(severity="high", description="it does not say how long")]
            if first else [],
            acceptance=[AcceptanceCheck(criterion=c.text, status="failed" if first else "passed",
                                        evidence="read: section 2")
                        for c in review_input.ticket.acceptance_criteria])


def _a_blocking_runner(repo, agent, reviewer, tmp_path, *, repair_max: int = 1):
    from beeverforge.adapters.sandbox import WorktreeSandbox
    from beeverforge.observability import NullEventSink
    from beeverforge.orchestrator import JobRunner

    return JobRunner(tracker=Tracker(A_RECORD_CARD), forge=Forge(), agent=agent,
                     sandbox=WorktreeSandbox(root=tmp_path / "wt"),
                     manifest=Manifest(validate={"test": "true"}, review_mode="blocking",
                                       review_repair_max_attempts=repair_max),
                     repo_path=repo, reviewer=reviewer, events=NullEventSink(),
                     project=a_project(tmp_path))


class _Repairs(_Writes):
    def __init__(self, files, fixed: dict[str, str]) -> None:
        super().__init__(files)
        self.fixed = fixed
        self.repairs = 0
        self.briefs: list[str] = []

    def repair(self, *, sandbox, workspace, context, failure_log) -> AgentRunResult:
        self.repairs += 1
        self.briefs.append(failure_log)
        for rel, text in self.fixed.items():
            target = Path(workspace.path) / rel
            if text is None:
                target.unlink()
            else:
                target.write_text(text, encoding="utf-8")
        return AgentRunResult(ok=True, summary="rewrote the record", cost_usd=0.01)


class _FailsACriterionOnceThenApproves:
    """The reviewer: one criterion read as not met on the first reading, met on the second."""

    def __init__(self) -> None:
        self.read: list[str] = []

    def review(self, *, sandbox, workspace, review_input) -> ReviewResult:
        self.read.append(review_input.diff)
        first = len(self.read) == 1
        return ReviewResult(
            decision="rejected" if first else "approved", score=40 if first else 90,
            summary="read against the card",
            acceptance=[AcceptanceCheck(criterion=c.text, status="failed" if first else "passed",
                                        evidence="read: section 2")
                        for c in review_input.ticket.acceptance_criteria])


def test_a_document_the_review_rejects_in_a_blocking_project_is_repaired_and_read_again(
        git_bed, context, tmp_path):
    repo = a_code_repository(git_bed, tmp_path / "repo")
    better = RECORD_TEXT + "\nThe history is kept for seven days, then dropped.\n"
    agent = _Repairs({f"{OUTBOX}/{NEW_RECORD}": RECORD_TEXT}, {f"{OUTBOX}/{NEW_RECORD}": better})
    reviewer = _RejectsOnceThenApproves()

    result = _a_blocking_runner(repo, agent, reviewer, tmp_path).run("#31")

    assert result.state is JobState.DOCUMENTS_READY, result.note
    assert agent.repairs == 1 and len(reviewer.read) == 2
    assert result.documents[0].text == better, "the repaired text was not what was carried"
    assert "then dropped" in reviewer.read[1] and "then dropped" not in reviewer.read[0], \
        "the second review did not read the repaired record"


def test_a_repair_that_empties_the_outbox_holds_the_card(git_bed, context, tmp_path):
    repo = a_code_repository(git_bed, tmp_path / "repo")
    agent = _Repairs({f"{OUTBOX}/{NEW_RECORD}": RECORD_TEXT}, {f"{OUTBOX}/{NEW_RECORD}": None})

    result = _a_blocking_runner(repo, agent, _RejectsOnceThenApproves(), tmp_path).run("#31")

    assert result.state is JobState.ON_HOLD and "after review-repair 1" in result.note
    assert "Nothing was filed" in result.note


def test_no_repair_is_asked_when_the_project_allows_none(git_bed, context, tmp_path):
    repo = a_code_repository(git_bed, tmp_path / "repo")
    agent = _Repairs({f"{OUTBOX}/{NEW_RECORD}": RECORD_TEXT}, {})
    result = _a_blocking_runner(repo, agent, _RejectsOnceThenApproves(), tmp_path,
                                repair_max=0).run("#31")
    assert result.state is JobState.ON_HOLD and agent.repairs == 0


def test_a_document_whose_criterion_the_review_reads_as_not_met_gets_one_pass_in_advisory_mode(
        git_bed, context, tmp_path):
    repo = a_code_repository(git_bed, tmp_path / "repo")
    better = RECORD_TEXT + "\nThe history is kept for seven days, then dropped.\n"
    agent = _Repairs({f"{OUTBOX}/{NEW_RECORD}": RECORD_TEXT}, {f"{OUTBOX}/{NEW_RECORD}": better})
    reviewer = _FailsACriterionOnceThenApproves()

    result = _runner(repo, A_RECORD_CARD, agent, reviewer, tmp_path).run("#31")

    assert result.state is JobState.DOCUMENTS_READY, result.note
    assert agent.repairs == 1 and len(reviewer.read) == 2
    assert A_RECORD_CARD.acceptance_criteria[0].text in agent.briefs[0], (
        "the brief does not name the criterion the review read as not met")
    assert "read: section 2" in agent.briefs[0], (
        "the brief does not carry the review's evidence for the criterion not met")
    assert result.documents[0].text == better, "the repaired text was not what was carried"
    assert "then dropped" in reviewer.read[1] and "then dropped" not in reviewer.read[0], (
        "the second review did not read the repaired record")


# ── a finished document is not dropped as "the agent changed nothing" ─────────────────────────

A_RECORD_AND_CODE_CARD = _card("ADR proposal: keep a week of price history",
                               "Write the design record for the price history.",
                               criteria=("The record says how long the history is kept.",),
                               delivers=BOTH)


def test_a_card_of_code_and_a_record_whose_pass_wrote_only_the_record_hands_the_record_back(
        git_bed, context, tmp_path):
    """The code path found no code change and called the pass empty, though the record the card
    asks for was finished in the outbox: the record is delivered as a card of documents."""
    repo = a_code_repository(git_bed, tmp_path / "repo")
    agent = _Writes({f"{OUTBOX}/{NEW_RECORD}": RECORD_TEXT})
    reviewer = _Reviewer()
    runner = _runner(repo, A_RECORD_AND_CODE_CARD, agent, reviewer, tmp_path)

    result = runner.run("#31")

    assert result.state is JobState.DOCUMENTS_READY, result.note
    assert result.delivers == DOCUMENTS
    assert runner._delivers_only_documents(), \
        "a later pause of this job would still push a branch for a card that has none"
    assert result.note.startswith("no code was written for this card, only its document"), \
        result.note
    assert result.documents == [DeliveredDocument(path=NEW_RECORD, text=RECORD_TEXT)]
    assert runner.forge.opened is None and not _on_the_origin(repo, result.branch)
    assert reviewer.read and f"+++ b/{NEW_RECORD}" in reviewer.read[0], \
        "the review did not read the document that was handed back"


def test_a_card_of_code_and_a_record_whose_outbox_is_a_link_is_held_not_called_empty(
        git_bed, context, tmp_path):
    """The outbox cannot be carried, read by the real box and the real reader: the card is held with
    the reason, never reported as a pass that changed nothing."""
    elsewhere = tmp_path / "another-products-docs"
    elsewhere.mkdir()

    class _Links(_Writes):
        def execute(self, *, sandbox, workspace, context):
            (Path(workspace.path) / OUTBOX).symlink_to(elsewhere, target_is_directory=True)
            return AgentRunResult(ok=True, summary="wrote it", cost_usd=0.01)

    repo = a_code_repository(git_bed, tmp_path / "repo")
    result = _runner(repo, A_RECORD_AND_CODE_CARD, _Links({}), _Reviewer(), tmp_path).run("#31")

    assert result.state is JobState.ON_HOLD, result.note
    assert "link" in result.note and "changed nothing" not in result.note
    assert not result.documents


def test_a_resumed_job_whose_pass_wrote_only_the_record_hands_the_record_back_too(
        git_bed, context, tmp_path):
    """The other exit of a pass that left the code as it found it: a job that started from a
    workspace mended before the builder's turn (`_started_from`) and wrote only the document."""
    repo = a_code_repository(git_bed, tmp_path / "repo")

    class _Mended(_Writes):
        def execute(self, *, sandbox, workspace, context):
            head = subprocess.run(["git", "-C", str(workspace.path), "rev-parse", "HEAD"],
                                  capture_output=True, text=True, check=True).stdout.strip()
            self.runner._started_from = head
            return super().execute(sandbox=sandbox, workspace=workspace, context=context)

    agent = _Mended({f"{OUTBOX}/{NEW_RECORD}": RECORD_TEXT})
    runner = _runner(repo, A_RECORD_AND_CODE_CARD, agent, _Reviewer(), tmp_path)
    agent.runner = runner

    result = runner.run("#31")

    assert result.state is JobState.DOCUMENTS_READY, result.note
    assert [d.path for d in result.documents] == [NEW_RECORD]


def test_the_same_card_in_a_repository_that_ignores_the_outbox_hands_the_record_back_too(
        git_bed, context, tmp_path):
    """…and the commit that precedes that verdict does not fail for where the outbox is."""
    repo = a_code_repository(git_bed, tmp_path / "repo")
    (repo / ".git" / "info" / "exclude").write_text(f"{OUTBOX}/\n")
    agent = _Writes({f"{OUTBOX}/{NEW_RECORD}": RECORD_TEXT})
    runner = _runner(repo, A_RECORD_AND_CODE_CARD, agent, _Reviewer(), tmp_path)

    result = runner.run("#31")

    assert result.state is JobState.DOCUMENTS_READY, result.note
    assert [d.path for d in result.documents] == [NEW_RECORD]


def test_a_card_of_code_and_a_record_that_wrote_nothing_still_delivered_nothing(
        git_bed, context, tmp_path):
    repo = a_code_repository(git_bed, tmp_path / "repo")
    runner = _runner(repo, A_RECORD_AND_CODE_CARD, _Writes({}), _Reviewer(), tmp_path)

    result = runner.run("#31")

    assert result.state is JobState.NEEDS_REFINEMENT and "changed nothing" in result.note
    assert result.documents == []


def test_a_card_of_code_and_a_record_that_wrote_a_document_nothing_may_file_is_held_not_dropped(
        git_bed, context, tmp_path):
    repo = a_code_repository(git_bed, tmp_path / "repo")
    agent = _Writes({f"{OUTBOX}/requirements/0009-sneaky.md": "text\n"})
    result = _runner(repo, A_RECORD_AND_CODE_CARD, agent, _Reviewer(), tmp_path).run("#31")
    assert result.state is JobState.ON_HOLD and "may not be filed" in result.note


def test_a_card_of_code_and_a_record_whose_pass_changed_code_still_opens_its_pull_request(
        git_bed, context, tmp_path):
    repo = a_code_repository(git_bed, tmp_path / "repo")
    agent = _Writes({f"{OUTBOX}/{NEW_RECORD}": RECORD_TEXT, "src/history.py": "DAYS = 7\n"})
    result = _runner(repo, A_RECORD_AND_CODE_CARD, agent, _Reviewer(), tmp_path).run("#31")
    assert result.state is JobState.PR_OPEN, result.note
    assert result.delivers == BOTH
