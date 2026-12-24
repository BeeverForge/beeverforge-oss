"""A decision a person confirmed is written, or the reply says it was not: "recorded" is never said over
nothing.

WHAT HAPPENED. In one evening a person confirmed what a dozen cards wait for and asked for cards to be
queued. The reply said the waits were recorded over a proposal of five other cards; the sentence that
named the twelve was dropped with the proposal, no wait was ever staged, and the platform saw it — it
logged that the reply claimed a write the turn did not make — and only watched. The next morning the
same role answered that the twelve were not recorded, and that it could not say which seven of the
cards the evening's confirmation covered.

THE RULES.
  1. Each card is said, and recorded, by what its own write came to: written, already so, refused — or
     sent and not readable, which is never "recorded".
  2. What every yes of the conversation wrote — the cards, the decision, who, when, and the result — is in
     the role's own files, whole, so a question about it days later has an answer.
"""

from __future__ import annotations

from types import SimpleNamespace

from beeverforge.product import confirm as confirm_module
from beeverforge.product import facts, staging
from beeverforge.product.authoring import WriteResult

ADMIN, KEY = "UADM", "C1"


class _Project:
    name, language, channel = "books", "en", "panel"
    product = SimpleNamespace(admins=[ADMIN], agent_name="Nina", docs_repo="a/docs",
                              channel_id=KEY, enabled=True, docs_branch="main",
                              accept_on_behalf=False)


class _Holds:
    """A module that writes what a card waits for and reads it back, as the real one does. `lost`
    are the cards whose write is not there afterwards, `unread` the ones that cannot be read."""

    def __init__(self, *, lost=(), unread=(), refuse=None):
        self.lost, self.unread, self.held = set(lost), set(unread), {}
        self.refuse, self.wrote = dict(refuse or {}), []

    def correct_split(self, number, *, actor, depends_on, **kw):
        number = str(number)
        if f"#{number}" in self.refuse:
            return WriteResult(ok=False, detail=self.refuse[f"#{number}"])
        self.wrote.append(number)
        if number not in self.lost:
            self.held[number] = [str(w).lstrip("#") for w in depends_on]
        return WriteResult(ok=True, ref=f"#{number}")

    def waits_held(self, number):
        number = str(number).lstrip("#")
        return None if number in self.unread else self.held.get(number, [])


def _waits(card: str) -> dict:
    return {"kind": "waits", "number": card, "depends_on": ["401"]}


def _yes(module, *cards: str, monkeypatch):
    """The yes to the waits of `cards`, shown together, performed by the executor the session's door
    calls (`confirm.confirm`)."""
    from beeverforge.memory import transcript

    monkeypatch.setattr(transcript, "record", lambda *a, **k: "")
    monkeypatch.setattr(staging, "_PENDING", {})
    parts = [_waits(card) for card in cards]
    entry = parts[0] if len(parts) == 1 else {"kind": "together", "parts": parts}
    key = staging.key_for(KEY, ADMIN)
    staging.remember(key, {**entry, "channel": KEY, "asked_by": ADMIN}, person=ADMIN,
                     project=_Project())
    return confirm_module.confirm(_Project(), key=key,
                                  entry=staging.pending_for(key, project=_Project()),
                                  module=module, user=ADMIN, lang="en")


# ── each card by its own outcome ───────────────────────────────────────────────────────────────

def test_one_failed_write_and_the_others_written_each_have_their_own_result(monkeypatch):
    module = _Holds(refuse={"#302": "#302 is closed"})

    reply = _yes(module, "301", "302", "303", monkeypatch=monkeypatch)

    rows = [(r["act"], r["card"], r["written"]) for r in reply.performed]
    assert rows == [("waits", "#301", True), ("waits", "#302", False),
                    ("waits", "#303", True)], rows
    assert "#302 is closed" in reply and {r["by"] for r in reply.performed} == {ADMIN}


