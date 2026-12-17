"""What a person's yes performed is the platform's record, card by card, and the role reads it as
such at its next turn (the sandbox check of 2026-12-12).

THE CHECK. A batch of two waits was confirmed by a yes that restated it; the reply said "Done: 2
of 2 written, each on its own card" (in the person's language), and both cards were written
(`BEEVERFORGE_PRODUCT_BATCH_WRITTEN … written=2 refused=0`). At the NEXT turn the role wrote, in
the same language: "A correction to my previous message: I should not have said Done. I cannot see
whether the two waits of #27 and #28 were really recorded, only that the proposal went on after
your yes."

WHY. The executor's sentence was recorded as an ordinary line of the role — the role read "Done"
as words IT had said — and its prompt told it that a write's "result never comes back to you, so
you cannot know whether anything was recorded". Nothing told it which line was the platform's
record of a write. That is true of every yes, a single act's too.

NOW every yes's executor says what it performed, card by card (`confirm` — written, or not and
why), and that travels on the reply: recorded on its transcript row (`transcript.PERFORMED_MARK`),
rendered to the role at its next turn as THE PLATFORM's line with each card's outcome, carried on
the `reply` frame and the history's turns as `performed`; and the prompt says such a line is the
record of what was written.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.product.authoring import WriteResult
from beeverforge.product.role import read_answer
from tests.the_chat_turn import chat_turn
from tests.the_sink_door import SINK_DOOR

ADMIN, KEY = "UADM", "C1"
TWO = ("Duas esperas, como pediu.\n[[ESPERA: #27; #26; reconciliação]]\n"
       "[[ESPERA: #28; #26; reconciliação]]")


class _Sink:
    def __init__(self) -> None:
        self.rows: list[dict] = []

    def record(self, rec) -> bool:
        # THE ROW AS THE STORE KEEPS IT, its conversation (`ticket`) and who said it included:
        # the transcript reads a conversation back by both
        self.rows.append({"project": rec.project, "kind": rec.kind, "ts": rec.ts,
                          "ticket": rec.ticket, "role": rec.role, "extra": dict(rec.extra)})
        return True

    def of_kind(self, project: str, kind: str, limit: int) -> list[dict]:
        rows = [r for r in self.rows if r["project"] == project and r["kind"] == kind]
        rows.sort(key=lambda r: str(r["ts"]))
        return rows[-limit:]


@pytest.fixture(autouse=True)
def sink(monkeypatch):
    from beeverforge.product import staging as _staging

    s = _Sink()
    monkeypatch.setattr(SINK_DOOR, lambda: s)
    monkeypatch.setattr("beeverforge.observability.query.records_of_kind",
                        lambda project, kind, limit=500, **kw: s.of_kind(project, kind, limit))
    monkeypatch.setattr(_staging, "_PENDING", {})
    monkeypatch.setattr(_staging, "_EXPIRED_TOMBSTONES", {})
    return s


class _Module:
    """The model's replies in order, the conversation block each turn was handed, and every write
    — a card in `refuse` is refused by its door."""

    def __init__(self, *said: str, refuse: dict[str, str] | None = None) -> None:
        self.said, self.refuse = list(said), dict(refuse or {})
        self.conversations: list[str] = []
        self.wrote: list[tuple] = []

    def context(self):
        return SimpleNamespace(available=True, corpus=SimpleNamespace(by_number=lambda n: None),
                               reason="")

    def answer(self, question, *, conversation="", **_):
        self.conversations.append(conversation)
        return read_answer(self.said.pop(0) if self.said else "Ok.")

    def confirmed(self, *_a, **_k):
        raise AssertionError("a restating yes reached the judge")

    def correct_split(self, number, **kw):
        self.wrote.append(("correct_split", number, kw))
        if f"#{number}" in self.refuse:
            return WriteResult(ok=False, ref=f"#{number}", refusal="not_waiting",
                               detail=self.refuse[f"#{number}"])
        return WriteResult(ok=True, ref=f"#{number}")

    def settle_acceptance(self, *_a, **_k):
        return None

    def close_decisions_answered(self, **_):
        return 0

    def record_decisions(self, *_a, **_k):
        return None


class _Project:
    name, language, channel = "books", "pt-BR", "panel"

    def __init__(self) -> None:
        self.product = SimpleNamespace(admins=[ADMIN], agent_name="Nina", docs_repo="a/docs",
                                       channel_id=KEY, enabled=True, docs_branch="main",
                                       accept_on_behalf=False)


def _turn(module: _Module, text: str):
    from beeverforge.product.engine import Message, turn

    return turn(_Project(), Message(project="books", conversation=KEY, room=KEY, speaker=ADMIN,
                                    text=text, via="slack"), module=module)


def _say(module: _Module, text: str) -> str:
    return str(chat_turn(_Project(), text=text, user=ADMIN, thread=KEY, channel=KEY,
                         module=module) or "")


def _platform_line(block: str, needle: str) -> str:
    return next((line for line in block.splitlines() if needle in line), "")


# ── the check ───────────────────────────────────────────────────────────────────────────────────

def test_THE_CHECK_after_a_confirmed_batch_the_next_turn_reads_each_write_as_the_platforms():
    from beeverforge.product.engine import engine_said

    module = _Module(TWO, "Ficaram registadas.")
    _say(module, "registem as esperas do #27 e do #28 pelo #26")
    done = _say(module, "Sim. Regista que o #27 e o #28 esperam pelo #26.")
    assert "2 de 2" in done and len(module.wrote) == 2, done

    _say(module, "e agora, ficaram mesmo registadas?")

    block = module.conversations[-1]
    line = _platform_line(block, "2 de 2")
    assert line, block
    assert engine_said("platform", language="pt-BR") in line, line
    written = engine_said("performed_written", language="pt-BR")
    assert f"#27 {written}" in line and f"#28 {written}" in line, line


def test_the_reply_to_the_yes_carries_what_it_performed_card_by_card():
    module = _Module(TWO)
    _say(module, "registem as esperas")

    replies = _turn(module, "Sim. Regista que o #27 e o #28 esperam pelo #26.")

    performed = [r.performed for r in replies if getattr(r, "performed", None)]
    assert performed, replies
    rows = performed[0]
    assert [(p.card, p.written) for p in rows] == [("#27", True), ("#28", True)], rows
    assert all(p.act == "waits" and p.said for p in rows), rows


def test_a_card_refused_in_the_batch_is_recorded_as_not_written_with_why():
    from beeverforge.product.engine import engine_said

    module = _Module(TWO, "Ok.", refuse={"#28": "o #28 já começou."})
    _say(module, "registem as esperas")
    _say(module, "Sim. Regista que o #27 e o #28 esperam pelo #26.")
    _say(module, "e agora?")

    line = _platform_line(module.conversations[-1], "1 de 2")
    assert f"#27 {engine_said('performed_written', language='pt-BR')}" in line, line
    assert f"#28 {engine_said('performed_not_written', language='pt-BR')}" in line, line
    assert "o #28 já começou." in line, line


def test_a_single_act_confirmed_by_a_restating_yes_is_read_the_same_way():
    from beeverforge.product.engine import engine_said

    module = _Module("Uma espera.\n[[ESPERA: #27; #26; reconciliação]]", "Ok.")
    _say(module, "regista a espera do #27")
    _say(module, "Sim. Regista que o #27 espera pelo #26.")
    _say(module, "e agora?")

    block = module.conversations[-1]
    line = next((x for x in block.splitlines()
                 if engine_said("platform", language="pt-BR") in x), "")
    assert f"#27 {engine_said('performed_written', language='pt-BR')}" in line, block


def test_a_click_records_what_it_performed_on_the_answer_row(sink):
    from beeverforge.memory import transcript
    from beeverforge.product.confirm import answer_staged
    from beeverforge.product.staging import key_for, pending_for, proposal_token

    module = _Module(TWO)
    _say(module, "registem as esperas")
    key = key_for(KEY, ADMIN)
    token = proposal_token(key, pending_for(key, project=_Project()))

    code, _said = answer_staged(_Project(), token=token, approved=True, user=ADMIN,
                                module=module, via="panel")

    assert code == "done"
    rows = [r for r in sink.rows if (r["extra"] or {}).get(transcript.PERFORMED_MARK)]
    assert rows and [p["card"] for p in rows[-1]["extra"][transcript.PERFORMED_MARK]] == [
        "#27", "#28"], rows


# ── the frames ──────────────────────────────────────────────────────────────────────────────────

def test_the_reply_frame_and_the_history_turn_carry_what_was_performed():
    from beeverforge.api.events import ReplyData, Turn

    rows = [{"act": "waits", "card": "#27", "written": True, "said": "Registrado."}]
    ReplyData.model_validate({"seq": 1, "id": "1.0", "text": "x", "type": "answer",
                              "in_reply_to": "m1", "options": None, "proposal": None,
                              "batch": None, "final": True, "took_s": None, "filed": [],
                              "performed": rows})
    assert "performed" in ReplyData.model_json_schema()["required"]
    Turn.model_validate({"role": "agent", "actor": "Nina", "text": "x", "ts": "t", "id": "",
                         "in_reply_to": "", "mine": False, "overheard": False, "took_s": None,
                         "performed": rows})


def test_the_live_frame_of_the_answer_carries_what_was_performed():
    import asyncio

    from beeverforge.api.product_chat import Subscriber, frames_of

    sub = Subscriber(person=ADMIN, own="", product="books", project="books", conversation=KEY,
                     may_read_room=True, frames=asyncio.Queue())
    rows = [{"act": "waits", "card": "#27", "written": True, "unchanged": False,
             "said": "Registrado."}]
    entry = {"seq": 3, "type": "reply", "final": True,
             "replies": [{"text": "Feito", "kind": "answer", "performed": rows},
                         {"text": "x", "kind": "answer"}]}

    frames = frames_of(entry, sub)

    assert frames[0]["performed"] == rows and frames[1]["performed"] == [], frames


def test_performed_rows_are_bounded_and_say_nothing_they_were_not_given():
    from beeverforge.memory import transcript

    many = [{"act": "waits", "card": f"#{n}", "written": True, "said": "x" * 2000}
            for n in range(100)]
    kept = transcript.performed_rows(many)

    assert len(kept) == transcript.PERFORMED_MAX and all(len(r["said"]) <= 400 for r in kept)
    assert transcript.performed_rows([{"card": "#1"}, "junk", None]) == [
        {"act": "", "card": "#1", "written": False, "unchanged": False, "said": ""}]


# ── the prompt ──────────────────────────────────────────────────────────────────────────────────

def test_the_prompt_says_the_platforms_line_is_the_record_of_what_was_written():
    from beeverforge.product.role import ProductRole

    said = "\n".join(ProductRole(None)._agency_section())

    assert "never comes back to you" not in said, said
    assert "platform's own line" in said, said


@pytest.mark.parametrize("language", ["en", "pt-BR", "pt-PT"])
def test_the_platforms_labels_are_said_in_the_readers_language(language):
    from beeverforge.product.engine import engine_said

    keys = ("platform", "performed_written", "performed_not_written", "performed_unchanged")
    said = [engine_said(k, language=language) for k in keys]
    assert all(said) and len(set(said)) == len(keys), said
    if language != "en":
        assert said != [engine_said(k, language="en") for k in keys]
    if language == "pt-PT":
        # NOT BRAZILIAN in a European reader's pack (the review of the fix): no gerund
        assert not any(w.endswith("ndo") for s in said for w in s.replace(")", " ").split()), said


# ── the review of the fix ───────────────────────────────────────────────────────────────────────

class _AlreadyThere:
    """A module whose every write finds what it was asked for already there (`existed`), or —
    `existed=False` — writes it now."""

    def __init__(self, existed: bool = True) -> None:
        self.existed = existed

    def __getattr__(self, name):
        def write(*_a, **_k):
            if name == "answer_the_tech_lead":   # its own result: `already` names where
                return SimpleNamespace(ok=True, ack="", already="the card #27" * self.existed)
            return WriteResult(ok=True, existed=self.existed, ref="#27")
        return write


_FOUND_THERE = {
    "defect": {"restated": "the export breaks", "number": 27},
    "ticket": {"title": "Export the statement"},
    "accept": {"number": 7},
    "decision": {"number": 7, "decision": "monthly"},
    "correct": {"number": 27, "text": "the new text"},
    "refine": {"number": 27},
    "tl_answer": {"number": 27},
}


def _project_en():
    return SimpleNamespace(name="books", language="en",
                           product=SimpleNamespace(agent_name="Nina", admins=[ADMIN]))


@pytest.mark.parametrize("kind", sorted(_FOUND_THERE))
def test_a_yes_that_found_it_already_there_is_never_recorded_as_written(kind):
    """THE REVIEW OF THE FIX: an executor said a plain sentence for a yes that wrote nothing —
    the card, the decision, the acceptance, the criteria were already there — and the row said
    `written`. The platform's record then told the role a write happened that did not."""
    from beeverforge.product import confirm

    entry = {**_FOUND_THERE[kind], "kind": kind}
    said = confirm._EXECUTORS[kind](_project_en(), entry, module=_AlreadyThere(), user=ADMIN,
                                    lang="en")
    row = confirm._performed_row(entry, said)
    assert row["written"] is False and row["unchanged"] is True, (kind, row)

    fresh = confirm._EXECUTORS[kind](_project_en(), entry, module=_AlreadyThere(existed=False),
                                     user=ADMIN, lang="en")
    row = confirm._performed_row(entry, fresh)
    assert row["written"] is True and row["unchanged"] is False, (kind, row)


