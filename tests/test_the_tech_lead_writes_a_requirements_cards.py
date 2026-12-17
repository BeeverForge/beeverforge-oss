"""The Tech Lead writes the cards of a confirmed requirement; the product role writes none of them
(flow v2, lot 3 slice S3: #1013, #1021, #1020).

WHAT CHANGES, AND WHAT DOES NOT. The author of a requirement's breakdown is the tech-lead's
harness with its own instructions (`org_defaults/roles/techlead_cards.md`); the floor and the judge
are the ones of ADR-0054, and the judge stays on the reviewer's axis, so judge != author. A person's
own request or defect card stays with the product role. `cards.author: product` puts the project
back exactly where it was.

What is pinned here, seam by seam:

- the FLAG: both ways, and what each way asks;
- the BREAKDOWN on a small, a large and an ambiguous requirement, with a fake Tech Lead;
- the GUARD: no `create_ticket` anywhere in the package outside the checked writers;
- the DOCUMENT DELIVERABLE: not a card for the builder; the product role records it with the
  requirements through `propose`, and the person confirms;
- the ATTACHMENTS: filed at the first yes, the person told where, and the Tech Lead handed the text;
- the MANUAL-VERIFY QUESTION: asked once per card, yes and no, never started without it;
- the VETTER: handed the gates and the board, so readiness check (c) applies at writing time.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.contracts import AgentRunResult
from beeverforge.product import cards, readiness, staging, voice
from beeverforge.product.authoring import WriteResult
from tests import test_the_conversation_is_pinned as pinned
from tests.test_the_conversation_is_pinned import (
    ADMIN,
    CLIENT,
    DRAFTED,
    REQUEST,
    _Conversation,
    _Module,
    _project,
    _staged,
)
from tests.the_tree_read_once import parsed

#: the pinned conversation's own fixtures: the telemetry table and the loop ledger, in memory
table = pinned.table
ledger = pinned.ledger

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "beeverforge"

def _requirement():
    from tests.test_card_maintenance import _corpus

    return _corpus().by_number(6)


REQUIREMENT = _requirement()


# ── fakes ──────────────────────────────────────────────────────────────────────────────────────

class _Harness:
    """A model that answers every question with `answer`, recording what it was asked."""

    def __init__(self, name: str, answer: str = "{}") -> None:
        self.name, self.answer, self.prompts = name, answer, []

    def ask(self, *, sandbox, workspace, prompt, phase="ask"):
        self.prompts.append(prompt)
        return AgentRunResult(ok=True, summary=self.answer)


def _issues(*fronts: dict) -> str:
    return json.dumps({"issues": list(fronts)})


def _front(title: str, **kw) -> dict:
    return {"title": title, "objective": "Quem pede o relatório o recebe em CSV.",
            "acceptance_criteria": ["O CSV traz uma linha por lançamento do mês"],
            "proves_with": ["gate:test"], **kw}


class _Tracker:
    def __init__(self) -> None:
        self.filed: list[tuple[str, str, str]] = []
        self.bodies: dict[str, str] = {}

    @property
    def created(self) -> list[str]:
        return [title for _ref, title, _body in self.filed]

    def find_ticket(self, *, title: str):
        return None

    def create_ticket(self, *, title: str, body: str, **_kw) -> str:
        ref = f"#{700 + len(self.filed) + 1}"
        self.filed.append((ref, title, body))
        self.bodies[ref] = body
        return ref

    def update_body(self, ref: str, body: str) -> None:
        self.bodies[ref] = body

    def get_ticket(self, ref: str):
        return SimpleNamespace(title="", state="open", raw=self.bodies.get(ref, ""),
                               number=ref.lstrip("#"))

    def ticket_url(self, ref: str) -> str:
        return f"https://forge/a/b/issues/{ref.lstrip('#')}"


def _module(tmp_path, monkeypatch, *, product: _Harness, techlead: _Harness | None = None,
            project=None, tracker=None):
    """A real `ProductModule` over two fake models: what is handed, what is asked of each."""
    from beeverforge.product import module as module_
    from beeverforge.product.config import ProductLink
    from beeverforge.product.loader import ProductContext
    from beeverforge.product.module import ProductModule
    from tests.test_card_maintenance import COMMIT, DOCS, REQUIREMENTS_DIR, _corpus
    from tests.test_card_maintenance import _project as _row

    tracker = tracker or _Tracker()
    ctx = ProductContext(link=ProductLink(active=True, docs_repo=DOCS, kind="ok", reason="fine"),
                         corpus=_corpus(), docs_path=str(tmp_path), docs_commit=COMMIT,
                         requirements_dir=REQUIREMENTS_DIR)
    row = (project or _row()).model_copy(update={"language": "pt-BR"})
    mod = ProductModule(row, context=ctx, agent=product, techlead_agent=techlead,
                        tracker=tracker)
    monkeypatch.setattr(mod, "_workspace", lambda: (None, None))
    monkeypatch.setattr(mod, "_read_board", lambda **k: ([], ""))
    monkeypatch.setattr(mod, "_open_delivery", lambda *a, **k: None)
    monkeypatch.setattr(module_, "may_act", lambda *a, **k: True)
    return mod, tracker


def _with(project, **fields):
    from beeverforge.contracts.project import CardsConfig

    return project.model_copy(update={"cards": CardsConfig(**fields)})


# ── the flag ───────────────────────────────────────────────────────────────────────────────────

def test_the_author_of_a_requirements_cards_is_the_tech_lead_unless_the_project_says_otherwise():
    from beeverforge.contracts.project import Project

    assert cards.author_of(Project(name="a", repo_path="/t")) == "techlead"
    assert cards.author_of(_with(Project(name="a", repo_path="/t"), author="product")) == "product"
    assert cards.author_of(SimpleNamespace()) == "techlead", "a row with no `cards` is default"
    registry_row = Project.model_validate({"name": "a", "repo_path": "/t",
                                           "cards": {"author": "product"}})
    assert registry_row.cards.author == "product"
    with pytest.raises(ValueError):
        Project.model_validate({"name": "a", "repo_path": "/t", "cards": {"author": "nobody"}})


@pytest.mark.parametrize("author", ["techlead", "product"])
def test_each_value_of_the_flag_asks_its_own_model_with_its_own_instructions(
        tmp_path, monkeypatch, author):
    from beeverforge.adapters.agent.roles import role_prompt

    product, techlead = _Harness("po", _issues(_front("Exportar CSV"))), _Harness(
        "tl", _issues(_front("Exportar CSV")))
    mod, tracker = _module(tmp_path, monkeypatch, product=product, techlead=techlead)
    mod.project = _with(mod.project, author=author)

    results = mod.file_issues(REQUIREMENT, actor="<@U1>", tracker=tracker, board=None)

    asked, silent = (techlead, product) if author == "techlead" else (product, techlead)
    assert [r.ok for r in results] == [True] and tracker.created == ["Exportar CSV"]
    assert len(asked.prompts) >= 1 and not silent.prompts, (
        "the model that does not author the cards was asked for them")
    prompt = asked.prompts[0]
    own = role_prompt("techlead_cards" if author == "techlead" else "product")
    assert own.strip() and own.strip()[:200] in prompt
    other = role_prompt("product" if author == "techlead" else "techlead_cards")
    assert other.strip()[:200] not in prompt


def test_with_the_flag_on_the_product_the_breakdown_keeps_its_instructions_as_they_were(
        tmp_path, monkeypatch):
    product = _Harness("po", _issues(_front("Exportar CSV")))
    mod, tracker = _module(tmp_path, monkeypatch, product=product, techlead=_Harness("tl"))
    mod.project = _with(mod.project, author="product")

    mod.file_issues(REQUIREMENT, actor="<@U1>", tracker=tracker, board=None)

    assert "Each issue is **one cohesive, independent, testable outcome**" in product.prompts[0]


def test_the_redraft_of_a_card_the_floor_refuses_is_the_tech_leads_not_the_product_roles(
        tmp_path, monkeypatch):
    bad = _front("Exportar CSV", acceptance_criteria=[])
    good = _front("Exportar CSV")
    techlead = _Harness("tl", _issues(bad))
    product = _Harness("po", json.dumps({k: good[k] for k in
                                         ("title", "objective", "acceptance_criteria")}))
    mod, tracker = _module(tmp_path, monkeypatch, product=product, techlead=techlead)
    # the redraft answers with the card, as `cards.as_json` reads it
    techlead.answers = [_issues(bad), json.dumps(good)]
    seen = []

    def ask(*, sandbox, workspace, prompt, phase="ask"):
        seen.append(prompt)
        return AgentRunResult(ok=True, summary=techlead.answers[min(len(seen), 2) - 1])

    techlead.ask = ask
    mod.file_issues(REQUIREMENT, actor="<@U1>", tracker=tracker, board=None)

    assert len(seen) == 2, "the Tech Lead drafted, then redrafted its own card"
    assert not product.prompts, "the product role was never asked to redraft a Tech Lead's card"


# ── a breakdown, by the Tech Lead, on three requirements ─────────────────────────────────────────

def test_a_small_requirement_is_one_card_written_by_the_tech_lead(tmp_path, monkeypatch):
    techlead = _Harness("tl", _issues(_front("Exportar CSV")))
    mod, tracker = _module(tmp_path, monkeypatch, product=_Harness("po"), techlead=techlead)

    results = mod.file_issues(REQUIREMENT, actor="<@U1>", tracker=tracker, board=None)

    assert [r.ok for r in results] == [True] and tracker.created == ["Exportar CSV"]
    [(_, _, body)] = tracker.filed
    assert "REQ-0006" in body or "0006" in body, "the card cites its requirement"


def test_a_large_requirement_is_several_cards_in_order_each_declaring_what_it_waits_on(
        tmp_path, monkeypatch):
    techlead = _Harness("tl", _issues(
        _front("Guardar as versões"), _front("Mostrar o histórico", builds_on=[1]),
        _front("Restaurar uma versão", builds_on=[2])))
    mod, tracker = _module(tmp_path, monkeypatch, product=_Harness("po"), techlead=techlead)

    results = mod.file_issues(REQUIREMENT, actor="<@U1>", tracker=tracker, board=None)

    assert [r.ok for r in results] == [True, True, True]
    assert tracker.created == ["Guardar as versões", "Mostrar o histórico", "Restaurar uma versão"]
    assert "depends_on" in tracker.filed[1][2] and "#701" in tracker.filed[1][2]
    assert "depends_on" in tracker.filed[2][2] and "#702" in tracker.filed[2][2]


def test_an_ambiguous_requirement_files_nothing_and_says_so(tmp_path, monkeypatch):
    """The Tech Lead cannot break it down (an empty answer): nothing is written, the result says
    why, and the product role is not asked to do the Tech Lead's work instead."""
    techlead = _Harness("tl", json.dumps({"issues": []}))
    product = _Harness("po", _issues(_front("Exportar CSV")))
    mod, tracker = _module(tmp_path, monkeypatch, product=product, techlead=techlead)

    results = mod.file_issues(REQUIREMENT, actor="<@U1>", tracker=tracker, board=None)

    assert [r.ok for r in results] == [False] and tracker.created == []
    assert not product.prompts


