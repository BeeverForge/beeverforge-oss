"""A break-down never drops a card over its title's length, and never cuts a title the writer can
make fit (#476).

THE DEFECT. A requirement broken into cards lost a card whose generated title was longer than
`cards.TITLE_LIMIT`: the decomposition was never told the bound, so the front spent its only
redraft on its length, and when no draft within the limit came back the front was refused as
"did not pass the automatic review", named by a blind `[:80]` cut of the very title that was too
long. A person learned neither which part of the work had no card nor why.

What these tests pin:

- the decomposition prompt states the bound, read from `cards.TITLE_LIMIT`;
- an over-long front is redrafted with its length problem and the shorter title is filed whole;
- when no draft within the limit comes back after the writer was asked `TITLE_REDRAFTS` times, the
  card is filed all the same: its title cut at a word (`cards.shortened`) and the whole title at the
  top of its body, because a part that can never be filed fails again at every re-run and is listed
  for a person for ever, whom nothing they can do helps. Any other gap still refuses the card, and
  the operators are told with every gap, the length beside them;
- a title the writer made fit is never cut, and no title is cut in the breakdown's summary.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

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
         "proves_with": ["test"],
         "out_of_scope": [], "target_repo": "", "cites": 7, "already_on_board": None}
NOT_VETTED = ("não passou na revisão automática", "did not pass the automatic review")


class _Sink:
    """The deployment's records, in memory: where the operators' notices are kept."""

    def __init__(self) -> None:
        self.rows: list[dict] = []

    def record(self, rec) -> bool:
        self.rows.append({"project": rec.project, "kind": rec.kind, "ts": rec.ts,
                          "extra": dict(rec.extra)})
        return True

    def of_kind(self, project: str, kind: str, limit: int) -> list[dict]:
        rows = [r for r in self.rows if r["project"] == project and r["kind"] == kind]
        rows.sort(key=lambda r: str(r["ts"]))
        return rows[-limit:]


@pytest.fixture(autouse=True)
def _notices_kept_here(monkeypatch):
    from beeverforge.ops import notice
    from tests.the_sink_door import SINK_DOOR

    s = _Sink()
    monkeypatch.setattr(SINK_DOOR, lambda: s)
    monkeypatch.setattr("beeverforge.observability.query.records_of_kind",
                        lambda project, kind, limit=500, **kw: s.of_kind(project, kind, limit))
    notice._reset_for_tests()
    yield
    notice._reset_for_tests()


def _newest() -> tuple[str, str]:
    """The newest notice in the project's inbox: what the operators read, and the notice's id."""
    from beeverforge.memory import messages
    from beeverforge.ops import notice

    told = [(m.text, notice.id_of(m.token)) for m, _closed in messages.asked("books")
            if m.token.startswith("notice:")]
    assert told, "the operators were not told"
    return told[-1]


def _notice() -> str:
    """What the operators read: the newest notice in the project's inbox."""
    return _newest()[0]


def _words() -> str:
    """THE NOTICE'S WORDS, WITHOUT ITS ID (#1337). The id is a hash of the project, the day and
    the defect (`notice.token_of`), so about one day in thirty it holds the two digits of
    `TITLE_LIMIT` — on 2026-12-19 it was `N-43b42800cd` — and a check that the notice never
    states the limit, made over the whole text, failed on every branch that day. What a person
    is told is the words; the id says nothing of a length."""
    text, its_id = _newest()
    assert its_id in text, text
    return text.replace(its_id, "")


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
    mod.project = mod.project.model_copy(update={"channel": "panel"})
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


# ── 2. no draft within the limit: the card is filed under a shortened title, the whole one on it ─

def test_vet_issue_keeps_the_card_under_a_shortened_title_and_the_whole_one_beside_it():
    from tests.test_a_card_is_drafted_and_judged_before_the_yes import _body

    kept, why = cards.vet_issue(dict(FRONT), body_of=_body, source="REQ-0007 — CSV\n\nbaixar",
                                rubric=cards.load_rubric(), judge=None, redraft=lambda p: None,
                                project_name="books", language="pt-BR")

    assert why == "" and kept is not None
    assert kept["title_whole"] == LONG
    assert kept["title"] == cards.shortened(LONG) and len(kept["title"]) <= TITLE_LIMIT
    assert kept["title"].endswith("…") and LONG.startswith(kept["title"][:-1].rstrip())
    card = cards.CardDraft(title=LONG, objective=FRONT["objective"],
                           done_when=FRONT["acceptance_criteria"])
    [found] = [p for p in cards.floor(card, _body(dict(FRONT)), request="", conversation="",
                                      described=False) if p.kind == "title_too_long"]
    assert found.fields["length"] == len(LONG) and found.fields["limit"] == TITLE_LIMIT


