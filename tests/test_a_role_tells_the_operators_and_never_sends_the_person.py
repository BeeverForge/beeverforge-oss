"""A role that meets what only the factory's operators can fix tells them itself, and never sends
the person in front of it to do so (the calls of 2026-12-11 and 2026-12-12).

THE CALLS. Told of a platform defect, the product owner answered a business person: "I can't send
reports to the platform team, so someone who handles the factory's tooling needs to hear about it
from you." The day before, in another project, told of a blocker the factory could not fix, it
said "you'll need to find whoever has write access". The role had no act for it.

NOW BOTH ROLES HAVE ONE: `[[AVISO_OPERADORES: <what was seen>; <card>]]`, performed at once — a
notice changes nothing in the product, so it waits for no yes (`ops/notice.py`). The notice holds
what was seen, the card or the conversation and the person's words, credentials scrubbed; it is
written where operators look (the log line, the project's inbox, the channel when it is not the
panel, a comment on the card); the same defect is not filed twice in a day, and a day's notices are
bounded. The person is told in one line that it was reported and how they will hear back — and
they do hear, when an operator answers it in the inbox.

AND THE GUARD: no catalogued sentence, no act file and no role prompt sends a person to the
platform team, an operator, the factory's owner or "whoever has write access".
"""

from __future__ import annotations

import logging
import re
from types import SimpleNamespace

import pytest

import beeverforge.product.channel as pc
from beeverforge.memory import messages
from beeverforge.product.role import read_answer
from tests.the_chat_turn import chat_turn
from tests.the_sink_door import SINK_DOOR

ADMIN, KEY = "UADM", "C1"
TOKEN = "ghp_" + "A1b2C3d4" * 5
SEEN = (f"the trunk pipeline cannot push the images: the registry refuses the factory's "
        f"credential ({TOKEN})")
WORDS = f"why is #15 stuck? the log says unauthorized with {TOKEN}"


class _Sink:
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
def sink(monkeypatch):
    from beeverforge.memory import transcript
    from beeverforge.ops import notice
    from beeverforge.product import staging as _staging

    s = _Sink()
    monkeypatch.setattr(SINK_DOOR, lambda: s)
    monkeypatch.setattr("beeverforge.observability.query.records_of_kind",
                        lambda project, kind, limit=500, **kw: s.of_kind(project, kind, limit))
    monkeypatch.setattr(_staging, "_PENDING", {})
    monkeypatch.setattr(_staging, "_EXPIRED_TOMBSTONES", {})
    monkeypatch.setattr(transcript, "record", lambda *a, **k: "")
    monkeypatch.setattr(transcript, "recent", lambda *a, **k: [])
    monkeypatch.setattr(transcript, "recent_window",
                        lambda *a, **k: transcript.Window(turns=[]))
    notice._reset_for_tests()
    yield s
    notice._reset_for_tests()


@pytest.fixture(autouse=True)
def commented(monkeypatch):
    """The card's door's own comment port, recorded: no tracker is reached."""
    from beeverforge.lifecycle import ports

    said: list[tuple[str, str]] = []
    monkeypatch.setattr(ports.Ports, "comment",
                        lambda self, card, text: said.append((card, text)) or "said")
    return said


class _Module:
    def __init__(self, said: str) -> None:
        self.said = said

    def context(self):
        return SimpleNamespace(available=True, corpus=SimpleNamespace(by_number=lambda n: None),
                               reason="")

    def answer(self, question, **_):
        return read_answer(self.said)

    def settle_acceptance(self, *_a, **_k):
        return None

    def confirmed(self, *_a, **_k):
        return "neither"

    def close_decisions_answered(self, **_):
        return 0

    def record_decisions(self, *_a, **_k):
        return None


class _Project:
    name, language, channel = "books", "en", "panel"

    def __init__(self, language: str = "en") -> None:
        self.language = language
        self.product = SimpleNamespace(admins=[ADMIN], agent_name="Nina", docs_repo="a/docs",
                                       channel_id=KEY, enabled=True, docs_branch="main",
                                       accept_on_behalf=False)


def _say(said: str, text: str = WORDS, *, user: str = ADMIN) -> str:
    return str(chat_turn(_Project(), text=text, user=user, thread=KEY, channel=KEY,
                         module=_Module(said)) or "")


def _notices() -> list:
    return [m for m, _closed in messages.asked("books") if m.token.startswith("notice:")]


# ── the call ────────────────────────────────────────────────────────────────────────────────────