def test_a_write_the_card_does_not_hold_is_never_said_to_be_recorded(monkeypatch):
    reply = _yes(_Holds(lost=["301"]), "301", monkeypatch=monkeypatch)

    assert isinstance(reply, confirm_module.NotDone), type(reply)
    assert "does not say so" in reply and reply.performed[0]["written"] is False, reply


def test_a_write_that_cannot_be_read_back_is_said_as_that(monkeypatch):
    reply = _yes(_Holds(unread=["302"]), "301", "302", monkeypatch=monkeypatch)

    by_card = {r["card"]: r for r in reply.performed}
    assert by_card["#301"]["written"] is True and by_card["#302"]["written"] is False
    assert "could not read" in by_card["#302"]["said"], by_card


def test_a_decision_the_card_already_holds_is_unchanged_and_a_retry_writes_it_once(monkeypatch):
    class _Again(_Holds):
        def correct_split(self, number, **kw):
            held = self.held.get(str(number)) == [str(w).lstrip("#") for w in kw["depends_on"]]
            if held:
                return WriteResult(ok=True, existed=True, ref=f"#{number}")
            return super().correct_split(number, **kw)

    module = _Again()
    module.held = {"301": ["401"]}

    reply = _yes(module, "301", "302", monkeypatch=monkeypatch)

    assert module.wrote == ["302"]
    assert {r["card"]: (r["written"], r["unchanged"]) for r in reply.performed} == {
        "#301": (False, True), "#302": (True, False)}


def test_the_real_module_reads_back_what_a_card_waits_for(monkeypatch):
    from beeverforge.adapters.tracker.parse import parse_ticket_body
    from beeverforge.product.module import ProductModule

    module = ProductModule.__new__(ProductModule)
    card = parse_ticket_body(id="#301", title="t", body="---\ndepends_on: ['#401']\n---\nx", repo="")
    monkeypatch.setattr(ProductModule, "_tracker", lambda self: SimpleNamespace(
        get_ticket=lambda ref: card))
    assert module.waits_held("301") == ["401"]

    def _fails(ref):
        raise RuntimeError("429")

    monkeypatch.setattr(ProductModule, "_tracker", lambda self: SimpleNamespace(get_ticket=_fails))
    assert module.waits_held("301") is None


# ── 4. what was written can be asked about later ───────────────────────────────────────────────

def _row(ts: str, card: str, act: str, written: bool, *, said: str = "", by: str = "",
         unchanged: bool = False) -> dict:
    return {"ts": ts, "role": "agent", "extra": {"performed": [
        {"act": act, "card": card, "written": written, "unchanged": unchanged,
         "said": said or f"{card} now waits for #22.", "by": by}]}}


def test_every_card_every_yes_covered_is_in_the_roles_files_whole():
    rows = [_row(f"2026-03-04T10:{n:02d}:00+00:00", f"#{100 + n}", "waits", n != 7,
                 said="#107 is closed" if n == 7 else "", by=ADMIN) for n in range(12)]

    files, gaps = facts.gather("acme", None, read=lambda name: [], written=lambda: rows,
                               speaker=ADMIN)

    text = files["decisions.md"]
    assert all(f"#{100 + n}" in text for n in range(12)), text
    line = next(x for x in text.splitlines() if "#107" in x)
    assert "NOT written" in line and "#107 is closed" in line, line
    line = next(x for x in text.splitlines() if "#105" in x)
    assert "2026-03-04T10:05" in line and "#22" in line and "[you]" in line, line


def test_a_record_of_the_yeses_that_cannot_be_read_is_a_gap_and_never_no_yes():
    def _fails():
        raise RuntimeError("the store did not answer")

    files, gaps = facts.gather("acme", None, read=lambda name: [], written=_fails)

    assert any("what a yes wrote" in g and "not known" in g for g in gaps), gaps
    assert "No yes" not in files["decisions.md"]


def test_the_row_of_a_yes_keeps_who_said_it():
    from beeverforge.memory.transcript import performed_rows

    assert performed_rows([{"act": "waits", "card": "#5", "written": True, "by": ADMIN}])[0][
        "by"] == ADMIN