@pytest.mark.parametrize("title, kept", [
    ("one two three", "one two three"),
    ("word " * 30, "word " * 15 + "word…"),
    ("x" * 120, "x" * 79 + "…"),
    ("alpha, beta, " + "gamma " * 20, "alpha, beta, " + "gamma " * 10 + "gamma…"),
])
def test_a_title_is_cut_at_a_word_and_never_over_the_limit(title, kept):
    assert cards.shortened(title) == kept and len(kept) <= TITLE_LIMIT


def _filed_shortened(result, tracker, whole):
    """The card is on the board under a title that fits, and says its whole title first."""
    assert result.ok, result.detail
    [(title, body)] = tracker.created
    assert len(title) <= TITLE_LIMIT and title.endswith("…")
    assert whole.startswith(title[:-1].rstrip())
    text = body.split("---", 2)[-1]
    assert text.lstrip().startswith(f"## Full title\n\n{whole}"), text[:300]
    assert "shortened" in body
    from beeverforge.contracts.waiting import whole_title_in

    assert whole_title_in(body) == whole


def test_a_front_whose_redraft_answers_nothing_is_filed_shortened_with_its_whole_title(
        tmp_path, monkeypatch):
    results, tracker, _ = _break_down(tmp_path, monkeypatch, [FRONT], None)

    [result] = results
    _filed_shortened(result, tracker, LONG)


def test_a_front_whose_redraft_is_still_too_long_is_filed_shortened_with_its_whole_title(
        tmp_path, monkeypatch):
    assert len(STILL_LONG) > TITLE_LIMIT and len(STILL_LONG) != len(LONG)

    results, tracker, _ = _break_down(tmp_path, monkeypatch, [FRONT],
                                      {**FRONT, "title": STILL_LONG})

    [result] = results
    _filed_shortened(result, tracker, STILL_LONG)


def test_filed_again_the_front_is_the_card_that_is_there_and_not_a_second_one(
        tmp_path, monkeypatch):
    """The cut is the same every time, so a re-run finds its card: no failure, no duplicate."""
    results, tracker, _ = _break_down(tmp_path, monkeypatch, [FRONT], None)
    again = cards.shortened(LONG)

    assert [t for t, _b in tracker.created] == [again] and results[0].ok
    assert cards.shortened(LONG) == again


def test_the_breakdown_outcome_says_the_front_has_its_card(tmp_path, monkeypatch):
    from beeverforge.product.confirm import breakdown_outcome

    results, _, _ = _break_down(tmp_path, monkeypatch, [FRONT], None)
    rows = [{"ok": r.ok, "ref": r.ref, "url": r.url, "existed": r.existed, "detail": r.detail,
             "refusal": r.refusal} for r in results]

    text = breakdown_outcome(rows, number=7, project=SimpleNamespace(language="pt-BR"))

    assert "#700" in text and "quem opera a fábrica" not in text, text


def test_a_front_over_the_limit_with_other_gaps_is_refused_for_those_alone(
        tmp_path, monkeypatch):
    """THE LENGTH IS NEVER A REASON A PART WAS NOT FILED: a title over the limit beside another gap
    is cut and kept whole, and the part is refused for the other gap alone, which the operators
    read — and the person is handed none of them."""
    undone = {**FRONT, "acceptance_criteria": []}

    results, tracker, _ = _break_down(tmp_path, monkeypatch, [undone], None)

    [result] = results
    assert not result.ok and result.refusal == NOT_VALID
    assert LONG in result.detail, result.detail
    assert "nada diz quando o trabalho estará pronto" not in result.detail, result.detail
    told = _notice()
    assert LONG in told and "nada diz quando o trabalho estará pronto" in told, told
    assert "caracteres" not in told and str(TITLE_LIMIT) not in _words(), told
    assert "caracteres" not in result.detail and "limite" not in result.detail
    assert tracker.created == []


