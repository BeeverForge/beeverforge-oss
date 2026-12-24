"""A card is checked and judged against a rubric before it is filed (#383, #392).

THE DEFECT, AS IT HAPPENED. A card landed with the sentence that asked for it as its whole body and
its title cut at 80 characters; triage then flagged it as having nothing that says when it is done.

What these tests pin, seam by seam:

- the FLOOR refuses the gesture as a body, an over-long title, a card with no done criterion, a
  quote nobody said, and anything the pickup gate would refuse — without spending the judge;
- the VERDICT is computed from the judge's scores in code, and a partial scoring is no scoring;
- the RUBRIC is the product's when its context repository carries a usable one, and a file that
  cannot be used is refused by name and replaced by the shipped one;
- a requirement's cards pass the same check before they are filed.
"""

from __future__ import annotations

import json
import logging
from types import SimpleNamespace

import pytest

from beeverforge.product import cards
from beeverforge.product.authoring import filed_by_the_product_role, ticket_body
from beeverforge.product.cards import TITLE_LIMIT, CardDraft, Rubric, floor, load_rubric, ruling
from beeverforge.product.module import _WHAT_WAS_ASKED, _section_re
from tests.the_tree_read_once import parsed

#: THE FIXTURES BELOW ARE A PORTUGUESE CONVERSATION (#429).
PT = "pt-BR"

GESTURE = "pode criar um card novo e siga para a correção"

CONVERSATION = (
    "## Conversa até aqui (mais antigo primeiro)\n"
    "- pessoa: em telas menores a página inicial não é responsiva, corta a dica e às vezes o "
    "botão Criar some\n"
    "- você: na altura de ~646 px a caixa de texto empurra a dica e o botão Criar para fora da "
    "área visível, sem rolagem. O cartão #41 registrou só a dica; o botão é informação nova.")

GOOD = {
    "title": "Página inicial: botão Criar e dica fora da vista em telas baixas",
    "objective": "O botão Criar e a dica continuam alcançáveis em telas de pouca altura.",
    "description": "Com a janela a cerca de 646 px de altura, a caixa de texto da página inicial "
                   "empurra a dica e o botão Criar para fora da área visível, e a página não "
                   "rola. O cartão #41 registrou apenas a dica.",
    "done_when": ["Com 646 px de altura, o botão Criar e a dica ficam visíveis ou alcançáveis "
                  "por rolagem"],
    "out_of_scope": [],
    "related": [{"ref": "#41", "why": "mesma tela; registrou só a dica e foi fechado"}],
    "source_quote": "às vezes o botão Criar some",
    "questions": [],
}


def _scores(level: int, **low) -> dict:
    rubric = load_rubric()
    return {c.id: low.get(c.id, level) for c in rubric.criteria}


def _judge_says(level: int = 5, *, critical=(), findings=(), ask="", **low):
    return json.dumps({"scores": _scores(level, **low), "evidence": {}, "critical": list(critical),
                       "findings": list(findings), "ask": ask})


# ── the shipped files ──────────────────────────────────────────────────────────────────────────

def test_the_shipped_rubric_reads_and_every_criterion_has_a_rung_for_every_level():
    """A ladder with a gap is how a structurally complete, substantively empty card scores high:
    the judge has no rung that names it, and takes the next one up."""
    rubric = load_rubric()

    assert rubric.source == "shipped" and rubric.criteria
    for c in rubric.criteria:
        assert set(c.levels) == set(range(rubric.low, rubric.high + 1)), c.id
    assert "body_is_the_gesture" in rubric.critical


def test_the_shipped_files_travel_with_the_package():
    """`pyproject.toml` ships `org_defaults/**/*.md` and `**/*.yaml` — the glob that once dropped
    every role prompt from the wheel. The card rubric sits under it."""
    assert (cards._DEFAULTS / cards.RUBRIC_FILE).is_file()


# ── the floor ──────────────────────────────────────────────────────────────────────────────────

def _laid_out(draft: CardDraft) -> str:
    """A card's body, under the two headings the gate and a correction read."""
    done = "\n".join(f"- {line}" for line in draft.done_when)
    return (f"## Objetivo\n\n{draft.objective}\n\n## O que foi pedido\n\n{draft.description}"
            + (f"\n\n## Critérios de aceite\n\n{done}" if done else ""))


