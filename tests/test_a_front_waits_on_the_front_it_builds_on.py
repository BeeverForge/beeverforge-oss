"""A front is filed after the fronts it builds on (#576), and one that builds on a front the
breakdown did not file is filed waiting on it (#487).

The run (#564's): requirement 66 broke into three fronts. The review refused the first, the
per-version storage, so its card was not filed. The second was filed anyway, as #1000010, its first
criterion "given the per-version rows introduced by the persistence change for REQ-0066"; the
pre-flight parked it a move later: "REQ-0066 per-version persistence doesn't exist yet". The
decomposition had no way to say what a front builds on, and filing none to ask.

Now the decomposition says it (`IssueDraft.builds_on`, by position in its own list), and
`file_issues` files a front after the ones it builds on. #576 held a front whose base was not
filed; #487 reverses that decision — held, the work was lost from the board — and files it in the
Backlog, waiting on its base, which the breakdown never queues. These run the real `file_issues`
and `_file_one`, with a tracker, a review and a decomposition of the test's own.
"""

from __future__ import annotations

import logging
from types import SimpleNamespace

from beeverforge.product import cards, confirm
from beeverforge.product.role import IssueDraft

STORAGE, HISTORY, EXPORT = ("Guardar cada versão entregue", "Mostrar o histórico de versões",
                            "Exportar a lista de clientes")


class _Tracker:
    """Numbers each card it creates, in the order it was asked to."""

    def __init__(self):
        self.created: list[str] = []

    def find_ticket(self, *, title: str):
        return None

    def create_ticket(self, *, title: str, body: str, **_kw) -> str:
        self.created.append(title)
        return f"#{1000000 + len(self.created)}"

    def ticket_url(self, ref: str) -> str:
        return f"https://forge/a/b/issues/{ref.lstrip('#')}"

    def get_ticket(self, ref: str):
        return SimpleNamespace(title="", state="open", raw="")


#: A REFUSAL THE SUMMARY SAYS WITH ITS CAUSE: the requester's — what the requirement leaves open
#: (`cards.the_requesters`). One only the card's writer can mend is said as the next round's, or
#: the operators' (`test_a_card_only_its_writer_can_mend_is_never_the_persons_task.py`).
REFUSED_FOR_THE_PERSON = cards.Problem("o requisito não diz qual código o critério cita",
                                       "open_question")


def _front(title: str, *builds_on: int) -> IssueDraft:
    return IssueDraft(title=title, objective="o", acceptance_criteria=["um critério observável"],
                      cites=66, builds_on=list(builds_on))


def _breakdown(tmp_path, monkeypatch, fronts, *, refused=()):
    """`file_issues` over `fronts`, the review refusing the titles in `refused`."""
    from beeverforge.product import module as module_
    from tests.test_the_product_owner_opens_a_card_as_described import _module

    tracker = _Tracker()
    mod = _module(tmp_path, tracker)
    requirement = SimpleNamespace(number=66, title="Versões entregues", body="b", asked_by="",
                                  path="0066.md", is_live=True, is_promise=True,
                                  came_from_the_code=False)
    drafts = SimpleNamespace(ok=True, issues=list(fronts))
    monkeypatch.setattr(mod, "_role", lambda **k: SimpleNamespace(issues_for=lambda **kw: drafts))
    monkeypatch.setattr(mod, "_workspace", lambda: (None, None))
    monkeypatch.setattr(mod, "_read_board", lambda **k: ([], ""))
    monkeypatch.setattr(mod, "context", lambda **k: SimpleNamespace(
        available=True, docs_path=str(tmp_path), link=SimpleNamespace(docs_repo="a/docs"),
        corpus=SimpleNamespace(by_number=lambda n: requirement), docs_commit="",
        requirements_dir="requirements"))
    monkeypatch.setattr(mod, "_open_delivery", lambda *a, **k: None)
    monkeypatch.setattr(mod, "_vetter", lambda req, tr: (
        lambda draft: (None, REFUSED_FOR_THE_PERSON)
        if draft.title in refused else (draft, "")))
    monkeypatch.setattr(module_, "may_act", lambda *a, **k: True)

    results = mod.file_issues(requirement, actor="<@U1>", tracker=tracker, board=None)
    return results, tracker, confirm._breakdown_reply(results, 66, "", "pt-BR")


