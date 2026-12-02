"""The world of #490: a context repository whose REQ-0001 was removed, and the cards and loops that
were filed from it.

Shared by the three files that prove #490's criteria. It imports only what the base already has,
so each file's tests run against the base code and fail there for the behaviour, not an import.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from beeverforge.contracts import AgentRunResult
from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project
from beeverforge.product.config import ProductLink
from beeverforge.product.corpus import Corpus, Requirement
from beeverforge.product.loader import ProductContext
from beeverforge.product.triage import Ticket

PROJECT = "portal"
#: the context repository's source tree: REQ-0001, the requirement the test then removes
CONTEXT = Path(__file__).parent / "fixtures" / "490-context"
OLD = "0001-old-portal.md"
NEW = "0001-new-thing.md"
NEW_TITLE = "Pay the invoice by card"
#: the commit the cards of the old REQ-0001 cite, as `issue_body` writes it (twelve characters)
FILED_AT = "abc123abc123"


def a_card(ref: str, *, cites: int = 1, path: str = OLD, state: str = "open",
           state_reason: str = "") -> Ticket:
    """A card as the breakdown files one: its `## Source` rendered by `issue_body` itself."""
    from beeverforge.product.authoring import issue_body
    from beeverforge.product.role import IssueDraft

    body = issue_body(IssueDraft(objective="List the invoices", acceptance_criteria=["listed"],
                                 cites=cites),
                      requirement_path=f"requirements/{path}", docs_repo="acme/docs",
                      commit=FILED_AT)
    return Ticket(number=ref, title=f"card {ref}", body=body, state=state,
                  state_reason=state_reason)


def the_new_corpus() -> Corpus:
    """The corpus after the old REQ-0001 was removed and a different requirement took its number."""
    return Corpus(requirements=[Requirement(number=1, slug="new-thing", path=NEW, title=NEW_TITLE,
                                            status="accepted")])


def memory(monkeypatch, tmp_path) -> None:
    """The ledger on the deployment's SQLite store, in this test's own directory."""
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))


class Harness:
    """The agent: records every prompt, answers `answer`."""

    name = "recording"

    def __init__(self, answer: str = "{}") -> None:
        self.prompts: list[str] = []
        self.answer = answer

    def ask(self, *, sandbox, workspace, prompt, phase="ask"):
        self.prompts.append(prompt)
        return AgentRunResult(ok=True, summary=self.answer)


def a_module(tmp_path, monkeypatch, *, corpus: Corpus | None = None, docs_path: str = "",
             cards: list[Ticket] | None = None, harness: Harness | None = None):
    """The product role's module over `corpus`, its context repository at `docs_path`, and a
    board holding `cards` — read through the module's one board read."""
    from beeverforge.product.module import ProductModule

    project = Project(name=PROJECT, repo_path=str(tmp_path),
                      product=ProductConfig(docs_repo="acme/docs", admins=["po"],
                                            agent_name="Nina"))
    ctx = ProductContext(link=ProductLink(active=True, docs_repo="acme/docs", kind="ok",
                                          reason="fine"),
                         corpus=corpus if corpus is not None else Corpus(),
                         docs_path=docs_path or str(tmp_path / "not-a-repository"),
                         docs_commit="def456def456def456", requirements_dir="requirements")
    module = ProductModule(project, context=ctx, agent=harness or Harness())
    board = list(cards or [])
    monkeypatch.setattr(module, "_read_board", lambda **_kw: (list(board), None))
    return module


def removed_in_history(git_bed, tmp_path) -> Path:
    """The context repository with REQ-0001 committed and then removed in a later commit."""
    from tests.the_git_bed import a_served_tree

    repo = a_served_tree(git_bed, CONTEXT, tmp_path / "context")
    run = {"cwd": repo, "capture_output": True, "check": True}
    subprocess.run(["git", "rm", "-q", f"requirements/{OLD}"], **run)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c",
                    "commit.gpgSign=false", "commit", "-qm", "start over"], **run)
    return repo
