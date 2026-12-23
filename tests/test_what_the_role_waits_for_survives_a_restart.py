# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import json
import time
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.product import cards, staging, waiting
from tests.the_chat_turn import chat_turn

ADMIN = "U1"


KEY = "C0PROD"


NAME = "books"


LANG = "pt-BR"


GESTURE = "pode criar um card novo e siga para a correção"


CORRECTION = "não, é na tela de configurações"


ASK = "Em qual altura de tela isso acontece?"


ANSWER = "acontece com 646 px de altura"


PLAIN = "Certo, entendi."


GOOD = {
    "title": "Página inicial: botão Criar e dica fora da vista em telas baixas",
    "objective": "O botão Criar e a dica continuam alcançáveis em telas de pouca altura.",
    "description": "Com a janela a cerca de 646 px de altura, a caixa de texto da página inicial "
                   "empurra a dica e o botão Criar para fora da área visível, e a página não "
                   "rola.",
    "done_when": ["Com 646 px de altura, o botão Criar e a dica ficam visíveis ou alcançáveis "
                  "por rolagem"],
    "out_of_scope": [], "related": [], "source_quote": "", "questions": [],
}


#: the card the correction asks for — another title, so the two proposals are two tokens
OTHER = {**GOOD, "title": "Configurações: botão Salvar fora da vista em telas baixas",
         "objective": "O botão Salvar das configurações continua alcançável em telas baixas.",
         "description": "Com a janela a cerca de 646 px de altura, a tela de configurações "
                        "empurra o botão Salvar para fora da área visível, e a página não rola."}


def _project() -> Project:
    return Project(name=NAME, repo_path="/t", language=LANG,
                   tracker=ProviderRef(kind="github", repo="a/b"),
                   forge=ProviderRef(kind="github", repo="a/b"),
                   product=ProductConfig(docs_repo="a/docs", channel_id=KEY,
                                         admins=[ADMIN], agent_name="Nina"))


def _verdict(level: int, ask: str = "") -> str:
    rubric = cards.load_rubric()
    return json.dumps({"scores": {c.id: level for c in rubric.criteria}, "evidence": {},
                       "critical": [], "findings": ["say at which height the page breaks"]
                       if level < 4 else [], "ask": ask})


class _Role:
    """The product role with its model calls scripted — and only those: `compose_card` runs the
    shipped card loop, and the yes reaches `file_ticket` through the shipped confirmation."""

    def __init__(self, *drafts: dict, blocks: int = 0):
        self.drafts = list(drafts)
        self.prompts: list[str] = []
        self.verdicts = [_verdict(2, ASK)] * blocks
        self.answered = 0
        self.composed: list[dict] = []
        self.filed: list[dict] = []

    def _draft(self, prompt: str):
        self.prompts.append(prompt)
        return self.drafts.pop(0) if self.drafts else None

    def _judge(self, prompt: str) -> str:
        return self.verdicts.pop(0) if self.verdicts else _verdict(5)

    def settle_acceptance(self, text):
        return None

    def close_decisions_answered(self, *, channel=""):
        return 0

    def confirmed(self, reply, *, proposal):
        return "neither"

    def context(self):
        return SimpleNamespace(available=True, reason="")

    def answer(self, question, *, context="", conversation="", **_):
        self.answered += 1
        card = question in (GESTURE, CORRECTION)
        return SimpleNamespace(ok=True, is_ticket=card,
                               ticket_title=(GOOD if question == GESTURE else OTHER)["title"],
                               is_defect=False, is_request=False, decisions=[], gesture="",
                               text="Abro o cartão." if card else PLAIN, violates=None)

    def compose_card(self, **kw):
        self.composed.append(kw)
        return cards.compose(draft=self._draft, judge=self._judge, rubric=cards.load_rubric(),
                             template=cards.load_template(kind=kw.get("kind", "ticket"),
                                                          language=kw.get("language")), **kw)

    def file_ticket(self, *, title, described, reported_by, source="", card=""):
        self.filed.append({"title": title, "card": card})
        return SimpleNamespace(ok=True, ref="#77", url="https://forge/x/77", detail="",
                               existed=False)


def _say(role: _Role, text: str) -> str:
    return str(chat_turn(_project(), text=text, user=ADMIN, thread=KEY, module=role))


@contextmanager
def _past_every_deadline():
    """This process's clock, moved past every deadline a wait was given — and back."""
    real = {module: module.time for module in (staging, cards, waiting)}
    later = time.time() + staging.PROPOSAL_TTL_SECONDS + 60
    clock = SimpleNamespace(time=lambda: later, monotonic=time.monotonic)
    try:
        for module in real:
            module.time = clock
        yield
    finally:
        for module, was in real.items():
            module.time = was


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    """The real SQLite store, in this test's own directory — the deployment's shared record."""
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    cards._OPEN.clear()
    yield
    cards._OPEN.clear()