def test_a_breakdown_that_waits_for_the_code_is_recorded_as_unchanged(monkeypatch):
    from beeverforge.product import breaking, confirm

    monkeypatch.setattr(breaking, "start_now", lambda *a, **k: breaking.WAITS)
    entry = {"kind": "breakdown", "number": 7}
    said = confirm._EXECUTORS["breakdown"](_project_en(), entry, module=_AlreadyThere(),
                                           user=ADMIN, lang="en")

    row = confirm._performed_row(entry, said)
    assert row == {**row, "act": "breakdown", "card": "REQ-0007", "written": False,
                   "unchanged": True}, row


def test_a_refused_single_act_is_recorded_as_not_written_with_why():
    from beeverforge.product import confirm

    said = confirm._refused(WriteResult(ok=False, refusal="not_waiting", detail="it started."),
                            "en")
    row = confirm._performed_row({"kind": "waits", "number": 27}, said)

    assert row == {"act": "waits", "card": "#27", "written": False, "unchanged": False,
                   "said": "it started."}, row


def test_a_card_the_batch_found_unchanged_is_recorded_so(monkeypatch):
    from beeverforge.product import confirm

    def already(project, item, **_):
        return (confirm.Already("#27 already waited for #26.") if item["number"] == 27
                else "#28 now waits for #26.")

    monkeypatch.setitem(confirm._EXECUTORS, "waits", already)
    said = confirm._confirm_batch(_project_en(), {"of": "waits", "items": [
        {"number": 27}, {"number": 28}]}, module=_AlreadyThere(), user=ADMIN, lang="en")

    rows = {r["card"]: r for r in said.performed}
    assert rows["#27"]["written"] is False and rows["#27"]["unchanged"] is True, rows
    assert rows["#28"]["written"] is True and rows["#28"]["unchanged"] is False, rows


