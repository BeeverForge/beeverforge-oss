# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.contracts import AgentRunResult
from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import FactoryBoard, Project, ProviderRef
from beeverforge.ops import impediment
from beeverforge.product import board as board_module
from beeverforge.product.config import ProductLink
from beeverforge.product.corpus import Corpus, Requirement
from beeverforge.product.loader import ProductContext
from beeverforge.product.module import ProductModule, _with_criteria
from beeverforge.product.triage import Ticket

DOCS = "acmecorp/acme-books-documentation"


COMMIT = "c0ebc3c6620a1f"


ADMIN, OUTSIDER = "U0ADMIN", "U0RANDOM"


#: where the requirement files live INSIDE the documentation repo. Not "requirements": a directory
#: that happens to be the default would let a bare filename pass every assertion here.
REQUIREMENTS_DIR = "requisitos"


#: the thirteen that outlived REQ-0004 (issue #17), plus the pair that had to be merged (issue #3)
ORPHANS = [510, *range(512, 524)]


def _card_body(*, objective: str, cites: int, criteria: list[str],
               out_of_scope: list[str] | None = None) -> str:
    """A card exactly as `issue_body` filed it — the shape the repair has to recognise."""
    from beeverforge.product.authoring import issue_body
    from beeverforge.product.role import IssueDraft

    return issue_body(IssueDraft(objective=objective, acceptance_criteria=criteria,
                                 out_of_scope=out_of_scope or [], cites=cites),
                      requirement_path=f"{REQUIREMENTS_DIR}/{cites:04d}-conferencia-de-notas.md",
                      docs_repo=DOCS, commit=COMMIT)


def _corpus() -> Corpus:
    """0002 → 0004 → 0006, plus one abandoned text with nothing behind it — and 0008 → 0009, the
    supersession that is only half decided.

    0009 is the shape `propose_requirement` writes and the recovery sweep merges: the replacement
    lands as `proposed` and stamps `superseded-by` on its predecessor IN THE SAME COMMIT, hours
    before anybody has agreed to it. Paths are bare filenames because that is what the corpus reads
    off disk (`corpus._read`); the directory lives on the context."""
    return Corpus(requirements=[
        Requirement(number=2, slug="conferencia", path="0002-conferencia.md", title="Conferência",
                    status="superseded", superseded_by=4),
        Requirement(number=4, slug="conferencia-de-notas", path="0004-conferencia-de-notas.md",
                    title="Conferência de notas", status="superseded", superseded_by=6),
        Requirement(number=5, slug="abandonado", path="0005-abandonado.md", title="Abandonado",
                    status="dropped"),
        Requirement(number=6, slug="conferencia-de-notas", path="0006-conferencia-de-notas.md",
                    title="Conferência de notas", status="accepted",
                    body="# REQ-0006 — Conferência de notas\n\n## What must be true\n\n"
                         "- [ ] todo aviso diz o que fazer a seguir\n"),
        Requirement(number=8, slug="fecho-mensal", path="0008-fecho-mensal.md",
                    title="Fecho mensal", status="superseded", superseded_by=9),
        Requirement(number=9, slug="fecho-mensal", path="0009-fecho-mensal.md",
                    title="Fecho mensal", status="proposed",
                    body="# REQ-0009 — Fecho mensal\n\n## What must be true\n\n"
                         "- [ ] o fecho sai no dia 5\n"),
    ])