def test_the_judge_is_never_the_authors_model(tmp_path, monkeypatch):
    """The card judge is built on the reviewer's axis, whoever the author is."""
    from beeverforge.product import cards as cards_module

    built = []
    monkeypatch.setattr(cards_module, "build_judge", lambda project: built.append(project))
    techlead = _Harness("tl", _issues(_front("Exportar CSV")))
    product = _Harness("po")
    from beeverforge.product.module import ProductModule

    mod, _ = _module(tmp_path, monkeypatch, product=product, techlead=techlead)

    def reviewers_judge(prompt):
        return "{}"

    mod._handed_card_judge = reviewers_judge
    judge = ProductModule._card_judge(mod, techlead)
    assert judge is reviewers_judge and judge is not techlead, "the handed judge is the one used"
    mod._handed_card_judge = None
    assert ProductModule._card_judge(mod, techlead) is None, (
        "a module handed a harness and no judge never borrows the author's model to judge")
    mod._agent = None
    ProductModule._card_judge(mod, techlead)
    assert built, "without a handed harness the judge comes from `cards.build_judge`"


def test_a_module_built_as_production_builds_it_writes_with_the_tech_lead_and_judges_apart(
        monkeypatch):
    """Every production site builds `ProductModule(project, via=...)` and hands no `agent`: the
    cards are drafted by the tech lead's own asker and judged on the reviewer's axis."""
    from beeverforge.adapters import agent as agent_module
    from beeverforge.product import cards as cards_module
    from beeverforge.product.module import ProductModule

    asked: list[str] = []
    monkeypatch.setattr(agent_module, "build_asker",
                        lambda project, *, role: asked.append(role) or _Harness(role))
    reviewers = object()
    monkeypatch.setattr(cards_module, "build_judge", lambda project: reviewers)

    mod = ProductModule(_project(), via="api")
    harness = mod._techlead_harness()

    assert asked == ["techlead"] and harness.name == "techlead"
    assert mod._card_judge(harness) is reviewers and reviewers is not harness