def test_THE_CALL_a_platform_defect_is_reported_by_the_role_and_the_person_told_in_one_line(
        caplog, commented):
    caplog.set_level(logging.WARNING)

    said = _say("That is the factory's own tooling, not your product.\n"
                f"[[AVISO_OPERADORES: {SEEN}; #15]]")

    (row,) = _notices()
    assert "#15" in row.text and "registry refuses" in row.text, row.text
    assert "why is #15 stuck?" in row.text, "the person's words are not in the notice"
    assert TOKEN not in row.text and TOKEN not in caplog.text, "a credential reached the notice"
    assert "BEEVERFORGE_OPERATOR_NOTICE" in caplog.text
    assert [card for card, _text in commented] == ["#15"], commented
    from beeverforge.ops.notice import id_of

    told = said.split("\n\n")[-1]
    assert id_of(row.token) in told and "\n" not in told, said
    assert "[[" not in said
    assert pc.find_waiting(KEY, KEY, project=_Project())[1] is None, "a notice waited for a yes"
    for sent_away in ("hear about it from you", "platform team", "whoever has write access"):
        assert sent_away not in said


def test_the_same_defect_is_not_reported_twice_in_a_day():
    marker = f"[[AVISO_OPERADORES: {SEEN}; #15]]"
    first = _say("Reported.\n" + marker)
    second = _say("Reported.\n" + marker, text="still stuck")

    assert len(_notices()) == 1
    from beeverforge.product.voice import operators_told

    (row,) = _notices()
    from beeverforge.ops.notice import id_of

    assert operators_told(id_of(row.token), card="15", again=True, answers=True,
                          language="en") in second
    assert first != second


def test_another_card_is_another_notice_and_no_card_is_keyed_by_the_words():
    _say(f"x\n[[AVISO_OPERADORES: {SEEN}; #15]]")
    _say(f"x\n[[AVISO_OPERADORES: {SEEN}; #16]]")
    _say("x\n[[AVISO_OPERADORES: the panel cannot open the documents tab]]")
    _say("x\n[[AVISO_OPERADORES: the panel cannot open the documents tab]]")

    assert len(_notices()) == 3


def test_a_days_notices_are_bounded_and_the_one_past_the_bound_is_said_in_the_log(caplog):
    from beeverforge.ops import notice

    project = _Project()
    for n in range(notice.PER_DAY):
        notice.notify(project, seen=f"defect {n}", card=f"#{100 + n}", conversation=KEY)
    caplog.set_level(logging.WARNING)

    past = notice.notify(project, seen="one more", card="#999", conversation=KEY)

    assert past.bounded and not past.inbox and len(_notices()) == notice.PER_DAY
    assert "BEEVERFORGE_OPERATOR_NOTICE_BOUND" in caplog.text and past.id in caplog.text
    assert past.said, "the person was told nothing"


def test_an_operators_answer_is_told_in_the_conversation_it_came_from(monkeypatch):
    from beeverforge.ops import notice
    from beeverforge.product import door

    told: list[dict] = []
    monkeypatch.setattr(door, "announce_now", lambda project, **kw: told.append(kw) or True)
    made = notice.notify(_Project(), seen=SEEN, words=WORDS, card="#15", conversation=KEY)
    messages.answer("books", token=made.token, answer=notice.RESOLVED, by="ops")

    assert notice.answered(_Project(), token=made.token, answer=notice.RESOLVED, by="ops")
    ((said,),) = [(t,) for t in told]
    assert said["conversation"] == KEY and made.id in said["text"], said