class _Board:
    """The client's board, as `read_board` reports it — and as writes change it.

    Bodies live HERE rather than in each test because the idempotency claim is only worth something
    if the second read sees what the first run wrote."""

    def __init__(self) -> None:
        self.tickets: dict[int, Ticket] = {}
        self.error = ""
        for n in ORPHANS:
            # #512 also carries what REQ-0004 said was NOT to be touched. `issue_body` files that
            # section in English; `refine` writes the same one in pt-BR (#606 below). Both are read
            # by the executor under the rule that nothing may go beyond the requirement.
            self._add(n, f"Frente {n}",
                      _card_body(objective=f"o pedaço {n}", cites=4,
                                 criteria=[f"o pedaço {n} funciona"],
                                 out_of_scope=["não mexer no fecho mensal"] if n == 512 else []))
        # the duplicate pair: #288 predates every requirement and cites nothing
        self._add(288, "Conferência de notas de entrada",
                  "## Objective\n\nConferir as notas de entrada, escrito à mão por gente.\n")
        self._add(511, "Check inbound invoices",
                  _card_body(objective="o mesmo que o #288", cites=4, criteria=["confere"]))
        # a card whose requirement was ABANDONED — nothing took its place, so nothing to point at
        self._add(600, "Frente antiga", _card_body(objective="x", cites=5, criteria=["y"]))
        # already closed: a closed card executes nothing
        self._add(601, "Frente entregue", _card_body(objective="x", cites=4, criteria=["y"]),
                  state="closed")
        # the oldest chain — this is what catches a successor read one hop at a time
        self._add(602, "Frente de 2026", _card_body(objective="x", cites=2, criteria=["y"]))
        # a retired number MENTIONED in prose, cited nowhere: somebody explaining themselves
        self._add(603, "Conversa antiga",
                  "## Objective\n\nIsto veio do REQ-0004 originalmente, mas hoje é outra coisa.\n")
        # and one that cites the LIVE requirement while still talking about the old one
        self._add(604, "Frente atual",
                  _card_body(objective="substitui o que o REQ-0004 pedia", cites=6,
                             criteria=["z"]))
        # cites a requirement whose replacement exists but has NOT been agreed to yet
        self._add(605, "Fecho mensal", _card_body(objective="fechar o mês", cites=8,
                                                  criteria=["o fecho sai"]))
        # refined by the platform: `refine` writes its criteria in pt-BR, under its own heading
        self._add(606, "Frente refinada", _with_criteria(
            "## Objective\n\nconferir o lote do dia, escrito por gente.\n",
            {"criteria": ["o lote fecha sem sobra"], "questions": [],
             "out_of_scope": ["não mexer no fecho mensal"]}, agent="Nina"))
        # the same writer's THIRD section: what it could not determine about the text the card
        # followed then, and the line signing the criteria as read off the card's own description
        self._add(607, "Frente refinada com perguntas", _with_criteria(
            "## Objective\n\nfechar o mês, escrito por gente.\n",
            {"criteria": ["o fecho sai no prazo"], "out_of_scope": [],
             "questions": ["Qual o prazo do fechamento mensal?"]}, agent="Nina"))

    def _add(self, number: int, title: str, body: str, *, state: str = "open") -> None:
        self.tickets[number] = Ticket(number=number, title=title, body=body, state=state,
                                      column="Backlog")

    def read(self, project, *, token=None, limit=300, fresh=False):
        if self.error:
            return [], self.error
        return list(self.tickets.values()), ""


class _Thread(list):
    """The comments posted, as a list the tests inspect, and callable as the port reads them."""

    def __call__(self, ref, *, limit=0):
        from beeverforge.adapters.tracker.base import TicketComment
        return [TicketComment(author="Nina", body=b) for r, b in self if r == ref]


class _Tracker:
    """The tracker at the production seam, recording what was asked of it."""

    def __init__(self, *, breaks: str = "") -> None:
        self.closed: list[tuple[str, str]] = []
        self.comments: list[tuple[str, str]] = _Thread()
        self.bodies: list[tuple[str, str]] = []
        self.titles: list[tuple[str, str]] = []
        self.breaks = breaks
        self.board: _Board | None = None

    def get_ticket(self, ref: str):
        """The card as the board holds it — what the card's door reads before it closes one
        (ADR-0055): absent is `KeyError`, the port's own shape for a card that is not there."""
        n = int(str(ref).lstrip("#"))
        if self.board is None or n not in self.board.tickets:
            raise KeyError(ref)
        return self.board.tickets[n]

    def close_ticket(self, ref: str, reason: str, *, delivered: bool = True) -> None:
        self._maybe_break("close")
        self.closed.append((ref, reason))
        if self.board is not None:
            n = int(ref.lstrip("#"))
            self.board.tickets[n] = self.board.tickets[n].model_copy(update={"state": "closed"})

    def comment(self, ref: str, body: str) -> None:
        self._maybe_break("comment")
        self.comments.append((ref, body))

    def update_body(self, ref: str, body: str) -> None:
        self._maybe_break("update")
        self.bodies.append((ref, body))
        if self.board is not None:
            n = int(ref.lstrip("#"))
            self.board.tickets[n] = self.board.tickets[n].model_copy(update={"body": body})

    def update_title(self, ref: str, title: str) -> None:
        self._maybe_break("rename")
        self.titles.append((ref, title))
        if self.board is not None:
            n = int(ref.lstrip("#"))
            self.board.tickets[n] = self.board.tickets[n].model_copy(update={"title": title})

    def _maybe_break(self, op: str) -> None:
        if self.breaks == op:
            raise RuntimeError(f"the forge refused to {op}")