# ── no card is created outside the checked writers ───────────────────────────────────────────────

#: Every `create_ticket` of the package, and why each is where it is. A new one fails this test until
#: it is put behind the floor and the judge (ADR-0054, "one door for every card") or named here.
CHECKED_WRITERS = {
    ("product/module.py", "file_ticket"), ("product/module.py", "file_defect"),
    ("product/module.py", "_file_one"),
}
#: Not a requirement's card, a defect or a request, NAMED BY FUNCTION so a new writer in the same
#: file fails the guard: the onboarding's first cards, an operator's catalogue row (`card_create`),
#: the factory's own impediments and the split of a card too large to build. The tracker adapters
#: themselves are not walked. And the one card `records move` files for the code repository's half:
#: no role drafts it, so there is no draft for the floor and the judge to send back. Its text is the
#: platform's own, and its own tests hold it to what the floor asks of a role (a proof for every
#: criterion, nothing the start check stops).
NOT_A_CARD_OF_THE_PRODUCT = {
    ("onboarding/preview_propose.py", "_as_card"), ("actions/catalog.py", "_card_create"),
    ("ops/impediment.py", "_report"), ("runtime/temporal/activities.py", "_do_split"),
    ("onboarding/records_card.py", "file"),
}


def _creators() -> set[tuple[str, str]]:
    found = set()
    for path in PACKAGE.rglob("*.py"):
        relative = path.relative_to(PACKAGE).as_posix()
        if relative.startswith("adapters/tracker/"):
            continue
        tree = parsed(path)
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "create_ticket"):
                found.add((relative, _enclosing(tree, node)))
    return found


def _enclosing(tree: ast.AST, call: ast.Call) -> str:
    best = ""
    for top in ast.walk(tree):
        if isinstance(top, ast.FunctionDef | ast.AsyncFunctionDef):
            if any(n is call for n in ast.walk(top)) and not best:
                best = top.name
    return best


@pytest.mark.whole_tree
def test_no_card_is_created_outside_the_checked_writers_whoever_authors_it():
    for relative, function in sorted(_creators()):
        allowed = ((relative, function) in CHECKED_WRITERS
                   or (relative, function) in NOT_A_CARD_OF_THE_PRODUCT)
        assert allowed, (f"{relative}::{function} creates a card outside the checked writers: put "
                         f"it behind `cards.vet_issue`, or say here why it is not a card of the "
                         f"product")
    inside = {(p, f) for p, f in _creators() if p.startswith("product/")}
    assert {f for _, f in inside} <= {f for _, f in CHECKED_WRITERS}, (
        "the product package gained a pen: " + str(sorted(inside)))


@pytest.mark.whole_tree
def test_every_named_writer_still_creates_a_card():
    """An exemption for a function that no longer writes is a hole nobody can see."""
    stale = (CHECKED_WRITERS | NOT_A_CARD_OF_THE_PRODUCT) - _creators()
    assert not stale, f"named writers that no longer create a card: {sorted(stale)}"


def _code_of(function) -> ast.AST:
    """The function as PARSED CODE: what runs, never a comment or a docstring that names it."""
    import inspect
    import textwrap

    tree = ast.parse(textwrap.dedent(inspect.getsource(function)))
    for node in ast.walk(tree):
        if (isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.body
                and isinstance(node.body[0], ast.Expr)
                and isinstance(node.body[0].value, ast.Constant)):
            node.body = node.body[1:] or [ast.Pass()]
    return tree


def test_the_requirements_breakdown_writes_through_the_vet_whoever_the_author():
    from beeverforge.product import module

    assert any(isinstance(n, ast.keyword) and n.arg == "vet" and isinstance(n.value, ast.Name)
               and n.value.id == "vet"
               for n in ast.walk(_code_of(module.ProductModule.file_issues))), (
        "the breakdown files its cards without handing them the vet")
    assert any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "vet"
               and n.args and isinstance(n.args[0], ast.Name) and n.args[0].id == "draft"
               for n in ast.walk(_code_of(module.ProductModule._file_one))), (
        "a card is filed without passing the vet")


# ── the vetter is handed the gates and the board ─────────────────────────────────────────────────

def test_the_vetter_is_handed_the_projects_gates_and_the_board(tmp_path, monkeypatch):
    from beeverforge.product import sizing

    techlead = _Harness("tl", _issues(_front("Exportar CSV")))
    mod, tracker = _module(tmp_path, monkeypatch, product=_Harness("po"), techlead=techlead)
    monkeypatch.setattr(mod, "_read_board", lambda **k: ([SimpleNamespace(
        number="29", title="Outro", body="", state="closed", column="Done")], ""))
    monkeypatch.setattr(mod, "_source_repo", lambda: "acme/app")
    monkeypatch.setattr(mod, "_sources", lambda: ["acme/app"])
    monkeypatch.setattr(
        "beeverforge.product.module._sizing_rules",
        lambda *a, **k: [sizing.SourceRules(repo="acme/app", gates=(
            sizing.GateEntry("test", "pytest -q"), sizing.GateEntry("lint", "ruff check .")))])
    seen = {}

    def vetter(requirement, tracker, *, gates=None, board=None, author="techlead"):
        seen.update(gates=gates, board=board)
        return lambda draft: (draft, "")

    monkeypatch.setattr(mod, "_vetter", vetter)

    mod.file_issues(REQUIREMENT, actor="<@U1>", tracker=tracker, board=None)

    assert seen["gates"] == ["test: pytest -q", "lint: ruff check ."]
    assert seen["board"] == {"29": "closed"}