def test_the_inbox_answer_door_tells_the_person(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from beeverforge.api.app import app
    from beeverforge.ops import notice

    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.delenv("BEEVERFORGE_PANEL_TOKEN", raising=False)
    monkeypatch.delenv("BEEVERFORGE_PANEL_TOKENS", raising=False)
    monkeypatch.delenv("BEEVERFORGE_IDENTITY", raising=False)
    seen: list[tuple] = []
    monkeypatch.setattr(notice, "answered", lambda project, **kw: seen.append(kw) or True)
    monkeypatch.setattr("beeverforge.api.app._project_or_404", lambda name: _Project())
    made = notice.notify(_Project(), seen=SEEN, card="#15", conversation=KEY)

    r = TestClient(app).post("/api/messages/books/answer",
                             json={"token": made.token, "answer": "approve"})

    assert r.status_code == 200, r.text
    assert seen and seen[0]["token"] == made.token and seen[0]["answer"] == "approve", seen


def test_the_reader_takes_the_notice_and_leaves_no_marker():
    answer = read_answer(f"ok\n[[AVISO_OPERADORES: {SEEN}; #15]]")

    assert answer.notices == [{"seen": SEEN, "card": "#15"}]
    assert "[[" not in answer.text and answer.gesture == ""
    alone = read_answer("[[AVISO_OPERADORES: the documents tab is empty for everyone]]")
    assert alone.ok and alone.notices == [{"seen": "the documents tab is empty for everyone",
                                           "card": ""}]


@pytest.mark.parametrize("language", ["en", "pt-BR", "pt-PT"])
def test_every_sentence_of_a_notice_is_said_in_the_persons_language(language):
    from beeverforge.product.voice import (
        operator_notice_on_the_card,
        operator_notice_text,
        operators_answered,
        operators_told,
    )

    for said in (operators_told("N-1", card="15", again=False, answers=True, language=language),
                 operators_told("N-1", card="", again=True, answers=True, language=language),
                 operator_notice_text("N-1", seen="s", words="w", card="15", conversation=KEY,
                                      by="product", language=language),
                 operator_notice_on_the_card("N-1", seen="s", by="tech-lead", language=language),
                 operators_answered("N-1", resolved=True, card="15", language=language),
                 operators_answered("N-1", resolved=False, card="", language=language)):
        assert "N-1" in said and "{" not in said, said
    if language != "en":
        assert operators_told("N-1", card="", again=False, answers=True, language=language) != \
            operators_told("N-1", card="", again=False, answers=True, language="en")


# ── the Tech Lead has the same act ─────────────────────────────────────────────────────────────

def test_the_tech_lead_reports_a_blocker_it_cannot_fix_and_says_so_in_one_line():
    from beeverforge.techlead import conversation

    prose, lines = conversation.tell_the_operators(
        _Project(), "The merge is blocked by the branch protection, which the factory cannot "
                    "change.\n[[AVISO_OPERADORES: branch protection on main refuses the factory's "
                    "merge; #15]]", question="why is #15 stuck?", thread="tl-thread")

    assert "[[" not in prose and lines and "N-" in lines[0], (prose, lines)
    (row,) = _notices()
    assert "#15" in row.text and "branch protection" in row.text
    assert "tech" in row.text.lower(), "the notice does not say which role raised it"


def test_the_tech_leads_answer_tells_the_operators_and_ends_with_the_line(monkeypatch, tmp_path):
    from beeverforge.adapters import agent as agent_module
    from beeverforge.techlead import conversation

    class _Harness:
        def chat(self, **_kw):
            return SimpleNamespace(final_text="The branch rule blocks the factory's merge.\n"
                                              "[[AVISO_OPERADORES: branch protection on main "
                                              "refuses the factory's merge; #15]]",
                                   result="", ok=True)

    monkeypatch.setattr(conversation, "gather_jobs", lambda _p: [])
    monkeypatch.setattr(conversation, "clone_repo", lambda _p: (tmp_path / "checkout", False))
    monkeypatch.setattr(agent_module, "build_techlead", lambda _p: _Harness())
    monkeypatch.setattr(conversation, "answer_text", lambda res: res.final_text)

    said = conversation.answer(_Project(), "why is #15 stuck?", thread="tl-thread")

    assert "[[" not in said.text and len(_notices()) == 1, said.text
    assert said.text.split("\n\n")[-1].startswith("I reported this"), said.text


def test_a_restarted_worker_still_finds_todays_notice_in_the_inbox():
    from beeverforge.ops import notice

    first = notice.notify(_Project(), seen=SEEN, card="#15", conversation=KEY)
    notice._reset_for_tests()   # a restart, or a second worker: this process remembers nothing

    second = notice.notify(_Project(), seen="another wording of it", card="#15",
                           conversation=KEY)

    assert first.inbox and second.again and second.id == first.id and len(_notices()) == 1


def test_a_store_that_cannot_be_read_or_written_never_loses_the_notice_nor_claims_it(
        monkeypatch, caplog, commented):
    """THE STORE FAILS AT ITS LOWEST LAYER (the sink), not at the function under test. Unread,
    today's notices are not known, so this one is filed rather than lost; unwritten, the log line
    holds it and the person is not promised an answer the inbox cannot give."""
    from beeverforge.ops import notice

    def _down(*_a, **_k):
        raise OSError("the store is down")

    monkeypatch.setattr("beeverforge.observability.query.records_of_kind", _down)
    caplog.set_level(logging.INFO)
    unread = notice.notify(_Project(), seen=SEEN, card="#15", conversation=KEY)
    assert unread.inbox and not unread.again, unread

    notice._reset_for_tests()
    monkeypatch.setattr(SINK_DOOR, lambda: SimpleNamespace(record=_down))
    unwritten = notice.notify(_Project(), seen="another defect", card="#16", conversation=KEY)

    assert not unwritten.inbox and "BEEVERFORGE_OPERATOR_NOTICE_UNFILED" in caplog.text
    assert "#16" in [card for card, _text in commented], "the card was not told either"
    assert "When they answer" not in unwritten.said and unwritten.id in unwritten.said
    assert "BEEVERFORGE_OPERATOR_NOTICE project=books" in caplog.text


# ── the guard ───────────────────────────────────────────────────────────────────────────────────

#: A person sent to find somebody: a verb that sends, and somebody only the platform can be.
_SENDS = re.compile(
    r"\b(ask|tell|contact|reach|find|talk to|speak to|hear (?:about )?it from you|needs? to hear|"
    r"let (?:them|someone|somebody) know|report it to|pergunte|peça|pe[çc]a|fale com|procure|"
    r"avise|contate|entre em contato)\b", re.IGNORECASE)
_SOMEBODY = re.compile(
    r"(platform team|factory'?s? (?:owner|operators?|tooling|team)|\boperators?\b|"
    r"whoever has (?:write )?access|someone who handles|somebody who handles|"
    r"time da plataforma|dono da f[áa]brica|operador(?:es)?\b|quem tem acesso|"
    r"respons[áa]vel pela f[áa]brica)", re.IGNORECASE)
_NEVER = re.compile(r"\b(never|NEVER|nunca|do not|don't|não)\b", re.IGNORECASE)


def sends_a_person_away(text: str) -> list[str]:
    """The sentences of `text` that send the person to find somebody who runs the platform — a
    sentence that says NEVER to do it is the rule, not the defect."""
    out = []
    for sentence in re.split(r"(?<=[.!?:;])\s+|\n+", str(text or "")):
        if _SENDS.search(sentence) and _SOMEBODY.search(sentence) and not _NEVER.search(sentence):
            out.append(sentence.strip())
    return out


def _strings(value) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, (list, tuple, set, frozenset)):
        return [s for v in value for s in _strings(v)]
    return []