def test_the_role_reads_an_unchanged_card_as_unchanged():
    from beeverforge.memory import transcript
    from beeverforge.memory.transcript import Turn

    turn = Turn(role="agent", ts="t", actor="Nina", text="Already there.", performed=(
        {"act": "accept", "card": "REQ-0007", "written": False, "unchanged": True, "said": "x"},
        {"act": "waits", "card": "#28", "written": False, "unchanged": False, "said": "busy"}))

    (line,) = transcript.render_lines([turn], agent_name="Nina",
                                      platform=("the platform", "written", "not written",
                                                "unchanged"))
    assert "[REQ-0007 unchanged; #28 not written (busy)]" in line, line


def test_a_row_stored_before_the_field_reads_as_it_was_written():
    from beeverforge.memory import transcript

    (row,) = transcript.performed_rows([{"act": "waits", "card": "#27", "written": True,
                                         "said": "ok"}])
    assert row == {"act": "waits", "card": "#27", "written": True, "unchanged": False,
                   "said": "ok"}


def test_the_history_turn_carries_what_was_performed(sink):
    from beeverforge.memory import transcript

    module = _Module(TWO, "Ok.")
    _say(module, "registem as esperas")
    _say(module, "Sim. Regista que o #27 e o #28 esperam pelo #26.")

    turns = transcript.recent(_Project(), thread=KEY, budget=10_000)
    performed = [t for t in turns if getattr(t, "performed", ())]
    assert [r["card"] for r in performed[-1].performed] == ["#27", "#28"], turns


