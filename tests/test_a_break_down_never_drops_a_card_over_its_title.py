"""A break-down never drops a card over its title's length, and never cuts a title (#476).

THE DEFECT. A requirement broken into cards lost a card whose generated title was longer than
`cards.TITLE_LIMIT`: the decomposition was never told the bound, so the front spent its only
redraft on its length, and when no draft within the limit came back the front was refused as
"did not pass the automatic review", named by a blind `[:80]` cut of the very title that was too
long. A person learned neither which part of the work had no card nor why.

What these tests pin:

- the decomposition prompt states the bound, read from `cards.TITLE_LIMIT`;
- an over-long front is redrafted with its length problem and the shorter title is filed whole;
- when no draft within the limit comes back, the refusal names the front whole, its length and the
  limit — in the module's sentence and in the break-down's report;
- no title is ever cut: not on the board, not in the breakdown's summary.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

from beeverforge.product import cards
from beeverforge.product.authoring import NOT_VALID
from beeverforge.product.cards import TITLE_LIMIT

LONG = ("Exportar o relatório mensal em CSV com os totais do mês separados por lançamento e por "
        "categoria de despesa")
STILL_LONG = ("Exportar em CSV o relatório mensal inteiro, com os totais do mês por lançamento e "
              "por categoria")
SHORT = "Baixar o relatório mensal em CSV"
FRONT = {"title": LONG, "objective": "O relatório mensal pode ser baixado em CSV com os totais "
         "do mês.", "acceptance_criteria": [
             "Baixar o relatório de setembro entrega um CSV com uma linha por lançamento"],
         "out_of_scope": [], "target_repo": "", "cites": 7, "already_on_board": None}
NOT_VETTED = ("não passou na revisão automática", "did not pass the automatic review")


def _redrafts(*answers):
    """The redraft's engine, scripted: each call records its prompt and answers the next draft (a
    dict as JSON, None as no answer at all)."""
    prompts: list[str] = []
    queue = list(answers)

    def in_a_room(project, harness, phase):
        def ask(prompt):
            prompts.append(prompt)
            answer = queue.pop(0) if queue else None
            return "" if answer is None else json.dumps(answer, ensure_ascii=False)
        return ask

    return prompts, in_a_room


def _break_down(tmp_path, monkeypatch, fronts, *redraft_answers):
    """`ProductModule.file_issues`, the real path, with the decomposition answering `fronts` and
    the redraft answering `redraft_answers` — the vet is the real `_vetter` over `vet_issue`."""
    from beeverforge.product import module as module_
    from beeverforge.product.role import IssueDraft
    from tests.test_the_product_owner_opens_a_card_as_described import _module, _Tracker

    tracker = _Tracker()
    mod = _module(tmp_path, tracker)
    prompts, room = _redrafts(*redraft_answers)
    monkeypatch.setattr(cards, "in_a_room", room)
    drafts = SimpleNamespace(ok=True, issues=[IssueDraft(**f) for f in fronts])
    monkeypatch.setattr(mod, "_role", lambda **k: SimpleNamespace(issues_for=lambda **kw: drafts))
    monkeypatch.setattr(mod, "_workspace", lambda: (None, None))
    monkeypatch.setattr(mod, "_read_board", lambda **k: ([], ""))
    requirement = SimpleNamespace(number=7, title="Relatório em CSV", body="baixar em CSV",
                                  asked_by="", path="0007.md", is_live=True, is_promise=True,
                                  came_from_the_code=False)
    monkeypatch.setattr(mod, "context", lambda **k: SimpleNamespace(
        available=True, docs_path=str(tmp_path), link=SimpleNamespace(docs_repo="a/docs"),
        corpus=SimpleNamespace(by_number=lambda n: requirement), docs_commit="",
        requirements_dir="requirements"))
    monkeypatch.setattr(mod, "_open_delivery", lambda *a, **k: None)
    monkeypatch.setattr(module_, "may_act", lambda *a, **k: True)
    results = mod.file_issues(requirement, actor="<@U1>", tracker=tracker, board=None)
    return results, tracker, prompts


def _never_cut(tracker, *drafted):
    for title, _ in tracker.created:
        assert len(title) <= TITLE_LIMIT, title
        assert not any(t != title and t.startswith(title) for t in drafted), (
            f"a cut title reached the board: {title!r}")


# ── 1. the decomposition is told the bound, and an over-long front is redrafted ─────────────────

def test_the_decomposition_is_told_the_title_bound(tmp_path):
    from tests.test_breakdown_reuses_what_exists import REQ, _module, _Tracker, _with_board

    mod, harness = _module(tmp_path, answer='{"issues": []}')
    _with_board(mod, [])

    mod.file_issues(REQ, actor="U0ADMIN", tracker=_Tracker())

    prompt = harness.prompts[0]
    assert f"at most {TITLE_LIMIT} characters" in prompt, prompt[-1500:]
    assert "never a cut one" in prompt


def test_an_over_long_front_is_redrafted_with_its_length_and_filed_whole(tmp_path, monkeypatch):
    assert len(LONG) > TITLE_LIMIT

    results, tracker, prompts = _break_down(tmp_path, monkeypatch, [FRONT],
                                            {**FRONT, "title": SHORT})

    [prompt] = prompts
    assert f"the title has {len(LONG)} characters" in prompt and f"limit is {TITLE_LIMIT}" in prompt
    assert [title for title, _ in tracker.created] == [SHORT]
    assert [r.ok for r in results] == [True]
    _never_cut(tracker, LONG)


# ── 2. no draft within the limit: the front is named whole, with the limit as the cause ─────────

def test_vet_issue_says_the_length_is_why_it_refused():
    from tests.test_a_card_is_drafted_and_judged_before_the_yes import _body

    kept, why = cards.vet_issue(dict(FRONT), body_of=_body, source="REQ-0007 — CSV\n\nbaixar",
                                rubric=cards.load_rubric(), judge=None, redraft=lambda p: None,
                                project_name="books", language="pt-BR")

    assert kept is None
    assert getattr(why, "kind", "") == "title_too_long"
    fields = getattr(why, "fields", {})
    assert fields.get("title") == LONG
    assert fields.get("length") == len(LONG) and fields.get("limit") == TITLE_LIMIT
    card = cards.CardDraft(title=LONG, objective=FRONT["objective"],
                           done_when=FRONT["acceptance_criteria"])
    feedback = cards.floor(card, _body(dict(FRONT)), request="", conversation="",
                           described=False)
    assert why == "; ".join(cards.review_said(feedback, None, "pt-BR")), (why, feedback)


def _refused_for_its_length(result, title):
    assert not result.ok and result.refusal == NOT_VALID
    assert title in result.detail, result.detail
    assert str(len(title)) in result.detail and str(TITLE_LIMIT) in result.detail
    assert not any(n in result.detail for n in NOT_VETTED), result.detail


def test_a_front_whose_redraft_answers_nothing_is_named_whole_with_the_limit(tmp_path,
                                                                            monkeypatch):
    results, tracker, _ = _break_down(tmp_path, monkeypatch, [FRONT], None)

    [result] = results
    _refused_for_its_length(result, LONG)
    assert tracker.created == []


def test_a_front_whose_redraft_is_still_too_long_is_named_whole_with_the_limit(tmp_path,
                                                                              monkeypatch):
    assert len(STILL_LONG) > TITLE_LIMIT and len(STILL_LONG) != len(LONG)

    results, tracker, _ = _break_down(tmp_path, monkeypatch, [FRONT],
                                      {**FRONT, "title": STILL_LONG})

    [result] = results
    _refused_for_its_length(result, STILL_LONG)
    assert tracker.created == []


def test_the_breakdown_outcome_names_the_front_left_without_a_card(tmp_path, monkeypatch):
    from beeverforge.product.confirm import breakdown_outcome

    results, _, _ = _break_down(tmp_path, monkeypatch, [FRONT], None)
    rows = [{"ok": r.ok, "ref": r.ref, "url": r.url, "existed": r.existed, "detail": r.detail,
             "refusal": r.refusal} for r in results]

    text = breakdown_outcome(rows, number=7, project=SimpleNamespace(language="pt-BR"))

    assert LONG in text and str(TITLE_LIMIT) in text and str(len(LONG)) in text, text


def test_a_front_over_the_limit_with_other_gaps_is_told_every_gap(tmp_path, monkeypatch):
    """The length is not the only thing missing: the person is told the other gaps too, never only
    to ask again for a shorter title (review of #476)."""
    undone = {**FRONT, "acceptance_criteria": []}

    results, tracker, _ = _break_down(tmp_path, monkeypatch, [undone], None)

    [result] = results
    assert not result.ok and result.refusal == NOT_VALID
    assert LONG in result.detail, result.detail
    assert str(len(LONG)) in result.detail and str(TITLE_LIMIT) in result.detail, result.detail
    assert "nada diz quando o trabalho estará pronto" in result.detail, result.detail
    assert tracker.created == []


def test_a_sentence_handed_a_value_it_does_not_say_refuses_it():
    """A misspelled value is a mistake at the call site, never a sentence that silently loses the
    front's name (review of #476)."""
    import pytest

    from beeverforge.product.voice import breakdown_said

    with pytest.raises(TypeError, match="titel"):
        breakdown_said("not_vetted", titel=LONG, why="w", language="en")


# ── 3. a title is never cut ──────────────────────────────────────────────────────────────────────

def test_a_front_on_one_not_filed_is_named_whole(tmp_path, monkeypatch):
    """Filed waiting on its base since #487 — and this one, itself too long, is its own front
    not filed, named whole beside its base in the breakdown's summary."""
    from beeverforge.product.confirm import _breakdown_reply

    held = ("Somar no CSV os totais do mês de cada categoria de despesa, com o total geral na "
            "última linha")
    assert len(held) > TITLE_LIMIT
    second = {**FRONT, "title": held, "builds_on": [1]}

    results, tracker, _ = _break_down(tmp_path, monkeypatch, [FRONT, second], None)

    assert [r.ok for r in results] == [False, False]
    assert held in results[1].detail, results[1].detail
    said = _breakdown_reply(results, 7, "", "pt-BR")
    assert f"Não registrei: '{LONG}'" in said and f"Não registrei: '{held}'" in said, said
    assert tracker.created == []


def test_a_front_the_review_refused_is_named_whole(tmp_path):
    """Any other refusal of the vet keeps the review's sentence, and names the front whole too."""
    from beeverforge.product.role import IssueDraft
    from tests.test_the_product_owner_opens_a_card_as_described import _module, _Tracker

    tracker = _Tracker()
    requirement = SimpleNamespace(number=7, title="Relatório em CSV", body="baixar em CSV",
                                  asked_by="", path="0007.md")

    result = _module(tmp_path, tracker)._file_one(
        IssueDraft(**FRONT), requirement, tracker, None,
        vet=lambda draft: (None, "o formato do arquivo não está dito"))

    assert not result.ok and result.refusal == NOT_VALID
    assert LONG in result.detail and "o formato do arquivo não está dito" in result.detail
    assert tracker.created == []


def test_the_tracker_never_receives_a_cut_title(tmp_path, monkeypatch):
    other = {**FRONT, "title": "Somar os totais do mês no CSV"}

    for answers in ([None], [{**FRONT, "title": STILL_LONG}], [{**FRONT, "title": SHORT}]):
        results, tracker, _ = _break_down(tmp_path, monkeypatch, [FRONT, other], *answers)

        assert results[1].ok, results[1].detail
        _never_cut(tracker, LONG, STILL_LONG)
        assert all(len(t) <= TITLE_LIMIT for t, _ in tracker.created)


# ── 4. the bound counts the whole title, and a title still too long is rewritten again (#993) ─

PREFIXED = ("REQ-0007: Confirmar, substituir e escolher à mão as ações na página do pedido de "
            "relatório")
PREFIXED_STILL = "REQ-0007: Confirmar, substituir e escolher à mão as ações na página do relatório mensal"
PREFIXED_SHORT = "REQ-0007: Escolher à mão as ações na página do pedido"


def test_the_decomposition_is_told_the_bound_counts_the_whole_title(tmp_path):
    from tests.test_breakdown_reuses_what_exists import REQ, _module, _Tracker, _with_board

    mod, harness = _module(tmp_path, answer='{"issues": []}')
    _with_board(mod, [])

    mod.file_issues(REQ, actor="U0ADMIN", tracker=_Tracker())

    assert ("counting everything in it, a `REQ-NNNN: ` prefix included"
            in harness.prompts[0]), harness.prompts[0][-1500:]


def test_a_title_still_too_long_after_one_rewrite_is_rewritten_again(tmp_path, monkeypatch):
    assert len(PREFIXED) > TITLE_LIMIT and len(PREFIXED_STILL) > TITLE_LIMIT
    assert len(PREFIXED_SHORT) <= TITLE_LIMIT
    prefixed = {**FRONT, "title": PREFIXED}

    results, tracker, prompts = _break_down(
        tmp_path, monkeypatch, [prefixed], {**prefixed, "title": PREFIXED_STILL},
        {**prefixed, "title": PREFIXED_SHORT})

    assert len(prompts) == 2
    assert [title for title, _ in tracker.created] == [PREFIXED_SHORT]
    assert [r.ok for r in results] == [True]


def test_the_rewrites_of_a_title_are_bounded(tmp_path, monkeypatch):
    still = {**FRONT, "title": PREFIXED_STILL}

    results, tracker, prompts = _break_down(tmp_path, monkeypatch, [still],
                                            *[still] * 10)

    assert len(prompts) == 3 == cards.TITLE_REDRAFTS
    assert not results[0].ok and tracker.created == []


def test_the_summary_says_what_is_on_the_board_before_what_was_not_filed():
    from beeverforge.product.voice import breakdown_summary

    refs = [f"#{n}" for n in range(81, 90)]
    one_failed = [("REQ-0012: Assigned EA completes triage", "its title is too long", [], "", "")]

    said = breakdown_summary(0, 10, one_failed, "en", already=refs)
    assert said.startswith("9 of 10 on the board now: 0 just opened, 9 already there (#81, #82, #83, #84, "
        "#85, #86, #87, #88 and #89). Not filed: ")
    assert "0 of 10 filed" not in said

    said = breakdown_summary(2, 10, one_failed, "pt-BR", already=refs[:7])
    assert said.startswith("9 de 10 no quadro agora: 2 abertos agora, 7 já estavam lá "
                           "(#81, #82, #83, #84, #85, #86 e #87). Não registrei: ")
    assert said.count("#81") == 1


def test_a_breakdown_of_new_and_existing_cards_with_none_failed_says_both():
    from beeverforge.product.authoring import WriteResult
    from beeverforge.product.confirm import _breakdown_reply

    rows = [WriteResult(ok=True, ref="#90", front="A"),
            WriteResult(ok=True, ref="#81", existed=True, front="B")]

    said = _breakdown_reply(rows, 7, "", "en")

    assert "#90" in said and "#81" in said and "already" in said.lower(), said


def test_a_card_already_on_the_board_is_named_once_when_no_front_failed():
    from beeverforge.product.authoring import WriteResult
    from beeverforge.product.confirm import _breakdown_reply

    rows = [WriteResult(ok=True, ref="#90", front="A"),
            WriteResult(ok=True, ref="#81", existed=True, front="B")]

    said = _breakdown_reply(rows, 7, "", "en", marked=False)
    assert said == ("Requirement 7 became 1 task: #90.\n\n#90 is in the Backlog — starting work "
                    "on it is still a person's decision.\n\n#81 already existed — I did not "
                    "create it again, and it stays where it was.")
    assert said.count("#81") == 1 and said.count("#90") == 2

    said = _breakdown_reply(rows, 7, "", "pt-BR", marked=False)
    assert said.count("#81") == 1 and "virou 1 tarefa: #90" in said


def test_a_breakdown_of_cards_all_on_the_board_names_each_once():
    from beeverforge.product.authoring import WriteResult
    from beeverforge.product.confirm import _breakdown_reply

    rows = [WriteResult(ok=True, ref="#81", existed=True, front="A"),
            WriteResult(ok=True, ref="#82", existed=True, front="B")]

    said = _breakdown_reply(rows, 7, "", "en", marked=False)

    assert said == ("Requirement 7 was already split into 2 tasks: #81, #82 — I created nothing "
                    "new and moved nothing.")


def test_the_portuguese_head_agrees_with_each_count():
    from beeverforge.product.voice import breakdown_summary

    gone = [("T", "porque", [], "", "")]
    refs = ["#81", "#82"]
    heads = {(f, e): breakdown_summary(f, 9, gone, "pt-BR", already=refs[:e]).split(" Não")[0]
             for f in (1, 2) for e in (1, 2)}
    assert heads[1, 1] == "2 de 9 no quadro agora: 1 aberto agora, 1 já estava lá (#81)."
    assert heads[1, 2] == ("3 de 9 no quadro agora: 1 aberto agora, 2 já estavam lá "
                           "(#81 e #82).")
    assert heads[2, 1] == "3 de 9 no quadro agora: 2 abertos agora, 1 já estava lá (#81)."
    assert heads[2, 2] == ("4 de 9 no quadro agora: 2 abertos agora, 2 já estavam lá "
                           "(#81 e #82).")


def test_a_problem_other_than_the_length_keeps_its_one_rewrite(tmp_path, monkeypatch):
    bare = {**FRONT, "title": SHORT, "acceptance_criteria": []}

    results, tracker, prompts = _break_down(tmp_path, monkeypatch, [bare], *[bare] * 10)

    assert len(prompts) == cards.ATTEMPTS - 1
    assert not results[0].ok and tracker.created == []
