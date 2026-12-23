"""A product a session of the product role works on: a real `ProductModule` over a real context
repository (served by the git bed, pushed to and cloned from), the local board, and the record of
a conversation the desk reads what the person said from.

NOT A TEST FILE, so no shard owns it: the test files of the role's tools import it from here.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from beeverforge.memory import transcript
from beeverforge.roles import places
from beeverforge.roles.desk import Desk, Said
from beeverforge.roles.hands import Hands
from beeverforge.roles.product_tools import for_the_tech_lead
from beeverforge.roles.tools import PARTS as TOOLS
from tests import the_git_bed

#: the record's own writer, kept before a test stands anything in for it
_record = transcript.record

ADMIN = "ana"
OUTSIDER = "bruno"
ROOM = "room"
NOON = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)

def a_requirement_agreed() -> str:
    """REQ-0001 as the platform writes a requirement, flipped to agreed the way an acceptance does
    it, so that decisions can be written into it."""
    from beeverforge.product.authoring import render_requirement
    from beeverforge.product.role import RequirementDraft

    text = render_requirement(RequirementDraft(
        title="Seed", why="A requirement that is already agreed, so the product has one.",
        must_be_true=["the seed holds"]), number=1)
    return (text.replace("**Status:** proposed", "**Status:** accepted")
            .replace("**Asked by:** unrecorded", f"**Asked by:** {ADMIN}")
            .replace("**Date:** unrecorded", "**Date:** 2026-01-01"))


#: the project's own checks: one that runs tests, so a card proven by a test can be built
MANIFEST = ("version: 1\nsetup: []\nvalidate:\n  test: \"true\"\n")


@dataclass
class Session:
    """What a test drives: the project, the conversation's record, and a desk per message."""

    project: object
    root: Path
    rows: list[dict] = field(default_factory=list)
    clock: datetime = NOON
    #: what the model that reads confirmations answers, and what it was asked: (message, what would
    #: be done, what they had been told). None asks the real reading
    verdict: str | None = "approve"
    judged: list[tuple[str, str, str]] = field(default_factory=list)

    def wrote(self, text: str, *, person: str = ADMIN, at: datetime | None = None,
              conversation: str = ROOM) -> datetime:
        """The person's message, as the platform recorded it on arrival."""
        at = at or self.tick()
        self.rows.append({"ticket": conversation, "role": "person", "ts": at.isoformat(),
                          "extra": {"text": text, "actor": person}})
        return at

    def told(self, text: str, *, conversation: str = ROOM) -> None:
        """What the person read here: a reply of the role's, or a line of the platform's."""
        self.rows.append({"ticket": conversation, "role": "agent", "ts": self.tick().isoformat(),
                          "extra": {"text": text}})

    def board(self) -> list:
        """Every card of the board, in the order of their numbers."""
        rows, error = self.desk().module(fresh=True)._read_board(whole=True)
        assert not error, error
        return sorted(rows, key=lambda t: int(t.number))

    def tick(self, seconds: int = 60) -> datetime:
        self.clock += timedelta(seconds=seconds)
        return self.clock

    def desk(self, *, turn: str = "m1", person: str = ADMIN, message: Said | None = None,
             conversation: str = ROOM) -> Desk:
        return Desk(self.project, person=person, conversation=conversation, turn=turn,
                    home=places.home(self.project, conversation),
                    shelf=places.shelf(self.project), message=message, now=lambda: self.clock)

    def yes(self, desk: Desk, said: str = "yes") -> tuple[Desk, dict | None]:
        """The reply of `desk`'s turn goes out, and this person's next message is `said`: `(the
        desk of that message, what `confirm` answered)`, as the role does on a message that is a
        yes: it calls `confirm` with the ids that wait. None when nothing waited."""
        from beeverforge.roles import waiting

        waiting.mark_shown(self.project, desk.turn, self.clock.timestamp())
        self.told("It is in front of you.", conversation=desk.conversation)
        self.wrote(said, person=desk.person, conversation=desk.conversation)
        after = self.desk(turn=f"{desk.turn}-yes", person=desk.person,
                          conversation=desk.conversation)
        ids = [r["id"] for r in waiting.waiting(self.project, desk.person, desk.conversation)]
        if not ids:
            return after, None
        text, _refused = self.call(after, "confirm", which=ids)
        return after, {"outcome": "done" if ": DONE." in text and "FAILED" not in text else "failed",
                       "said": text}

    def hands(self, desk: Desk) -> Hands:
        return Hands(TOOLS, desk)

    def call(self, desk: Desk, name: str, **given) -> tuple[str, bool]:
        """A tool called as the role calls it: through the hands, so what is recorded is."""
        tool = next(t for t in (*TOOLS, *_THE_TECH_LEADS) if t.name == name)
        return self.hands(desk).call(tool, with_a_short_text(name, given))