@pytest.mark.asyncio
async def test_the_click_s_answer_carries_what_was_performed(monkeypatch):
    """The page that clicked reads what its yes performed as the chat frame carries it — the
    worker's answer and the action's `done` both (the review of the fix)."""
    from beeverforge.actions import catalog
    from tests.test_the_confirmation_executor import _actor, _Engine, _returns

    rows = [{"act": "waits", "card": "#27", "written": True, "unchanged": False, "said": "ok"}]
    monkeypatch.setattr(catalog, "_product_module",
                        lambda _name, **_kw: (object(), _Project(), None))
    monkeypatch.setattr(catalog, "_connected", _returns(_Engine(
        {"outcome": "done", "message": "Feito.", "performed": rows})))

    result = await catalog._product_answer(project="books", token="C0PROD|abc",
                                           answer="approve", by=_actor(), yes=True)

    assert result.ok and result.data["performed"] == rows, result


@pytest.mark.asyncio
async def test_the_worker_s_answer_carries_what_was_performed(monkeypatch):
    from beeverforge.product import confirm
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime.temporal import activities
    from beeverforge.runtime.temporal.io import ProductAnswerInput

    rows = [{"act": "waits", "card": "#27", "written": True, "unchanged": False, "said": "ok"}]
    monkeypatch.setattr(ProjectRegistry, "get", lambda self, name: _Project())
    monkeypatch.setattr("beeverforge.product.module.ProductModule", lambda *a, **k: object())
    monkeypatch.setattr(confirm, "answer_staged", lambda *a, **k: (
        "done", confirm.Performed("Feito.", performed=rows)))

    result = await activities.product_role_answer(ProductAnswerInput(
        project="books", token="C1|x", approved=True, actor=ADMIN, via="panel"))

    assert result["performed"] == rows, result