class _FactoryTracker(_Tracker):
    """The FACTORY's board — where impediments go. Never the client's (ADR-0027)."""

    def __init__(self) -> None:
        super().__init__()
        self.tickets: dict[str, str] = {}
        self.created: list[tuple[str, str]] = []
        self._next = 900

    def find_ticket(self, *, title: str):
        return self.tickets.get(title)

    def create_ticket(self, *, title: str, body: str) -> str:
        # the factory's board runs on the same App quota as the client's, so it refuses for the
        # same reasons — a double that always accepts cannot show what a refusal costs
        self._maybe_break("create")
        self._next += 1
        self.tickets[title] = f"#{self._next}"
        self.created.append((title, body))
        return f"#{self._next}"

    def get_ticket(self, ref: str):
        """What the card's door reads before it closes one (#414): open while it is filed here."""

        held = f"#{str(ref).lstrip('#')}" in self.tickets.values()
        return SimpleNamespace(title="", raw="", state="open" if held else "closed")

    def close_ticket(self, ref: str, reason: str, *, delivered: bool = True) -> None:
        ref = f"#{str(ref).lstrip('#')}"        # the door names a card by its canonical ref
        self.closed.append((ref, reason))
        for title, r in list(self.tickets.items()):
            if r == ref:
                del self.tickets[title]

    def add_label(self, ref: str, label: str) -> None:
        pass

    def set_assignees(self, ref: str, logins: list[str]) -> None:
        pass


class _Harness:
    """The agent. Records every prompt, so a test can prove what the model was actually given."""

    name = "recording"

    def __init__(self, answer: str = "{}") -> None:
        self.prompts: list[str] = []
        self.answer = answer

    def ask(self, *, sandbox, workspace, prompt, phase="ask"):
        self.prompts.append(prompt)
        return AgentRunResult(ok=True, summary=self.answer)


def _project() -> Project:
    return Project(
        name="books", repo_path="/work/books",
        factory_board=FactoryBoard(
            tracker=ProviderRef(kind="github", repo="AcmeCorp/beeverforge"),
            supervisor="aliceferreira"),
        product=ProductConfig(docs_repo=DOCS, channel_id="C1", admins=[ADMIN],
                              agent_name="Nina"))


@pytest.fixture(autouse=True)
def _isolate():
    """`impediment._LAST` and the board snapshot are process-global by design — the first is what
    stops one forge call per client message. A suite whose result depends on file order proves
    nothing."""
    impediment._LAST.clear()
    board_module.forget_board()
    yield
    impediment._LAST.clear()
    board_module.forget_board()


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A module wired to a fake board, a fake tracker and a fake factory board — everything else is
    the real thing."""
    board, tracker, factory = _Board(), _Tracker(), _FactoryTracker()
    tracker.board = board
    monkeypatch.setattr(board_module, "read_board", board.read)
    monkeypatch.setattr(impediment, "_tracker_for", lambda project, tracker=None: factory)

    def _build(answer: str = "{}", *, breaks: str = ""):
        tracker.breaks = breaks
        ctx = ProductContext(
            link=ProductLink(active=True, docs_repo=DOCS, kind="ok", reason="fine"),
            corpus=_corpus(), docs_path=str(tmp_path), docs_commit=COMMIT,
            requirements_dir=REQUIREMENTS_DIR)
        harness = _Harness(answer)
        mod = ProductModule(_project(), context=ctx, agent=harness, tracker=tracker)
        return mod, harness

    _build.board = board          # type: ignore[attr-defined]
    _build.tracker = tracker      # type: ignore[attr-defined]
    _build.factory = factory      # type: ignore[attr-defined]
    return _build


_ALIGNED = ('{"criteria": ["todo aviso diz o que fazer a seguir", "o total confere"], '
            '"out_of_scope": [], "questions": ["quem assina o aviso?"]}')


#: what the model returns for a card that says nothing about when it would be done
_REFINED = ('{"criteria": ["o lote fecha sem sobra"], "out_of_scope": [], '
            '"questions": ["quem confere o total?"]}')
