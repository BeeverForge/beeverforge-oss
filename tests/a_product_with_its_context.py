"""A product with a context repository, a code repository and a card that cites its requirement —
what the tests of the product's material drive a real `JobRunner` with.

NOT A TEST FILE, so no shard owns it: CI splits the unit run by whole test files, and "a shard never
imports a file another shard owns" (CONTRIBUTING.md, "The shard table"). The test files of the
product's material import it from here.

THE REPOSITORIES COME FROM THE BED (`tests/the_git_bed.py`), never from a `git init` here: the
context repository is `fixtures/the_builder_has_the_product/context` served as one commit, and one
more commit on top rewrites the requirement — so the commit a card pins and the head differ, and a
test can tell which one the builder was lent. The code repository is a clone of a bare origin of
`fixtures/the_builder_has_the_product/code`, so a job's push is real.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

from beeverforge.adapters.tracker.parse import parse_ticket_body
from beeverforge.contracts import JobState, Ticket
from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project
from beeverforge.product.authoring import issue_body
from beeverforge.product.role import IssueDraft
from tests import the_git_bed

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "the_builder_has_the_product"
CONTEXT = FIXTURE / "context"
CODE = FIXTURE / "code"

DOCS_REPO = "acme/shop-context"
REQUIREMENT_PATH = "requirements/0011-map-the-rules-to-the-inputs.md"
#: The requirement as the card pinned it, and the words the commit after the pin put in its place.
REQUIREMENT_AT_THE_PIN = (CONTEXT / REQUIREMENT_PATH).read_text()
REWRITTEN = "This wording was written after the card was opened."


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                          check=True).stdout.strip()


@dataclass(frozen=True)
class Context:
    path: Path
    #: the commit the card pins (the fixture as served) and the head after one more commit
    pin: str
    head: str


def a_context_repository(git_bed, dest: Path) -> Context:
    """The product's context repository at `dest`, two commits on `main`."""
    repo = the_git_bed.a_served_tree(git_bed, CONTEXT, dest)
    pin = _git(repo, "rev-parse", "HEAD")
    (repo / REQUIREMENT_PATH).write_text(REQUIREMENT_AT_THE_PIN + "\n" + REWRITTEN + "\n")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgSign=false",
         "commit", "-qam", "the requirement, reworded")
    return Context(path=repo, pin=pin, head=_git(repo, "rev-parse", "HEAD"))


def a_code_repository(git_bed, dest: Path) -> Path:
    """A checkout of the product's code at `dest`, whose `origin` is a bare repository beside it."""
    origin = the_git_bed.a_bare_origin(git_bed, CODE, dest.parent / f"{dest.name}-forge")
    subprocess.run(["git", "clone", "-q", str(origin), str(dest)], capture_output=True, check=True)
    return dest


def a_project(where: Path, *, docs_repo: str = DOCS_REPO, name: str = "shop") -> Project:
    """A registered project whose product names `docs_repo` as its context repository."""
    return Project(name=name, repo_path=str(where),
                   tracker={"kind": "github", "repo": "acme/shop"},
                   product=ProductConfig(docs_repo=docs_repo) if docs_repo else None)


def the_forge_serves(monkeypatch, context: Path) -> None:
    """Every clone URL the forge registry answers is the local context repository."""
    monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for",
                        lambda project, repo="", *, token=None: str(context))


def a_card(*, pin: str = "", ref: str = "#21", title: str = "Map the rules to the inputs",
           objective: str = "The pricing team sees which input each eligibility rule reads.",
           criteria: tuple[str, ...] = ("Every rule of the catalogue is mapped to its inputs.",),
           docs_repo: str = DOCS_REPO, requirement_path: str = REQUIREMENT_PATH,
           cites: int | None = 11, deliverable: str = "code") -> Ticket:
    """A card as the factory writes it — its body rendered by `authoring.issue_body`, so the
    Source section is the one the writer writes — and read back by the tracker's parser."""
    draft = IssueDraft(title=title, objective=objective, acceptance_criteria=list(criteria),
                       cites=cites, deliverable=deliverable)
    body = issue_body(draft, requirement_path=requirement_path, docs_repo=docs_repo, commit=pin)
    return parse_ticket_body(id=ref, title=title, body=body, repo="acme/shop")


class Tracker:
    """The card's door, recording what the run said and did on it."""

    def __init__(self, ticket: Ticket) -> None:
        self.ticket = ticket
        self.states: list[JobState] = []
        self.comments: list[str] = []
        self.labels: set[str] = set()

    def get_ticket(self, ref: str) -> Ticket:
        return self.ticket

    def set_state(self, ref, state, reason=None, *, needs_person=None) -> None:
        self.states.append(state)

    def comment(self, ref: str, body: str) -> None:
        self.comments.append(body)

    def assignees(self, ref: str) -> list[str]:
        return []

    def set_assignees(self, ref: str, logins: list[str]) -> None:
        pass

    def add_label(self, ref: str, label: str) -> None:
        self.labels.add(label)

    def remove_label(self, ref: str, label: str) -> None:
        self.labels.discard(label)


class Forge:
    """A forge that opens one pull request and records it; the push goes to the bare origin."""

    def __init__(self) -> None:
        self.opened: dict | None = None

    def push_remote(self) -> str | None:
        return None

    def open_pr(self, *, head: str, base: str, title: str, body: str) -> str:
        self.opened = {"head": head, "base": base, "title": title, "body": body}
        return "https://forge/pr/1"

    def review_pr(self, *, pr: str, event: str, body: str) -> None:
        pass

    def request_reviewers(self, *, pr: str, reviewers: list[str]) -> None:
        pass

    def merge_pr(self, *, pr: str) -> None:
        pass

    def pr_merged(self, *, pr: str) -> bool:
        return False

    def pr_status(self, *, pr: str) -> str:
        return "open"

    def auto_merge_armed(self, *, pr: str):
        """Nothing is ever armed here (`forge.base.arming_of`); a forge that could not say would
        hold every pass on its open pull request."""
        from beeverforge.adapters.forge.base import Arming

        return Arming(armed=False)

    def pr_body(self, *, pr: str, repo: str = "") -> str | None:
        return (self.opened or {}).get("body")

    def set_pr_body(self, *, pr: str, body: str, repo: str = "") -> bool:
        self.opened = {**(self.opened or {}), "body": body}
        return True


def a_runner(repo: Path, ticket: Ticket, agent, tmp_path: Path, *, project=None, sandbox=None,
             events=None, validate: dict | None = None):
    """A real `JobRunner` over `repo`, in a real worktree box, with `agent` as the builder."""
    from beeverforge.adapters.sandbox import WorktreeSandbox
    from beeverforge.contracts import Manifest
    from beeverforge.observability import NullEventSink
    from beeverforge.orchestrator import JobRunner

    return JobRunner(tracker=Tracker(ticket), forge=Forge(), agent=agent,
                     sandbox=sandbox or WorktreeSandbox(root=tmp_path / "wt"),
                     manifest=Manifest(validate=validate or {"test": "true"}), repo_path=repo,
                     reviewer=None, events=events or NullEventSink(), project=project)


def pushed_paths(repo: Path, branch: str) -> list[str]:
    """The files the job's branch changed against `main`, as pushed to the origin."""
    origin = _git(repo, "remote", "get-url", "origin")
    return [p for p in _git(Path(origin), "diff", "--name-only", f"main..{branch}").splitlines()
            if p]