def _catalogued() -> dict[str, str]:
    """Every sentence a catalogue holds, and every prompt the roles are given."""
    from pathlib import Path

    import beeverforge
    from beeverforge.product import acts, confirm, voice
    from beeverforge.techlead import conversation
    from beeverforge.techlead import voice as tl_voice

    out: dict[str, str] = {}
    for module in (voice, tl_voice, confirm):
        for name, value in vars(module).items():
            if name.isupper() or (name.startswith("_") and name[1:2].isupper()):
                for n, s in enumerate(_strings(value)):
                    out[f"{module.__name__}.{name}[{n}]"] = s
    out.update(acts.files())
    out["acts.grammar"] = acts.grammar("facts") + acts.always("facts")
    roles = Path(beeverforge.__file__).parent / "org_defaults" / "roles"
    for role in ("product_dialogue.md", "product.md", "techlead.md", "techlead_cards.md"):
        out[role] = (roles / role).read_text(encoding="utf-8")
    out["techlead guidance"] = conversation._guidance(("resume", "skip"))
    return out


def test_no_sentence_and_no_prompt_sends_a_person_to_the_platform_team():
    found = {where: hits for where, text in _catalogued().items()
             if (hits := sends_a_person_away(text))}

    assert not found, found


@pytest.mark.parametrize("said", [
    "I can't send reports to the platform team, so someone who handles the factory's tooling "
    "needs to hear about it from you.",
    "you'll need to find whoever has write access",
    "Peça ao time da plataforma para olhar isso.",
])
def test_the_guard_sees_the_sentences_of_the_calls(said):
    assert sends_a_person_away(said), said


def test_the_guard_reads_every_catalogue_and_every_prompt():
    seen = _catalogued()

    assert len(seen) > 500 and "product_dialogue.md" in seen and "acts/waits.md" in seen
    assert any("[[AVISO_OPERADORES" in t for t in seen.values()), "the act is in no prompt"


def test_the_prompt_gives_the_role_the_act_and_says_never_to_send_the_person():
    from pathlib import Path

    import beeverforge
    from beeverforge.product import acts

    procedure = acts.procedure("report")
    assert "[[AVISO_OPERADORES:" in procedure and "no yes" in procedure.lower(), procedure
    assert "[[AVISO_OPERADORES" in acts.grammar("facts") + acts.always("facts")
    identity = (Path(beeverforge.__file__).parent / "org_defaults" / "roles"
                / "product_dialogue.md").read_text(encoding="utf-8")
    assert "`report` act" in identity, identity