def test_a_gate_the_manifest_did_not_say_is_unknown_not_empty(tmp_path, monkeypatch):
    from beeverforge.product import sizing

    mod, tracker = _module(tmp_path, monkeypatch, product=_Harness("po"),
                           techlead=_Harness("tl", _issues(_front("Exportar CSV"))))
    monkeypatch.setattr(mod, "_source_repo", lambda: "acme/app")
    monkeypatch.setattr(mod, "_sources", lambda: ["acme/app"])
    monkeypatch.setattr("beeverforge.product.module._sizing_rules", lambda *a, **k: [
        sizing.SourceRules(repo="acme/app", gates_unread="no manifest")])
    seen = {}

    def vetter(requirement, tracker, *, gates=None, board=None, author="techlead"):
        seen["gates"] = gates
        return lambda draft: (draft, "")

    monkeypatch.setattr(mod, "_vetter", vetter)
    mod.file_issues(REQUIREMENT, actor="<@U1>", tracker=tracker, board=None)

    assert seen["gates"] is None, "gates not read are `None`: the floor says nothing on them"


# ── a document deliverable is not a card ─────────────────────────────────────────────────────────

def test_a_card_whose_deliverable_is_a_document_is_not_created_and_is_routed_to_the_product_role(
        tmp_path, monkeypatch):
    techlead = _Harness("tl", _issues(
        _front("Mapear regra para campo", deliverable="decision",
               objective="Decidir o mapeamento de regra para campo de entrada."),
        _front("Exportar CSV")))
    mod, tracker = _module(tmp_path, monkeypatch, product=_Harness("po"), techlead=techlead)

    results = mod.file_issues(REQUIREMENT, actor="<@U1>", tracker=tracker, board=None)

    assert tracker.created == ["Exportar CSV"], "no card went to the builder for a decision"
    routed = [r for r in results if r.routed]
    assert len(routed) == 1 and routed[0].ok and not routed[0].ref
    assert routed[0].routed["title"] == "Mapear regra para campo"
    assert routed[0].routed["kind"] == "decision"
    assert "Decidir o mapeamento" in routed[0].routed["objective"]


def test_an_adr_of_the_code_repository_stays_a_card(tmp_path, monkeypatch):
    techlead = _Harness("tl", _issues(_front("Escrever o ADR do formato de exportação",
                                             deliverable="code")))
    mod, tracker = _module(tmp_path, monkeypatch, product=_Harness("po"), techlead=techlead)

    results = mod.file_issues(REQUIREMENT, actor="<@U1>", tracker=tracker, board=None)

    assert tracker.created == ["Escrever o ADR do formato de exportação"]
    assert not any(r.routed for r in results)


def _draft_asked(module, project=None, **extra):
    """The conversation, after the first yes opened the requirement's cards through `module`."""
    talk = _Conversation(project or _project(), module)
    talk.say(REQUEST, user=CLIENT)
    return talk, talk.say("sim", user=ADMIN)


class _Writer(_Module):
    """The conversation's module double, with the Tech Lead's way of writing cards: it opens
    `results`, files nothing from a conversation unless told, and records the new verbs."""

    def __init__(self, project, results, documents=(), **kw):
        super().__init__(project, merged=True, replies={"PDF": _asked_for()}, drafted=DRAFTED, **kw)
        self.results, self.documents = list(results), list(documents)

    def open_cards_for(self, number, *, actor, documents=None, **_kw):
        self._record("open_cards_for", number=number, actor=actor, documents=documents)
        return list(self.results)

    def file_cited_documents(self, text, *, conversation, brought_by, **_kw):
        self._record("file_cited_documents", text=text, conversation=conversation,
                     brought_by=brought_by)
        return list(self.documents)

    def accept_manual_verify(self, ref, *, by, **_kw):
        self._record("accept_manual_verify", ref=ref, by=by)
        return WriteResult(ok=True, ref=ref)


def _asked_for():
    from beeverforge.product.role import ProductAnswer

    return ProductAnswer(ok=True, text="Hoje não exportamos em PDF.", is_request=True)


def test_a_document_deliverable_goes_to_the_product_role_and_the_person_confirms_it(table, ledger):
    document = WriteResult(ok=True, routed={
        "kind": "decision", "title": "Mapeamento de regra para campo",
        "objective": "Decidir qual campo de entrada cada regra lê.",
        "criteria": ["Cada regra aponta para um campo de entrada"]})
    module = _Writer(_project(), [WriteResult(ok=True, ref="#31"), document])
    talk = _Conversation(_project(), module)
    talk.say(REQUEST, user=CLIENT)

    first = talk.say("sim", user=ADMIN)

    assert "#31" in first and "Mapeamento de regra para campo" in first
    staged = _staged()
    assert staged["kind"] == "draft" and staged["document"] is True
    assert staged["answer"].draft.title == "Mapeamento de regra para campo"
    assert "Cada regra aponta para um campo de entrada" in staged["answer"].draft.must_be_true
    assert module.asked("propose").__len__() == 1, "only the requirement itself was proposed so far"

    second = talk.say("sim", user=ADMIN)

    proposed = module.asked("propose")
    assert [p["answer"].draft.title for p in proposed][-1] == "Mapeamento de regra para campo"
    assert len(module.asked("open_cards_for")) == 1, "a document is not broken down into cards"
    assert second
    accept = _staged()
    assert accept["kind"] == "accept" and accept["cards"] == ["#31"], (
        "the second yes of the requirement is still asked, after the document")


def test_a_no_to_the_document_leaves_the_second_yes_to_ask(table, ledger):
    document = WriteResult(ok=True, routed={"kind": "document", "title": "Matriz de decisão",
                                            "objective": "o", "criteria": []})
    module = _Writer(_project(), [WriteResult(ok=True, ref="#31"), document])
    talk = _Conversation(_project(), module)
    talk.say(REQUEST, user=CLIENT)
    talk.say("sim", user=ADMIN)

    talk.say("não", user=CLIENT)

    assert len(module.asked("propose")) == 1, "nothing was recorded for the document"
    assert _staged()["kind"] == "accept"


# ── the attachments ──────────────────────────────────────────────────────────────────────────────

def test_the_attachments_a_draft_cites_are_filed_at_the_first_yes_and_the_person_is_told_where(
        table, ledger):
    from beeverforge.product.from_chat import FiledDocument

    filed = FiledDocument(name="decisoes.md", path="from-chat/2026-12-09-decisoes.md",
                          text="Tabela B8: regra R1 usa o campo renda.")
    module = _Writer(_project(), [WriteResult(ok=True, ref="#31")], documents=[filed])
    talk = _Conversation(_project(), module)
    talk.say(REQUEST, user=CLIENT)

    first = talk.say("sim", user=ADMIN)

    [asked] = module.asked("file_cited_documents")
    assert asked["brought_by"] == ADMIN and asked["conversation"]
    assert "from-chat/2026-12-09-decisoes.md" in first, "the person is told the path"
    [opened] = module.asked("open_cards_for")
    assert opened["documents"] == [filed], "the Tech Lead's breakdown is handed the text"