# ── the second review of the fix: every yes after which nothing was written ───────────────────

class _NothingLands:
    """A module whose every write lands nothing: no result at all, or a refusal per card."""

    def __init__(self, refused: bool = False) -> None:
        self.refused = refused

    def _results(self, numbers):
        return [WriteResult(ok=False, ref=f"#{n}", refusal="", detail="the board is closed.")
                for n in numbers] if self.refused else []

    def promote(self, numbers, **_):
        return self._results(numbers)

    def reorder(self, numbers, **_):
        return self._results(numbers)

    def drop(self, *_a, **_k):
        return WriteResult(ok=True, existed=True, ref="")


@pytest.mark.parametrize(("kind", "entry"), [("queue", {"numbers": ["27", "28"]}),
                                             ("reorder", {"numbers": ["27", "28"]})])
def test_a_yes_that_moved_nothing_is_never_recorded_as_written(kind, entry):
    from beeverforge.product import confirm

    entry = {**entry, "kind": kind}
    said = confirm._EXECUTORS[kind](_project_en(), entry, module=_NothingLands(), user=ADMIN,
                                    lang="en")

    rows = getattr(said, "performed", None) or [confirm._performed_row(entry, said)]
    assert rows and not any(r["written"] for r in rows), (kind, rows)


@pytest.mark.parametrize("kind", ["queue", "reorder"])
def test_a_yes_on_several_cards_is_recorded_card_by_card(kind, monkeypatch):
    """One row per card: the ones the board took written, the ones it refused not, with why — a
    partial failure was one row reading `written`."""
    from beeverforge.product import confirm

    class _Half(_NothingLands):
        def _results(self, numbers):
            return [WriteResult(ok=True, ref="#27"),
                    WriteResult(ok=False, ref="#28", refusal="", detail="it is closed.")]

    entry = {"kind": kind, "numbers": ["27", "28"]}
    said = confirm._EXECUTORS[kind](_project_en(), entry, module=_Half(), user=ADMIN, lang="en")

    rows = {r["card"]: r for r in said.performed}
    assert rows["#27"]["written"] is True and rows["#28"]["written"] is False, rows
    assert "it is closed." in rows["#28"]["said"], rows