def test_TODAYS_RUN_a_front_on_a_refused_one_is_filed_waiting_and_both_are_named(tmp_path,
                                                                                monkeypatch):
    """#487 reverses #576's hold: the front on a refused one is filed, waiting on it."""
    results, tracker, reply = _breakdown(
        tmp_path, monkeypatch, [_front(STORAGE), _front(HISTORY, 1)], refused={STORAGE})

    assert tracker.created == [HISTORY]
    assert [r.ok for r in results] == [False, True]
    assert results[1].waiting_on == STORAGE
    assert f"Não registrei: '{STORAGE}'" in reply and f"Esperando por ela: '{HISTORY}'" in reply, (
        reply)


def test_a_front_on_one_that_landed_is_filed_as_today(tmp_path, monkeypatch):
    results, tracker, _reply = _breakdown(
        tmp_path, monkeypatch, [_front(STORAGE), _front(HISTORY, 1)])

    assert tracker.created == [STORAGE, HISTORY]
    assert [r.ok for r in results] == [True, True]


def test_the_others_still_go_ahead_and_the_reply_names_every_front_not_opened(tmp_path,
                                                                             monkeypatch):
    """The reply said the FIRST failure alone; the front on it went unnamed behind it. #576 held
    that front; it is filed waiting now, and named as waiting on the refused one (#487)."""
    results, tracker, reply = _breakdown(
        tmp_path, monkeypatch, [_front(STORAGE), _front(HISTORY, 1), _front(EXPORT)],
        refused={STORAGE})

    assert tracker.created == [HISTORY, EXPORT]
    assert reply.startswith("2 de 3 registrados."), reply
    assert f"Não registrei: '{STORAGE}', porque o requisito não diz" in reply, reply
    assert f"Esperando por ela: '{HISTORY}'." in reply, reply


def test_every_front_the_review_refuses_is_named_in_the_summary(tmp_path, monkeypatch):
    """Two fronts not filed, neither on the other: each has its own "not filed" (#487)."""
    results, tracker, reply = _breakdown(
        tmp_path, monkeypatch, [_front(STORAGE), _front(HISTORY), _front(EXPORT)],
        refused={STORAGE, HISTORY})

    assert tracker.created == [EXPORT]
    assert reply.startswith("1 de 3 registrados."), reply
    assert f"Não registrei: '{STORAGE}', porque o requisito não diz" in reply, reply
    assert f"Não registrei: '{HISTORY}', porque o requisito não diz" in reply, reply


def test_a_row_with_no_front_names_every_front_not_opened_as_before():
    """A row an older worker wrote carries no front (#487): it is said as before, every front not
    opened in its own sentence, whether another landed or none did."""
    from beeverforge.product.authoring import WriteResult

    refused = [WriteResult(ok=False, detail=f"“{STORAGE}” não passou."),
               WriteResult(ok=False, detail=f"“{HISTORY}” não passou.")]

    some = confirm._breakdown_reply([*refused, WriteResult(ok=True, ref="#1")], 66, "", "pt-BR")
    none = confirm._breakdown_reply(refused, 66, "", "pt-BR")

    for reply in (some, none):
        assert STORAGE in reply and HISTORY in reply, reply


def test_a_front_listed_before_the_one_it_builds_on_is_filed_after_it(tmp_path, monkeypatch):
    """A retry files both, in order; the results keep the decomposition's order."""
    results, tracker, _reply = _breakdown(
        tmp_path, monkeypatch, [_front(HISTORY, 2), _front(STORAGE)])

    assert tracker.created == [STORAGE, HISTORY]
    assert [r.ref for r in results] == ["#1000002", "#1000001"]


def test_a_wait_carries_down_the_chain_naming_the_front_not_filed(tmp_path, monkeypatch):
    results, tracker, _reply = _breakdown(
        tmp_path, monkeypatch, [_front(STORAGE), _front(HISTORY, 1), _front(EXPORT, 2)],
        refused={STORAGE})

    assert tracker.created == [HISTORY, EXPORT]
    assert [r.waiting_on for r in results] == ["", STORAGE, STORAGE]


def test_a_waiting_front_the_review_refuses_is_its_own_front_not_filed(tmp_path, monkeypatch):
    """The front on it waits on IT, the root not filed nearest to it."""
    results, tracker, reply = _breakdown(
        tmp_path, monkeypatch, [_front(STORAGE), _front(HISTORY, 1), _front(EXPORT, 2)],
        refused={STORAGE, HISTORY})

    assert tracker.created == [EXPORT]
    assert [r.waiting_on for r in results] == ["", "", HISTORY]
    assert f"'{HISTORY}', porque o requisito não diz qual código o critério cita. " \
           f"Esperando por ela: '{EXPORT}'." in reply, reply