def test_only_the_attachments_the_draft_cites_are_filed(tmp_path, monkeypatch):
    from beeverforge.product import attachments, from_chat

    key = "books"
    monkeypatch.setattr(attachments, "_root", lambda k: tmp_path / "attachments")
    conversation = "C0PROD"
    attachments.store(key, conversation=conversation, name="decisoes.md",
                      data=b"Tabela B8: regra R1 usa o campo renda.")
    attachments.store(key, conversation=conversation, name="outro.md", data=b"nada a ver")
    asked = from_chat.cited(key, conversation,
                            "Mapear as regras como está na Tabela B8 de decisoes.md")

    assert [a["name"] for a in asked] == ["decisoes.md"]


def test_a_word_of_a_file_name_inside_a_sentence_is_not_a_citation_of_the_file(tmp_path,
                                                                               monkeypatch):
    """`notes.md` was filed because a draft said "no notes yet": a stem is a citation only when the
    draft marks it as a name (quoted or in backticks), and the whole file name always is."""
    from beeverforge.product import attachments, from_chat

    key, conversation = "books", "C0PROD"
    monkeypatch.setattr(attachments, "_root", lambda k: tmp_path / "attachments")
    attachments.store(key, conversation=conversation, name="notes.md", data=b"x")

    def named(text):
        return [a["name"] for a in from_chat.cited(key, conversation, text)]

    assert named("There are no notes yet on this requirement") == []
    assert named("Keep the screenshot notes for later") == []
    assert named("Follow what notes.md says") == ["notes.md"]
    assert named('Follow what "notes" says') == ["notes.md"]
    assert named("Follow what `notes` says") == ["notes.md"]


def test_an_attachment_is_filed_by_the_same_function_the_catalogue_row_uses(tmp_path, monkeypatch):
    from beeverforge.actions import catalog
    from beeverforge.product import from_chat

    assert any(isinstance(n, ast.Attribute) and n.attr == "file_attachment"
               and isinstance(n.value, ast.Name) and n.value.id == "from_chat"
               for n in ast.walk(_code_of(catalog._product_file_attachment))), (
        "the catalogue's row files an attachment by another function than the first yes does")
    assert callable(from_chat.file_attachment)


def test_a_filed_attachment_is_internal_by_default():
    from beeverforge.product.documents import record

    label, _from, _notes = record.audience("from-chat/2026-12-09-decisoes.md")
    assert label == record.INTERNAL


def test_the_tech_lead_is_handed_the_text_and_the_card_carries_the_quote(tmp_path, monkeypatch):
    from beeverforge.product.from_chat import FiledDocument

    text = "Tabela B8: a regra R1 usa o campo renda mensal declarada pelo cliente."
    document = FiledDocument(name="decisoes.md", path="from-chat/2026-12-09-decisoes.md",
                             text=text)
    quoted = _front("Aplicar a regra R1", acceptance_criteria=[
        "A regra R1 lê a renda mensal, conforme a Tabela B8 do pacote de decisão:\n"
        f"> {text}"])
    techlead = _Harness("tl", _issues(quoted))
    mod, tracker = _module(tmp_path, monkeypatch, product=_Harness("po"), techlead=techlead)

    results = mod.file_issues(REQUIREMENT, actor="<@U1>", tracker=tracker, board=None,
                              documents=[document])

    assert text in techlead.prompts[0], "the breakdown is handed the document's text"
    assert "from-chat/2026-12-09-decisoes.md" in techlead.prompts[0]
    assert [r.ok for r in results] == [True]
    assert text in tracker.filed[0][2], "the card carries the part it needs"


def test_a_card_that_says_as_written_in_the_table_without_the_quote_is_not_filed(
        tmp_path, monkeypatch):
    vague = _front("Aplicar a regra R1", acceptance_criteria=[
        "A regra R1 lê o campo, conforme a Tabela B8 do pacote de decisão"])
    techlead = _Harness("tl", _issues(vague))
    mod, tracker = _module(tmp_path, monkeypatch, product=_Harness("po"), techlead=techlead)

    results = mod.file_issues(REQUIREMENT, actor="<@U1>", tracker=tracker, board=None)

    assert tracker.created == [] and [r.ok for r in results] == [False]


# ── the manual-verify question ───────────────────────────────────────────────────────────────────

def _manual() -> WriteResult:
    return WriteResult(ok=True, ref="#31", manual_verify=["Os dois painéis ficam alinhados"])


def test_a_card_written_with_manual_verify_asks_the_requester_once(table, ledger):
    module = _Writer(_project(), [_manual()])
    talk = _Conversation(_project(), module)
    talk.say(REQUEST, user=CLIENT)

    first = talk.say("sim", user=ADMIN)

    assert "Os dois painéis ficam alinhados" in first and "#31" in first
    staged = _staged()
    assert staged["kind"] == "manual_verify" and staged["card"] == "#31"
    assert not module.asked("accept_manual_verify"), "never accepted before the person says yes"

    refused = talk.say("sim", user=ADMIN)

    assert not module.asked("accept_manual_verify"), (
        "an admin who did not ask for the work answered the requester's question")
    assert "#31" in refused and _staged()["kind"] == "manual_verify", "the question still waits"

    second = talk.say("sim", user=CLIENT)

    assert module.asked("accept_manual_verify") == [{"ref": "#31", "by": CLIENT}]
    assert second
    assert _staged()["kind"] == "accept", "then the requirement's own second yes"
    third = talk.say("sim", user=ADMIN)
    assert len(module.asked("accept_manual_verify")) == 1, "asked once per card, never again"
    assert third


def test_a_no_leaves_the_card_unaccepted_and_the_second_yes_to_ask(table, ledger):
    module = _Writer(_project(), [_manual()])
    talk = _Conversation(_project(), module)
    talk.say(REQUEST, user=CLIENT)
    talk.say("sim", user=ADMIN)

    talk.say("não", user=CLIENT)

    assert not module.asked("accept_manual_verify")
    assert _staged()["kind"] == "accept"