def _floor(raw: dict, request: str = GESTURE) -> list[str]:
    draft = CardDraft.from_answer(raw)
    return floor(draft, _laid_out(draft), request=request, conversation=CONVERSATION)


def test_a_good_card_clears_the_floor():
    assert _floor(GOOD) == []


def test_the_gesture_as_the_body_is_refused():
    problems = _floor({**GOOD, "description": GESTURE})

    assert any("request to open the card" in p for p in problems)


def test_a_card_with_no_description_is_told_so_rather_than_called_a_gesture():
    problems = _floor({**GOOD, "description": ""})

    assert any("no description of the work" in p for p in problems)
    assert not any("request to open the card" in p for p in problems)


def test_a_title_over_the_bound_is_refused_and_never_cut():
    problems = _floor({**GOOD, "title": "x" * (TITLE_LIMIT + 1)})

    assert any(f"limit is {TITLE_LIMIT}" in p for p in problems)


def test_a_card_that_never_says_when_it_is_done_is_refused_by_the_floor_and_the_gate():
    problems = _floor({**GOOD, "done_when": []})

    assert any("nothing says when" in p for p in problems)
    assert any("pickup gate would refuse" in p for p in problems)


def test_a_quote_nobody_said_is_refused():
    problems = _floor({**GOOD, "source_quote": "o sistema inteiro caiu"})

    assert any("not in the conversation" in p for p in problems)


# ── the verdict ────────────────────────────────────────────────────────────────────────────────

def test_the_verdict_is_computed_from_the_scores_never_read_from_the_judge():
    rubric = load_rubric()

    assert ruling(_judge_says(5), rubric).passed
    low = ruling(_judge_says(5, faithful=2), rubric)
    assert not low.passed and any("floor" in b and "faithful" in b for b in low.because)
    mean = ruling(_judge_says(3), rubric)
    assert not mean.passed and mean.average == 3.0
    critical = ruling(_judge_says(5, critical=["body_is_the_gesture"]), rubric)
    assert not critical.passed and "body_is_the_gesture" in critical.critical


def test_a_partial_or_malformed_scoring_is_no_scoring():
    rubric = load_rubric()
    partial = json.loads(_judge_says(5))
    partial["scores"].pop("faithful")

    assert ruling(json.dumps(partial), rubric) is None
    assert ruling("a card that looks fine to me", rubric) is None
    assert ruling(None, rubric) is None
    out_of_scale = json.loads(_judge_says(5))
    out_of_scale["scores"]["title"] = 9
    assert ruling(json.dumps(out_of_scale), rubric) is None
    as_bool = json.loads(_judge_says(5))
    as_bool["scores"]["title"] = True
    assert ruling(json.dumps(as_bool), rubric) is None


def test_a_critical_failure_the_rubric_does_not_name_is_ignored():
    said = ruling(_judge_says(5, critical=["made_up"]), load_rubric())

    assert said.passed and said.critical == ()


# ── the loop ───────────────────────────────────────────────────────────────────────────────────


def test_every_verdict_is_logged_with_what_recomputes_it(caplog):
    with caplog.at_level(logging.INFO):
        _vet(dict(ISSUE), lambda p: _judge_says(5, title=4))

    line = next(r.getMessage() for r in caplog.records
                if "BEEVERFORGE_CARD_JUDGED" in r.getMessage())
    assert "verdict=pass" in line and "product-card-quality@" in line and '"title": 4' in line


# ── the product's own files ────────────────────────────────────────────────────────────────────

def test_a_products_rubric_in_its_context_repository_is_the_one_used(tmp_path):
    (tmp_path / "cards").mkdir()
    shipped = (cards._DEFAULTS / cards.RUBRIC_FILE).read_text()
    (tmp_path / "cards" / "rubric.yaml").write_text(
        shipped.replace("average: 4.0", "average: 4.5").replace("id: product-card-quality",
                                                                "id: our-cards"))

    rubric = load_rubric(str(tmp_path))

    assert (rubric.id, rubric.average, rubric.source) == ("our-cards", 4.5, "cards/rubric.yaml")


@pytest.mark.parametrize("text", ["- just a list", "criteria: []\n", "scale: {min: 5, max: 1}\n"
                                  "criteria: [{id: a}]\n"])