def with_a_short_text(name: str, given: dict) -> dict:
    """A proposal needs the short text the chat shows (`in_short`): a test that is about
    something else gets the title as it."""
    return given


git_bed = the_git_bed.git_bed

#: the tools only a project whose Tech Lead writes the cards is given
_THE_TECH_LEADS = tuple(t for t in for_the_tech_lead(TOOLS) if t.name == "prepare_the_work")


def a_session(tmp_path, monkeypatch, git_bed, *, admins=(ADMIN,)) -> Session:
    """The product `acme`: its context repository holds one agreed requirement, its board is the
    local one, and the person `ana` may agree (unless `admins` says otherwise)."""
    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    # NO ENGINE IN THE BED: no job is running, which a test that puts one there says otherwise
    monkeypatch.setattr("beeverforge.product.parked._jobs", lambda: [])
    for key, value in (("GIT_AUTHOR_NAME", "t"), ("GIT_AUTHOR_EMAIL", "t@t"),
                       ("GIT_COMMITTER_NAME", "t"), ("GIT_COMMITTER_EMAIL", "t@t")):
        monkeypatch.setenv(key, value)
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.product.board import forget_board
    from beeverforge.registry import ProjectRegistry

    code = the_git_bed.a_repository_with_files(
        git_bed, tmp_path / "code", {".beeverforge/project.yaml": MANIFEST, "app.py": "x = 1\n"})
    docs = the_git_bed.a_bare_origin(
        git_bed, _context_files(tmp_path / "context-files"), tmp_path / "forge")
    # WHERE THE LOCAL FORGE KEEPS A CONTEXT REPOSITORY of the installation: a bare repository
    # that is cloned from and pushed to, like any other
    from beeverforge import namespace

    kept = Path(namespace.operator_path("context/acme/docs.git"))
    kept.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(docs, kept)
    registry = ProjectRegistry()
    registry.add(Project(name="acme", repo_path=str(code), language="en", lane=1,
                         tracker=ProviderRef(kind="local", repo="acme", options={}),
                         product=ProductConfig(docs_repo="acme/docs", admins=list(admins))))
    project = registry.get("acme")
    LocalBoardSetup().create(project=project, owner="", title="acme", token=None)
    forget_board()
    session = Session(project=project, root=tmp_path / "session")
    monkeypatch.setattr(transcript, "rows_of", lambda project, thread: [
        r for r in session.rows if r["ticket"] == thread])
    from beeverforge.product.module import ProductModule

    reads = ProductModule.confirmed

    def confirmed(self, reply, *, proposal, told="", ordered=False):
        if session.verdict is None:
            return reads(self, reply, proposal=proposal, told=told, ordered=ordered)
        session.judged.append((reply, proposal, told))
        return session.verdict

    monkeypatch.setattr(ProductModule, "confirmed", confirmed)
    return session


def _context_files(where: Path) -> Path:
    (where / "requirements").mkdir(parents=True)
    (where / ".beeverforge").mkdir()
    (where / ".beeverforge" / "product.yaml").write_text("product: acme\nsources:\n  - acme\n")
    (where / "requirements" / "0001-seed.md").write_text(a_requirement_agreed())
    return where


@pytest.fixture
def session(tmp_path, monkeypatch, git_bed):
    from beeverforge.product.board import forget_board

    made = a_session(tmp_path, monkeypatch, git_bed)
    yield made
    forget_board()


@pytest.fixture
def said(monkeypatch) -> list[dict]:
    """What reached the door everything the platform says by itself goes through."""
    from beeverforge.product import door as transport

    heard: list[dict] = []
    monkeypatch.setattr(transport, "announce_now", lambda project, **kw: heard.append(kw) or True)
    return heard