def test_a_yes_whose_write_failed_still_leaves_the_second_yes_to_ask(table, ledger):
    """The chained question behind the manual-verify one survives a write that failed."""
    module = _Writer(_project(), [_manual()])
    module.accept_manual_verify = lambda ref, *, by, **_kw: WriteResult(
        ok=False, detail="the tracker refused the edit")
    talk = _Conversation(_project(), module)
    talk.say(REQUEST, user=CLIENT)
    talk.say("sim", user=ADMIN)

    talk.say("sim", user=CLIENT)

    assert _staged()["kind"] == "accept", "a failed write lost the requirement's second yes"


def test_a_card_that_already_existed_is_not_asked_about_again(table, ledger):
    again = WriteResult(ok=True, ref="#31", existed=True, manual_verify=["algo"])
    module = _Writer(_project(), [again])
    talk = _Conversation(_project(), module)
    talk.say(REQUEST, user=CLIENT)

    talk.say("sim", user=ADMIN)

    assert _staged()["kind"] == "accept"


def test_the_acceptance_is_written_into_the_card_by_the_trackers_edit(tmp_path, monkeypatch):
    mod, tracker = _module(tmp_path, monkeypatch, product=_Harness("po"),
                           techlead=_Harness("tl"))
    tracker.bodies["#31"] = "---\nmanual_verify: true\n---\n## Objective\n\nx\n"

    result = mod.accept_manual_verify("#31", by="<@U1>")

    assert result.ok
    assert 'manual_verify_accepted_by: "<@U1>"' in tracker.bodies["#31"]
    again = mod.accept_manual_verify("#31", by="<@U2>")
    assert again.ok and "<@U2>" not in tracker.bodies["#31"], "once per card"


def test_a_card_with_a_manual_criterion_does_not_start_until_it_is_accepted():
    body = "---\nmanual_verify: true\n---\n## Objective\n\nx\n"
    assert readiness.accept_manual_verify(body, "ana") != body
    assert "manual_verify_accepted_by" in readiness.accept_manual_verify(body, "ana")


def test_the_writer_marks_a_result_with_the_criteria_a_person_verifies(tmp_path, monkeypatch):
    manual = _front("Alinhar os painéis", acceptance_criteria=["Os dois painéis ficam alinhados"],
                    proves_with=["manual-verify"])
    mod, tracker = _module(tmp_path, monkeypatch, product=_Harness("po"),
                           techlead=_Harness("tl", _issues(manual)))

    [result] = mod.file_issues(REQUIREMENT, actor="<@U1>", tracker=tracker, board=None)

    assert result.ok and result.manual_verify == ["Os dois painéis ficam alinhados"]
    assert "manual_verify: true" in tracker.filed[0][2]


# ── the instructions ─────────────────────────────────────────────────────────────────────────────

def test_the_tech_leads_breakdown_instructions_are_a_role_of_their_own():
    from beeverforge.adapters.agent.roles import role_prompt

    text = role_prompt("techlead_cards")
    assert text.strip(), "org_defaults/roles/techlead_cards.md ships with the package"
    assert "Objective" in text and "business" in text.lower(), (
        "a card's objective stays readable by the people who asked for the work")
    assert "ONE cohesive" in text or "one cohesive" in text.lower()


def test_the_product_role_no_longer_carries_the_breakdown():
    from beeverforge.adapters.agent.roles import role_prompt

    assert "# When you turn a requirement into work" not in role_prompt("product")


def test_a_card_a_conversation_asked_for_is_still_the_product_roles():
    """A person's own request or defect: `file_ticket` and `file_defect` do not take the author."""
    from beeverforge.product.module import ProductModule

    for function in (ProductModule.file_ticket, ProductModule.file_defect):
        words = [getattr(n, "id", None) or getattr(n, "attr", None) or getattr(n, "arg", None)
                 or (n.value if isinstance(n, ast.Constant) and isinstance(n.value, str) else "")
                 for n in ast.walk(_code_of(function))]
        assert not [w for w in words if w and "techlead" in str(w).lower()], (
            f"{function.__name__} reaches the tech lead's authoring")


# ── what the conversation and the staging keep ───────────────────────────────────────────────────

def test_a_breakdown_that_routed_a_front_says_so_and_does_not_count_it_as_a_card():
    from beeverforge.product import confirm

    routed = WriteResult(ok=True, routed={"kind": "decision", "title": "Mapeamento aprovado",
                                          "objective": "o", "criteria": []})
    said = confirm._breakdown_reply([WriteResult(ok=True, ref="#31"), routed], 6, "", "pt-BR")

    assert "#31" in said and "Mapeamento aprovado" in said and "**1**" in said
    only = confirm._breakdown_reply([routed], 6, "", "pt-BR")
    assert "Mapeamento aprovado" in only and "#" not in only


def test_a_staged_question_keeps_the_one_behind_it_across_processes():
    from beeverforge.product.role import ProductAnswer, RequirementDraft

    behind = {"kind": "draft", "document": True, "answer": ProductAnswer(
        ok=True, draft=RequirementDraft(title="Matriz")), "requester": "ana"}
    entry = {"kind": "manual_verify", "card": "#31", "criteria": ["x"], "then": behind}

    thawed = staging._thaw(staging._freeze(entry))

    assert thawed["then"]["answer"].draft.title == "Matriz", "the model survives the freeze"
    assert thawed["card"] == "#31"


def test_the_requester_may_say_yes_to_the_question_about_their_card_and_nobody_else():
    from beeverforge.product import confirm

    entry = {"kind": "manual_verify", "card": "#31", "criteria": ["x"], "requester": CLIENT,
             "asked_by": CLIENT, "conversation": "C0PROD"}

    assert confirm._may_say_yes(_project(), entry, CLIENT, via="api") == ""
    assert confirm._may_say_yes(_project(), entry, "U0OTHER", via="api"), (
        "somebody who is neither the requester nor an admin is refused")
    refused = confirm._may_say_yes(_project(), entry, ADMIN, via="api")
    assert refused, "an admin answered a question only the requester may answer"
    assert "#31" in refused


def test_a_card_already_accepted_is_said_to_be_so_and_not_noted_again():
    from beeverforge.product import confirm

    class Module:
        def accept_manual_verify(self, ref, *, by):
            return WriteResult(ok=True, ref=ref, existed=True)

    entry = {"kind": "manual_verify", "card": "#31", "criteria": ["x"], "requester": CLIENT}
    said = confirm._confirm_manual_verify(_project(), entry, module=Module(), user=CLIENT,
                                          lang="en")
    assert said == voice.manual_verify_already(ref="#31", language="en")
    assert said != voice.manual_verify_accepted(ref="#31", language="en"), (
        "a card nothing was written on is told it was noted")