def test_a_products_rubric_that_cannot_be_used_is_refused_by_name(tmp_path, caplog, text):
    (tmp_path / "cards").mkdir()
    (tmp_path / "cards" / "rubric.yaml").write_text(text)

    with caplog.at_level(logging.WARNING):
        rubric = load_rubric(str(tmp_path))

    assert rubric.source == "shipped"
    assert "BEEVERFORGE_CARD_RUBRIC_REFUSED" in caplog.text


def test_a_broken_yaml_file_is_refused_rather_than_losing_the_card(tmp_path, caplog):
    (tmp_path / "cards").mkdir()
    (tmp_path / "cards" / "rubric.yaml").write_text("criteria: [unclosed")

    assert load_rubric(str(tmp_path)).source == "shipped"


def test_a_rubric_whose_bar_is_outside_its_scale_is_refused():
    with pytest.raises(ValueError, match="outside the scale"):
        Rubric.parse("scale: {min: 1, max: 5}\npass: {average: 7}\ncriteria: [{id: a}]\n")


# ── the pen: what is written ───────────────────────────────────────────────────────────────────

def test_the_body_written_is_the_card_under_the_codes_own_lines():
    card = _laid_out(CardDraft.from_answer(GOOD))

    body = ticket_body(language=PT, described=GESTURE, reported_by="<@U1>", source="#produto", card=card)

    assert filed_by_the_product_role(body) == "request", "correct_card must still know it"
    assert body.index("**Pedido por:**") < body.index("## Objetivo")
    # the section a correction rewrites, found as a correction finds it — under its pt-BR name here
    assert len(_section_re(_WHAT_WAS_ASKED["request"]).findall(body)) == 1
    assert GESTURE not in body


def test_an_over_long_title_is_refused_by_the_pen_and_nothing_is_opened(tmp_path):
    from tests.test_the_product_owner_opens_a_card_as_described import _module, _Tracker

    tracker = _Tracker()
    result = _module(tmp_path, tracker).file_ticket(
        title="y" * (TITLE_LIMIT + 5), described="d", reported_by="<@U1>", tracker=tracker,
        board=None)

    assert not result.ok and tracker.created == []
    assert str(TITLE_LIMIT) in result.detail


# ── the module: the loop wired to the role and to the reviewer axis ────────────────────────────


def test_every_verdict_is_a_row_kept_whatever_the_log_level(monkeypatch):
    """The worker that first ran this logged warnings only, and two blocking verdicts left nothing
    to read back. The verdict is a row in the metrics store, beside the calls' costs."""
    rows = []
    monkeypatch.setattr("beeverforge.observability.registry.deployment_metrics_sink",
                        lambda: SimpleNamespace(record=lambda rec: rows.append(rec) or True))

    _vet({**ISSUE, "acceptance_criteria": []}, lambda p: _judge_says(5, title=4),
         lambda p: {"acceptance_criteria": ["O CSV tem uma linha por lançamento do mês"]})

    verdicts = [r for r in rows if r.kind == "card_verdict"]
    assert [v.extra["verdict"] for v in verdicts] == ["floor", "pass"]
    assert verdicts[0].extra["problems"] and verdicts[1].extra["scores"]["title"] == 4
    assert verdicts[1].extra["rubric"].startswith("product-card-quality@")


def test_the_judge_never_asks_for_a_name():
    """The first live block asked the person what they call the screen — a name nobody needs to
    build the fix — after the role had already asked "Confirma?" in its own words."""

    prompt = cards.judge_prompt(load_rubric(), conversation=CONVERSATION, request=GESTURE,
                                card="# t")
    assert "Never for a name, a label or wording" in prompt


def test_the_judge_is_told_to_be_brief():
    """The first live judgements wrote six to nine thousand tokens each — over a minute of output
    per verdict for a JSON of five numbers."""
    prompt = cards.judge_prompt(load_rubric(), conversation=CONVERSATION, request=GESTURE,
                                card="# t")
    assert "BE BRIEF" in prompt and "at most three `findings`" in prompt


# ── the defect path runs the same loop (#392) ──────────────────────────────────────────────────