def test_a_requirement_dropped_before_is_recorded_as_unchanged():
    from beeverforge.product import confirm

    entry = {"kind": "drop", "number": 7}
    said = confirm._EXECUTORS["drop"](_project_en(), entry, module=_NothingLands(), user=ADMIN,
                                      lang="en")

    row = confirm._performed_row(entry, said)
    assert row["written"] is False and row["unchanged"] is True and row["card"] == "REQ-0007"


@pytest.mark.parametrize("instruction", ["", "Use the monthly totals."])
def test_an_instruction_not_written_is_never_recorded_as_written(instruction, monkeypatch):
    from beeverforge.product import confirm, shared_files

    monkeypatch.setattr(shared_files, "instruct_card", lambda *a, **k: SimpleNamespace(
        ok=False, why="the card is closed"))
    entry = {"kind": "instruct", "number": "#27", "instruction": instruction}
    said = confirm._EXECUTORS["instruct"](_project_en(), entry, module=_NothingLands(),
                                          user=ADMIN, lang="en")

    row = confirm._performed_row(entry, said)
    assert row["written"] is False and row["unchanged"] is False, row


def test_files_none_of_which_was_filed_are_never_recorded_as_written(monkeypatch):
    from beeverforge.product import confirm, shared_files

    failed = SimpleNamespace(name="spec.pdf", title="Spec", path="", why="too large")
    monkeypatch.setattr(shared_files, "file_them", lambda *a, **k: ([], [failed]))
    entry = {"kind": "file", "files": [{"name": "spec.pdf"}]}
    said = confirm._EXECUTORS["file"](_project_en(), entry, module=_NothingLands(), user=ADMIN,
                                      lang="en")

    row = confirm._performed_row(entry, said)
    assert row["written"] is False, row


def test_a_requirement_draft_never_names_a_card():
    """A draft's `number` is the staged prediction, and a requirement is no card: its row names
    no `#7` (the second review of the fix)."""
    from beeverforge.product import confirm

    row = confirm._performed_row({"kind": "draft", "number": 7}, "Recorded.")
    assert not row["card"].startswith("#"), row


def test_the_event_model_declares_unchanged():
    from beeverforge.api.events import ReplyData

    schema = ReplyData.model_json_schema()
    assert "unchanged" in schema["$defs"]["Performed"]["properties"], schema["$defs"]