def test_what_a_first_yes_filed_is_said_in_the_persons_language():
    from beeverforge.product.from_chat import FiledDocument

    doc = FiledDocument(name="decisoes.md", path="from-chat/x-decisoes.md")
    assert "from-chat/x-decisoes.md" in voice.documents_filed([doc], language="pt-BR")
    assert "kept" in voice.documents_filed([doc], language="en")
    failed = FiledDocument(name="decisoes.md", path="", why="the forge refused.")
    assert "decisoes.md" in voice.documents_filed([failed], language="en")


# ── review of #1085, third round ─────────────────────────────────────────────────────────────
#
# F1: every breakdown asks about a card a person verifies, not only the first yes.

ROOM = pinned.ROOM
CRITERION = "Os dois painéis ficam alinhados"


def test_a_breakdown_asked_for_puts_the_question_to_its_requester(table, ledger):
    """A breakdown a conversation started, ended on the worker: the question is staged for the
    person the breakdown was started for, and the real conversation takes their yes."""
    from beeverforge.product import confirm

    module = _Writer(_project(), [])
    talk = _Conversation(_project(), module)

    said = confirm.asked_after_a_breakdown(_project(), 6, [_manual()], conversation=ROOM,
                                           room=ROOM, requester=CLIENT)

    assert CRITERION in said and "#31" in said
    assert said == "\n\n" + voice.manual_verify_question(ref="#31", criteria=[CRITERION],
                                                         language=pinned.LANG)
    staged = _staged()
    assert staged["kind"] == "manual_verify" and staged["card"] == "#31"
    assert staged["requester"] == CLIENT and staged["number"] == 6

    refused = talk.say("sim", user=ADMIN)

    assert not module.asked("accept_manual_verify") and "#31" in refused, (
        "an admin answered the question the requester was asked")
    talk.say("sim", user=CLIENT)
    assert module.asked("accept_manual_verify") == [{"ref": "#31", "by": CLIENT}]


def test_two_cards_a_person_verifies_are_asked_about_one_after_the_other(table, ledger):
    from beeverforge.product import confirm

    second = WriteResult(ok=True, ref="#32", manual_verify=["O total confere com a planilha"])
    module = _Writer(_project(), [])
    talk = _Conversation(_project(), module)

    said = confirm.asked_after_a_breakdown(_project(), 6, [_manual(), second], conversation=ROOM,
                                           room=ROOM, requester=CLIENT)

    assert said.index("#31") < said.index("#32"), "each card's question is said, in order"
    assert _staged()["card"] == "#31" and _staged()["then"]["card"] == "#32"
    talk.say("sim", user=CLIENT)
    assert _staged()["card"] == "#32", "the second card's question waits behind the first"
    talk.say("sim", user=CLIENT)
    assert [a["ref"] for a in module.asked("accept_manual_verify")] == ["#31", "#32"]


@pytest.mark.parametrize("where", [{}, {"conversation": pinned.ROOM},
                                   {"requester": CLIENT}])
def test_a_breakdown_with_nobody_to_ask_says_which_cards_wait_and_stages_nothing(
        where, table, ledger, caplog):
    from beeverforge.product import confirm

    with caplog.at_level("WARNING"):
        said = confirm.asked_after_a_breakdown(_project(), 6, [_manual()], **where)

    assert said == "\n\n" + voice.manual_verify_unasked(refs=["#31"], language=pinned.LANG)
    assert "#31" in said and "manual_verify_accepted_by" in said
    assert pinned._nothing_staged(), "a question was staged with nobody to answer it"
    assert "BEEVERFORGE_PRODUCT_MANUAL_VERIFY_UNASKED" in caplog.text and "#31" in caplog.text


def test_a_question_that_cannot_be_staged_is_not_said_as_if_it_were_asked(
        table, ledger, monkeypatch, caplog):
    from beeverforge.product import confirm

    def broken(*_a, **_kw):
        raise RuntimeError("the store is away")

    monkeypatch.setattr(staging, "remember", broken)
    with caplog.at_level("ERROR"):
        said = confirm.asked_after_a_breakdown(_project(), 6, [_manual()], conversation=ROOM,
                                               room=ROOM, requester=CLIENT)

    assert said == "\n\n" + voice.manual_verify_unasked(refs=["#31"], language=pinned.LANG)
    assert "BEEVERFORGE_PRODUCT_MANUAL_VERIFY_UNASKED" in caplog.text


@pytest.mark.parametrize("result", [
    WriteResult(ok=True, ref="#31"),                                          # nothing by hand
    WriteResult(ok=True, ref="#31", existed=True, manual_verify=[CRITERION]),  # asked when written
    WriteResult(ok=False, detail="refused", manual_verify=[CRITERION]),        # never filed
])
def test_a_card_that_needs_no_question_adds_nothing_to_the_breakdown(result, table, ledger):
    from beeverforge.product import confirm

    assert confirm.asked_after_a_breakdown(_project(), 6, [result], conversation=ROOM, room=ROOM,
                                           requester=CLIENT) == ""
    assert confirm.asked_after_a_breakdown(_project(), 6, None) == ""
    assert pinned._nothing_staged()


def _the_worker_tells(monkeypatch, results, **inp):
    """What the worker announces when a breakdown ends, through `_tell_the_breakdown` itself."""
    import asyncio

    from beeverforge.product import confirm, door
    from beeverforge.runtime.temporal import activities
    from beeverforge.runtime.temporal.io import ProductBreakdownInput

    told: list[str] = []

    async def _announce(project, *, id, conversation, text, room="", client=None):
        told.append(text)
        return SimpleNamespace(accepted=True)

    monkeypatch.setattr(door, "announce", _announce)
    monkeypatch.setattr(confirm, "_board_word", lambda module, key: "")
    asked = ProductBreakdownInput(project=pinned.PROJECT, number=6, actor=CLIENT, asked_for=True,
                                  language=pinned.LANG, **inp)
    asyncio.run(activities._tell_the_breakdown(_project(), asked, results))
    return told