def test_the_defect_body_is_the_card_under_the_codes_own_lines_and_promise():
    from beeverforge.product.authoring import defect_body

    card = _laid_out(CardDraft.from_answer(GOOD)).replace("## O que foi pedido",
                                                          "## O que está acontecendo")
    body = defect_body(language=PT, restated="x", reported_by="<@U1>", severity="", source="#produto",
                       requirement=None, requirement_path="", docs_repo="a/docs", card=card)

    assert filed_by_the_product_role(body) == "defect", "correct_card must still know it"
    assert len(_section_re(_WHAT_WAS_ASKED["defect"]).findall(body)) == 1
    # THE CODE'S CLOSING SECTION, whichever name it has: "A promessa violada" before #399, "Sem
    # requisito escrito" for a defect that cites none after it — the card sits above it either way
    closing = next(h for h in ("## A promessa violada", "## Sem requisito escrito") if h in body)
    assert body.index("## Objetivo") < body.index(closing)


def test_an_over_long_defect_title_is_refused_by_the_pen(tmp_path):
    from tests.test_the_product_owner_opens_a_card_as_described import _module, _Tracker

    tracker = _Tracker()
    result = _module(tmp_path, tracker).file_defect(
        restated="r", reported_by="<@U1>", violates=None, tracker=tracker, board=None,
        card="## O que está acontecendo\n\nd", title="z" * (TITLE_LIMIT + 1))

    assert not result.ok and tracker.created == []


# ── the cards a requirement is broken into pass the same check (#392) ──────────────────────────

ISSUE = {"title": "Exportar o relatório mensal em CSV", "objective": "O relatório mensal pode "
         "ser baixado em CSV com os totais do mês.", "acceptance_criteria": [
             "Baixar o relatório de setembro entrega um CSV com uma linha por lançamento"],
         "proves_with": ["test"],
         "out_of_scope": [], "target_repo": "", "cites": 7, "already_on_board": None}
SOURCE = "REQ-0007 — Relatório em CSV\n\nO cliente precisa baixar o relatório mensal em CSV."


def _body(fields: dict) -> str:
    from beeverforge.product.authoring import issue_body
    from beeverforge.product.role import IssueDraft

    return issue_body(IssueDraft(**fields), requirement_path="requirements/0007.md",
                      docs_repo="a/docs")


def _vet(fields, judge, redraft=None):
    return cards.vet_issue(fields, body_of=_body, source=SOURCE, rubric=load_rubric(),
                           judge=judge, redraft=redraft, project_name="books")


def test_a_requirements_card_the_judge_passes_is_filed_as_drafted():
    prompts = []
    kept, why = _vet(dict(ISSUE), lambda p: prompts.append(p) or _judge_says(5))

    assert kept == ISSUE and why == ""
    [prompt] = prompts
    assert cards.REQUIREMENT_NOTE in prompt and "REQ-0007" in prompt


def test_a_requirements_card_with_no_criterion_is_redrafted_before_any_judge():
    judged, asked = [], []

    def redraft(prompt):
        asked.append(prompt)
        return {"acceptance_criteria": ["O CSV tem uma linha por lançamento do mês"]}

    kept, why = _vet({**ISSUE, "acceptance_criteria": []},
                     lambda p: judged.append(p) or _judge_says(5), redraft)

    assert why == "" and kept["acceptance_criteria"] == ["O CSV tem uma linha por lançamento do mês"]
    assert len(judged) == 1, "the floor refused the first draft without spending the judge"
    assert "nothing says when" in asked[0]


def test_a_requirements_card_the_judge_blocks_twice_is_not_filed_and_says_why():
    kept, why = _vet(dict(ISSUE), lambda p: _judge_says(2, findings=["name the file format"]),
                     lambda p: dict(ISSUE))

    # THE PERSON'S WORDS, NOT THE REDRAFT'S (#677)
    assert kept is None and why == "; ".join(cards.review_said([], None, None)), why
    assert "name the file format" not in why


# ── readiness is part of the floor of a requirement's card (S1) ───────────────────────────────

def _vet_ready(fields, *, gates=None, board=None, judge=None, redraft=None):
    return cards.vet_issue(fields, body_of=_body, source=SOURCE, rubric=load_rubric(),
                           judge=judge or (lambda p: _judge_says(5)), redraft=redraft,
                           project_name="books", gates=gates, board=board, language="pt-BR")