def test_a_front_on_one_that_landed_and_one_that_did_not_waits_on_the_one_not_filed(
        tmp_path, monkeypatch):
    results, tracker, _reply = _breakdown(
        tmp_path, monkeypatch, [_front(STORAGE), _front(HISTORY), _front(EXPORT, 1, 2)],
        refused={HISTORY})

    assert tracker.created == [STORAGE, EXPORT]
    assert results[2].waiting_on == HISTORY


def test_fronts_that_build_on_one_another_in_a_circle_are_not_filed(tmp_path, monkeypatch, caplog):
    """No card of it can be delivered first. How its writer is asked, and what becomes of the rest of
    the breakdown, is in `test_no_circle_of_waits_is_filed_nor_started.py`."""
    with caplog.at_level(logging.INFO, logger="beeverforge.product"):
        results, tracker, _reply = _breakdown(
            tmp_path, monkeypatch, [_front(STORAGE, 2), _front(HISTORY, 1)])

    assert tracker.created == [] and [r.ok for r in results] == [False, False]
    assert "in a circle" in caplog.text


def test_a_position_outside_its_own_breakdown_is_read_as_no_dependency_and_logged(caplog):
    """The decomposition's own answer, read: a front builds only on one of the SAME list. Its own
    position is kept: it is a circle of one, which its writer is asked about."""
    import json

    from tests.test_product_role import _call, _req, _role

    answer = json.dumps({"issues": [
        {"title": STORAGE, "objective": "o", "acceptance_criteria": ["c"], "builds_on": [1, 7]},
        {"title": HISTORY, "objective": "o", "acceptance_criteria": ["c"],
         "builds_on": ["1", "#1", None, "x"]},
    ]})
    role, harness = _role(answer=answer)

    with caplog.at_level(logging.INFO, logger="beeverforge.product.role"):
        res = _call(role, "issues_for", requirement=_req(66), sources=[])

    assert [i.builds_on for i in res.issues] == [[1], [1]]
    assert "builds on [1, 7]; read as [1]" in caplog.text
    assert '"builds_on": [int]' in harness.prompts[0], "the decomposition is never asked"


def test_a_front_waiting_on_one_not_filed_is_filed_never_logged_as_held(tmp_path, monkeypatch,
                                                                         caplog):
    """`BEEVERFORGE_PRODUCT_WRITE_HELD` counts writes the module decided not to start (review of
    #586): a front on one not filed is started now (#487), so nothing is logged as held."""
    with caplog.at_level(logging.INFO, logger="beeverforge.product"):
        _breakdown(tmp_path, monkeypatch, [_front(STORAGE), _front(HISTORY, 1)],
                   refused={STORAGE})

    assert "BEEVERFORGE_PRODUCT_WRITE_HELD" not in caplog.text
    assert "WRITE_FAILED" not in caplog.text


def test_a_front_past_the_budget_is_logged_as_held(tmp_path, monkeypatch, caplog):
    from beeverforge.product import cards

    monkeypatch.setattr(cards, "BREAKDOWN_BUDGET_SECONDS", -1)
    with caplog.at_level(logging.INFO, logger="beeverforge.product"):
        results, tracker, _reply = _breakdown(tmp_path, monkeypatch, [_front(STORAGE)])

    assert tracker.created == [] and [r.ok for r in results] == [False]
    assert "BEEVERFORGE_PRODUCT_WRITE_HELD act=break a requirement into work — breakdown " \
           "budget spent" in caplog.text
    assert "WRITE_FAILED" not in caplog.text


def test_a_position_written_as_a_whole_float_is_read_and_a_fraction_is_not():
    """Models emit `2.0` for an integer (review of #586); `2.5` is no position."""
    draft = IssueDraft(title=HISTORY, objective="o", acceptance_criteria=["c"],
                       builds_on=[2.0, "2.0", 2.5, "#3", "nan", "inf"])

    assert draft.builds_on == [2, 2, 3]


def test_ordering_the_fronts_does_not_edit_them():
    """A circle keeps its own order without stripping what each front said it builds on."""
    from beeverforge.product.module import _filing_order

    fronts = [_front(STORAGE, 2), _front(HISTORY, 1)]

    assert _filing_order(fronts) == [0, 1]
    assert [f.builds_on for f in fronts] == [[2], [1]]
