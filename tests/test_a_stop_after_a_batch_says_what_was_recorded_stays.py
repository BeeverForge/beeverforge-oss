"""A Stop after a batch of decisions knows what the batch wrote, and loses none of its cards (#1016).

The batch of decisions runs the confirmation's executors itself, one card at a time
(`confirm._confirm_batch`), so it counts each card it wrote as `confirm` counts an act; the cards
the product's semaphore refused are PUT BACK under the person's yes, as a single act refused for
contention is; and a yes is counted as a write when what it performed says so (`confirm._written`):
an act found already so, or one after which nothing was written, is no write, here as in the
record the role reads at its next turn."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.product import confirm, engine, staging, stop, voice
from beeverforge.product.authoring import WriteResult
from beeverforge.product.engine import Message
from tests.test_a_stop_after_a_write_says_what_was_recorded_stays import (
    ADMIN,
    STAYS,
    _the_yes_is_theirs,
)
from tests.test_the_po_streams_its_answer_and_can_be_stopped import (  # noqa: F401 — the bed
    _Module,
    _project,
    _Staged,
    memory,
    metered,
)

CARDS = ("301", "302", "303")


def _a_batch_staged(project, cards=CARDS) -> None:
    items = [{"kind": "waits", "number": n, "depends_on": [f"#{int(n) + 100}"],
              "reason": "consolidated reconciliation"} for n in cards]
    staging.remember(staging.key_for("C0PROD", ADMIN),
                     {"kind": "batch", "of": "waits", "items": items}, project=project,
                     person=ADMIN)


class _WritesTheWaits(_Module):
    """Each card's wait written through `correct_split`, a door this stand-in counts nothing at.
    At `stop_at` the person presses Stop; with `heard` the card's write then reaches a model call
    that hears it (`stop.checkpoint`, as `cards.in_a_room` does). The cards in `busy` are refused
    by the product's semaphore, once."""

    def __init__(self, tmp_path, stopper, *, stop_at: str, heard: bool, busy=()) -> None:
        super().__init__(tmp_path, "unused", _Staged())
        self.stopper, self.stop_at, self.heard = stopper, stop_at, heard
        self.busy, self.written = set(busy), []

    def correct_split(self, number, *, actor, depends_on, because=""):
        if number == self.stop_at:
            self.stopper.request("ana")
            if self.heard:
                stop.checkpoint()
        if number in self.busy:
            self.busy.discard(number)
            self.__dict__.setdefault("_write_outcomes", []).append("refused")
            return WriteResult(ok=False, ref=f"#{number}", detail="o produto está ocupado")
        self.written.append(number)
        return WriteResult(ok=True, ref=f"#{number}")


def _yes(project, module, stopper, at: str = "m2"):
    return engine.turn(project, Message(project="books", conversation="C0PROD", room="C0PROD",
                                        speaker=ADMIN, text="sim", id=at),
                       module=module, halt=stopper)


def test_a_stop_part_way_through_a_batch_says_the_cards_written_stay(tmp_path, memory, metered):  # noqa: F811
    """The second card's model call hears the Stop: the first card is written, and stays."""
    project, stopper = _project(), stop.TurnStop()
    _a_batch_staged(project)
    module = _WritesTheWaits(tmp_path, stopper, stop_at="302", heard=True)

    said = _yes(project, module, stopper)

    assert module.written == ["301"], "the scene was not set: the batch did not stop at #302"
    assert [r.text for r in said if r.kind != "receipt"][-1] == STAYS
    assert all("Nada foi registrado" not in r["text"] for r in memory.rows)


def test_a_batchs_cards_the_semaphore_refused_are_not_lost_to_a_stop_pressed_meanwhile(
        tmp_path, memory, metered):  # noqa: F811
    """#302 is refused for contention as the person presses Stop: it is put back under their
    yes, for the next one, and the cards written are not written again."""
    project, stopper = _project(), stop.TurnStop()
    _a_batch_staged(project)
    module = _WritesTheWaits(tmp_path, stopper, stop_at="302", heard=False, busy={"302"})

    _yes(project, module, stopper)

    assert module.written == ["301", "303"]
    waiting = staging.find_waiting("C0PROD", "C0PROD", project=project, person=ADMIN)[1]
    assert waiting is not None and waiting.get("kind") == "batch", "the yes to #302 was lost"
    assert [i["number"] for i in waiting["items"]] == ["302"]
    assert confirm._PUT_BACK not in waiting, "the mark of a put-back was staged with it"


# ── a yes is a write when what it performed says so ──────────────────────────────────────────────

@pytest.mark.parametrize("said, wrote", [
    (lambda: "fechado.", True),
    (lambda: confirm.Already("já estava fechado."), False),
    (lambda: confirm.Unwritten("a instrução estava vazia."), False),
    (lambda: confirm.Filings("nada arquivado.", filed=[]), False),
    (lambda: confirm.Filings("arquivado.", filed=[{"id": "d1", "name": "a.md", "cards": []}]),
     True),
], ids=["written", "already", "unwritten", "nothing-filed", "filed"])
def test_a_yes_counts_as_a_write_as_what_it_performed_says(monkeypatch, said, wrote):
    module = SimpleNamespace()
    _the_yes_is_theirs(monkeypatch, {"kind": "close"})
    monkeypatch.setitem(confirm._EXECUTORS, "close",
                        lambda project, entry, *, module, user, lang: said())

    out = confirm.confirm(_project(), key="k", entry={"kind": "close"}, module=module, user=ADMIN)

    assert [row["written"] for row in out.performed] == [wrote]
    assert engine._wrote_so_far(module) is wrote


@pytest.mark.parametrize("cards, wrote", [
    ({"301": "already", "302": "already"}, False),
    ({"301": "already", "302": "written"}, True),
    ({"301": "refused", "302": "refused"}, False),
], ids=["every-card-already-so", "one-written", "every-card-refused"])
def test_a_batch_counts_the_cards_it_wrote_and_no_other(monkeypatch, cards, wrote):
    module = SimpleNamespace()
    entry = {"kind": "batch", "of": "waits",
             "items": [{"kind": "waits", "number": n} for n in cards]}
    _the_yes_is_theirs(monkeypatch, entry)
    outcome = {"already": lambda n: confirm.Already(f"#{n} já esperava."),
               "written": lambda n: f"#{n} espera.",
               "refused": lambda n: confirm.Refused(f"#{n} recusado.", refusal="denied")}
    monkeypatch.setitem(confirm._EXECUTORS, "waits",
                        lambda project, item, *, module, user, lang:
                        outcome[cards[item["number"]]](item["number"]))
    halt = stop.TurnStop()

    with stop.holding(halt):
        confirm.confirm(_project(), key="k", entry=entry, module=module, user=ADMIN)

    assert bool(halt.writes) is wrote
    assert engine._wrote_so_far(module) is wrote


def test_the_line_a_stopped_batch_says_is_the_one_for_a_write():
    """The sentence the tests above read, so a change of wording fails here and not as a
    mystery there."""
    assert STAYS == voice.stopped(language="pt-BR", wrote=True) != voice.stopped(
        language="pt-BR", wrote=False)