def test_a_card_whose_criterion_names_another_card_is_not_refused_for_it():
    """#1025: a card another card's criterion names is no refusal of the floor — what a card waits
    for is the writer's decision (`depends_on`), never read off a sentence."""
    judged, asked = [], []
    named = {**ISSUE, "acceptance_criteria": ["O CSV traz o que o card #29 grava"]}
    kept, why = _vet_ready(named, judge=lambda p: judged.append(p) or _judge_says(5),
                           redraft=lambda prompt: asked.append(prompt))

    assert why == "" and kept == named
    assert len(judged) == 1 and asked == [], "the floor redrafted a card for naming another"


def test_the_same_card_with_the_dependency_declared_goes_to_the_judge():
    declared = {**ISSUE, "acceptance_criteria": ["O CSV traz o que o card #29 grava"],
                "depends_on": ["#29"]}
    kept, why = _vet_ready(declared)
    assert why == "" and kept == declared


def test_a_card_for_a_decision_is_not_filed_and_the_person_is_told_why_in_their_language():
    kept, why = _vet_ready({**ISSUE, "deliverable": "decision"}, redraft=lambda p: None)
    assert kept is None
    assert "decisão" in why.lower() or "requisito" in why.lower()
    assert "builder" not in why, "the person's words, never the redraft's English"


def test_a_layout_card_with_no_browser_gate_is_refused_only_when_the_gates_are_known():
    layout = {**ISSUE, "acceptance_criteria": ["Os dois painéis ficam alinhados na tela"]}
    kept, why = _vet_ready(layout, gates=["test: pytest -q"], redraft=lambda p: None)
    assert kept is None and why
    kept, why = _vet_ready(layout, gates=["test: pytest -q", "e2e: npx playwright test"])
    assert why == "" and kept == layout
    kept, why = _vet_ready(layout, gates=None)
    assert why == "", "gates not read: the card is not judged on what is not known"


def test_a_manual_verify_card_is_written_and_waits_for_its_acceptance():
    manual = {**ISSUE, "acceptance_criteria": ["Os dois painéis ficam alinhados na tela"],
              "proves_with": ["manual-verify"]}
    kept, why = _vet_ready(manual, gates=["test: pytest -q"])
    assert why == "" and kept == manual


def test_the_breakdown_files_nothing_the_review_refuses_and_says_which_front(tmp_path):
    """Through `ProductModule.breakdown` with a harness that breaks the requirement into one card
    and then, asked to review it, blocks it: nothing reaches the tracker, and the result names
    the front. What it lacks is its writer's to mend, so it is the operators' to read, and the
    person reads that they were told."""
    from beeverforge.product.role import IssueDraft
    from tests.test_the_product_owner_opens_a_card_as_described import _module, _Tracker

    tracker = _Tracker()
    module = _module(tmp_path, tracker)
    requirement = SimpleNamespace(number=7, title="Relatório em CSV", body="baixar em CSV",
                                  asked_by="", path="0007.md")
    vet = module._vetter(requirement, tracker)
    module._vetter = lambda req, tr: (lambda draft: (None, "name the file format"))

    result = module._file_one(IssueDraft(**ISSUE), requirement, tracker, None,
                              vet=module._vetter(requirement, tracker))

    assert callable(vet)
    assert not result.ok and tracker.created == []
    assert "Exportar o relatório mensal em CSV" in result.detail
    assert "name the file format" not in result.detail and result.notice, result


def test_every_card_the_product_role_creates_goes_through_the_loop():
    """ONE DOOR FOR EVERY CARD (#392). The requested card went through the loop and the defect and
    the requirement's cards did not — three pens, one checked. So every `create_ticket` the product
    module issues must sit in one of the three writers, and each writer must be reached through
    the check: `_file_one` vets before it files. A fourth
    pen fails here until it is put behind the same door."""
    import ast
    import inspect
    from pathlib import Path

    from beeverforge.product import module

    writers = {"file_ticket", "file_defect", "_file_one"}
    found = set()
    for path in Path(module.__file__).parent.glob("*.py"):
        tree = parsed(path)
        # THE OUTERMOST function holding the call: a writer's nested `_open` is that writer
        tops = [n for n in tree.body if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)]
        for cls in (n for n in tree.body if isinstance(n, ast.ClassDef)):
            tops += [n for n in cls.body if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)]
        for fn in tops:
            for call in ast.walk(fn):
                if (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                        and call.func.attr == "create_ticket"):
                    found.add((path.name, fn.name))
    outside = {f for f in found if f[1] not in writers}
    assert not outside, f"a card is created outside the three checked writers: {sorted(outside)}"
    assert {name for _, name in found} == writers, "the scope moved: re-read which pens exist"

    filed = inspect.getsource(module.ProductModule._file_one)
    assert "vet(draft)" in filed, "the requirement's cards are filed unchecked"
    assert "vet=vet" in inspect.getsource(module.ProductModule.file_issues)