def test_the_worker_asks_the_requester_when_the_breakdown_it_ran_ends(table, ledger, monkeypatch):
    [told] = _the_worker_tells(monkeypatch, [_manual()], conversation=ROOM, room=ROOM,
                               requester=CLIENT)

    assert "#31" in told and CRITERION in told, "the conversation is asked the question"
    assert told.endswith(voice.manual_verify_question(ref="#31", criteria=[CRITERION],
                                                      language=pinned.LANG))
    assert _staged()["kind"] == "manual_verify" and _staged()["card"] == "#31"


def test_a_door_that_knows_no_requester_tells_the_conversation_the_card_waits(
        table, ledger, monkeypatch):
    """The panel's and the command line's doors name the conversation the requirement was written
    in and no requester: nobody can be asked, and that conversation hears so."""
    [told] = _the_worker_tells(monkeypatch, [_manual()], conversation=ROOM, room=ROOM)

    assert told.endswith(voice.manual_verify_unasked(refs=["#31"], language=pinned.LANG))
    assert pinned._nothing_staged()


def test_what_was_filed_is_told_even_when_the_question_cannot_be_asked(
        table, ledger, monkeypatch, caplog):
    from beeverforge.product import confirm

    def broken(*_a, **_kw):
        raise RuntimeError("the wording is away")

    monkeypatch.setattr(confirm, "asked_after_a_breakdown", broken)
    with caplog.at_level("ERROR"):
        [told] = _the_worker_tells(monkeypatch, [_manual()], conversation=ROOM, room=ROOM,
                                   requester=CLIENT)

    assert "#31" in told, "the breakdown's own sentence was lost with the question"
    assert "BEEVERFORGE_PRODUCT_MANUAL_VERIFY_UNASKED" in caplog.text


def test_the_workers_row_carries_what_a_person_verifies_and_every_door_says_the_card_waits(
        monkeypatch):
    from beeverforge.product import confirm
    from beeverforge.runtime.temporal import activities

    row = activities._breakdown_row(_manual())
    plain = activities._breakdown_row(WriteResult(ok=True, ref="#31"))

    assert row["manual_verify"] == [CRITERION] and plain["manual_verify"] == []
    said = confirm.breakdown_outcome([row], number=6, project=_project())
    before = confirm.breakdown_outcome([plain], number=6, project=_project())
    assert "#31" in before and "manual_verify_accepted_by" not in before, (
        "a card no person verifies says nothing more than before")
    assert said == before + "\n\n" + voice.manual_verify_unasked(refs=["#31"],
                                                                 language=pinned.LANG)


# F2: a product that starts before its code files the cited attachments at the first yes too.

def test_a_product_before_its_code_files_the_attachments_at_the_first_yes(table, ledger):
    from beeverforge.contracts.project import before_its_code
    from beeverforge.product.from_chat import FiledDocument

    project = _project().model_copy(update={"repo_path": ""})
    assert before_its_code(project)
    filed = FiledDocument(name="decisoes.md", path="from-chat/2026-12-09-decisoes.md",
                          text="Tabela B8: regra R1 usa o campo renda.")
    module = _Writer(project, [], documents=[filed])
    talk = _Conversation(project, module)
    talk.say(REQUEST, user=CLIENT)

    first = talk.say("sim", user=ADMIN)

    [asked] = module.asked("file_cited_documents")
    assert asked["brought_by"] == ADMIN and asked["conversation"]
    assert "from-chat/2026-12-09-decisoes.md" in first, "the person is told the path"
    assert module.asked("open_cards_for") == [], "no card is opened before the code"
    assert first.index("from-chat/2026-12-09-decisoes.md") < first.index(
        voice.written_before_code(number=_staged()["number"], language=pinned.LANG))
    assert _staged()["kind"] == "accept"


# F3: the question about a card a person verifies is the requester's alone, yes AND no.

def test_an_admins_no_does_not_drop_the_question_the_requester_was_asked(table, ledger):
    module = _Writer(_project(), [_manual()])
    talk = _Conversation(_project(), module)
    talk.say(REQUEST, user=CLIENT)
    talk.say("sim", user=ADMIN)
    assert _staged()["kind"] == "manual_verify"

    refused = talk.say("não", user=ADMIN)

    assert refused == voice.manual_verify_not_theirs(ref="#31", language=pinned.LANG)
    assert _staged()["kind"] == "manual_verify" and _staged()["card"] == "#31", (
        "an admin's no dropped the requester's question: the card stays held with nothing asking")

    talk.say("não", user=CLIENT)
    assert _staged()["kind"] == "accept", "the requester's own no drops it, as before"
    assert not module.asked("accept_manual_verify")


def test_an_admins_clicked_no_does_not_drop_it_either(table, ledger):
    from beeverforge.product import confirm

    module = _Writer(_project(), [_manual()])
    talk = _Conversation(_project(), module)
    talk.say(REQUEST, user=CLIENT)
    talk.say("sim", user=ADMIN)

    outcome, said = confirm.answer_staged(_project(), token=pinned._token(), approved=False,
                                          user=ADMIN, module=module)

    assert outcome == "unauthorized"
    assert said == voice.manual_verify_not_theirs(ref="#31", language=pinned.LANG)
    assert _staged()["kind"] == "manual_verify"
    outcome, _said = confirm.answer_staged(_project(), token=pinned._token(), approved=False,
                                           user=CLIENT, module=module)
    assert outcome == "rejected" and _staged()["kind"] == "accept"


def test_an_admins_no_to_any_other_question_is_taken_as_before(table, ledger):
    from beeverforge.product import confirm

    assert confirm.not_theirs_to_refuse(_project(), {"kind": "draft", "requester": CLIENT},
                                        ADMIN) == ""
    assert confirm.not_theirs_to_refuse(
        _project(), {"kind": "manual_verify", "card": "#31", "requester": CLIENT}, CLIENT) == ""
    assert confirm.not_theirs_to_refuse(
        _project(), {"kind": "manual_verify", "card": "#31", "requester": CLIENT}, ADMIN)


# F4: the filing at the first yes is on the module's list of writes `may_act` alone does not gate.

def test_the_filing_at_the_first_yes_is_declared_where_the_gate_is():
    from beeverforge.product import module as product_module

    doc = product_module.__doc__
    authority = doc[doc.index("WHAT WRITES WITHOUT ASKING"):doc.index("Adding another is not")]
    assert "file_cited_documents" in authority and "accept_manual_verify" in authority
    filing = ast.unparse(_code_of(product_module.ProductModule.file_cited_documents))
    assert "may_act" not in filing, "it asks the allowlist now: take it off the list"