def test_the_limit_is_looked_for_in_the_notices_words_on_a_day_its_id_holds_it(
        tmp_path, monkeypatch):
    """#1337. THE DAY THE SUITE WENT RED BY ITSELF, PINNED: the notice's id is the one of
    2026-12-19, which holds the limit's own digits. The notice still never states the limit, and
    the check still reads every word of it."""
    from beeverforge.ops import notice

    held = f"43b42{TITLE_LIMIT}0cd"
    monkeypatch.setattr(notice, "token_of",
                        lambda name, *, day, **_same: f"{notice.TOKEN}{day}:{held}")
    undone = {**FRONT, "acceptance_criteria": []}

    _break_down(tmp_path, monkeypatch, [undone], None)

    told, its_id = _newest()
    assert its_id == f"N-{held}" and str(TITLE_LIMIT) in its_id
    assert its_id in told and LONG in told, told
    assert str(TITLE_LIMIT) not in _words(), told


def test_a_part_with_a_title_over_the_limit_and_one_gap_is_never_refused_for_the_length(
        tmp_path, monkeypatch):
    """The same, with the writer answering nothing and with it answering a title still too long."""
    undone = {**FRONT, "acceptance_criteria": []}

    for answers in ([None], [{**undone, "title": STILL_LONG}]):
        results, _, _ = _break_down(tmp_path, monkeypatch, [undone], *answers)

        [result] = results
        assert not result.ok
        for said in (result.found, result.detail, result.because):
            assert "caracteres" not in said and "characters" not in said, said


def test_a_sentence_handed_a_value_it_does_not_say_refuses_it():
    """A misspelled value is a mistake at the call site, never a sentence that silently loses the
    front's name (review of #476)."""
    import pytest

    from beeverforge.product.voice import breakdown_said

    with pytest.raises(TypeError, match="titel"):
        breakdown_said("not_vetted", titel=LONG, why="w", language="en")


# ── 3. a title is never cut ──────────────────────────────────────────────────────────────────────

def test_a_front_that_builds_on_another_over_the_limit_is_filed_too(tmp_path, monkeypatch):
    """Both over the limit, the second building on the first: neither is left without a card, and
    each says its whole title at the top."""
    held = ("Somar no CSV os totais do mês de cada categoria de despesa, com o total geral na "
            "última linha")
    assert len(held) > TITLE_LIMIT
    second = {**FRONT, "title": held, "builds_on": [1]}

    results, tracker, _ = _break_down(tmp_path, monkeypatch, [FRONT, second], None, None)

    assert [r.ok for r in results] == [True, True]
    assert len(tracker.created) == 2
    assert all(len(t) <= TITLE_LIMIT for t, _ in tracker.created)
    from beeverforge.contracts.waiting import whole_title_in

    assert [whole_title_in(b) for _t, b in tracker.created] == [LONG, held]


def test_a_front_the_review_refused_is_named_whole(tmp_path):
    """Any other refusal of the vet names the front whole too, and the review's sentence goes to
    the operators: it is the card's writer's to mend, never the person's."""
    from beeverforge.product.role import IssueDraft
    from tests.test_the_product_owner_opens_a_card_as_described import _module, _Tracker

    tracker = _Tracker()
    requirement = SimpleNamespace(number=7, title="Relatório em CSV", body="baixar em CSV",
                                  asked_by="", path="0007.md")

    mod = _module(tmp_path, tracker)
    mod.project = mod.project.model_copy(update={"channel": "panel"})

    result = mod._file_one(IssueDraft(**FRONT), requirement, tracker, None,
                           vet=lambda draft: (None, "o formato do arquivo não está dito"))

    assert not result.ok and result.refusal == NOT_VALID
    assert LONG in result.detail and "o formato do arquivo não está dito" not in result.detail
    told = _notice()
    assert LONG in told and "o formato do arquivo não está dito" in told, told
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


def test_the_rewrites_of_a_title_are_bounded_and_the_card_is_then_filed_shortened(
        tmp_path, monkeypatch):
    still = {**FRONT, "title": PREFIXED_STILL}

    results, tracker, prompts = _break_down(tmp_path, monkeypatch, [still],
                                            *[still] * 10)

    assert len(prompts) == 3 == cards.TITLE_REDRAFTS
    _filed_shortened(results[0], tracker, PREFIXED_STILL)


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