def test_an_unread_judge_files_no_card_of_a_requirement():
    """Review of #390: the requested card and the defect show an unjudged card to a person before
    the yes; a requirement's cards have nobody in the loop, so an unread judge files nothing."""
    kept, why = _vet(dict(ISSUE), lambda p: "looks fine to me")

    # the platform's default language: the module hands the project's (#535)
    assert kept is None and "did not answer" in why


def test_a_redraft_that_answers_nothing_spends_no_second_judge():
    judged = []
    kept, _ = _vet(dict(ISSUE), lambda p: judged.append(p) or _judge_says(2), lambda p: None)

    assert kept is None and len(judged) == 1


def test_the_breakdown_stops_starting_cards_past_its_budget_and_says_which(tmp_path, monkeypatch):
    from beeverforge.product import module as module_
    from tests.test_the_product_owner_opens_a_card_as_described import _module, _Tracker

    tracker = _Tracker()
    mod = _module(tmp_path, tracker)
    calls = []

    def _clock():
        calls.append(1)
        return 0.0 if len(calls) == 1 else cards.BREAKDOWN_BUDGET_SECONDS + len(calls)

    monkeypatch.setattr(module_.time, "monotonic", _clock)
    from beeverforge.product.role import IssueDraft

    drafts = SimpleNamespace(ok=True, issues=[IssueDraft(**ISSUE), IssueDraft(**{
        **ISSUE, "title": "Segunda frente"})])
    monkeypatch.setattr(mod, "_role", lambda **k: SimpleNamespace(issues_for=lambda **kw: drafts))
    monkeypatch.setattr(mod, "_workspace", lambda: (None, None))
    monkeypatch.setattr(mod, "_read_board", lambda **k: ([], ""))
    monkeypatch.setattr(mod, "_file_one", lambda draft, *a, **k: pytest.fail("filed past budget"))
    requirement = SimpleNamespace(number=7, title="t", body="b", asked_by="", path="0007.md",
                                  is_live=True, is_promise=True, came_from_the_code=False)
    monkeypatch.setattr(mod, "context", lambda **k: SimpleNamespace(
        available=True, docs_path=str(tmp_path), link=SimpleNamespace(docs_repo="a/docs"),
        corpus=SimpleNamespace(by_number=lambda n: requirement), docs_commit=""))
    monkeypatch.setattr(mod, "_open_delivery", lambda *a, **k: None)
    monkeypatch.setattr(mod, "_vetter", lambda req, tr: None)
    monkeypatch.setattr(module_, "may_act", lambda *a, **k: True)

    results = mod.file_issues(requirement, actor="<@U1>", tracker=tracker, board=None)

    assert [r.ok for r in results] == [False, False]
    assert "não deu tempo" in results[0].detail and "Segunda frente" in results[1].detail


def test_a_str_room_reaches_the_box_as_a_path_so_the_judge_can_stage_its_prompt(monkeypatch):
    """Review of #390: the judge's room is a `TemporaryDirectory()` str, and the box divides its
    root (`stage_input`). On 0.4.1 a str root killed every judging turn (#380). The room is handed
    as a Path whatever the box does, so the card judge cannot reintroduce it at any merge order."""
    from beeverforge.adapters.sandbox import registry as sandbox_registry

    seen = []
    monkeypatch.setattr(sandbox_registry, "judging_worktree",
                        lambda project, root: seen.append(root) or SimpleNamespace())
    harness = SimpleNamespace(name="h", ask=lambda **kw: SimpleNamespace(ok=False))
    cards.in_a_room(SimpleNamespace(name="p"), harness, cards.JUDGE_PHASE)("prompt")

    from pathlib import Path

    assert seen and isinstance(seen[0], Path)


def test_the_card_of_a_requirements_breakdown_is_judged_on_naming_its_check():
    prompts = []

    _vet(dict(ISSUE), lambda p: prompts.append(p) or _judge_says(5))

    [prompt] = prompts
    assert "names_its_check" in prompt and "only where the person asked for one" not in prompt
