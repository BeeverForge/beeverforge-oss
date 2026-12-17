"""An act the reply's reader cannot take is never stripped in silence while the sentence beside it
claims it (the sandbox check of 2026-12-12).

THE CHECK. A person wrote that the project's pipeline refuses the factory's pushes because of a
branch rule only the platform team can change. The role answered "É algo que só quem opera a
fábrica pode resolver, por isso passo-lhes já o problema…", and the worker's log, the same second,
said only `unparsed marker(s) stripped before reaching the client: [[AVISO_OPERADORES: The
acme project's pipeline rejects the factory's pushes because of a branch rule the product …` (the
project's name changed here).
No notice was filed, nothing reached the operators' inbox, the reply carried no notice id — and
the person read that it had been passed on.

TWO DEFECTS, ONE SHAPE. The notice's reader (`role._NOTICE_RE`) took one line with at most one `;`,
so a notice the model wrote over two lines, or with a `;` of its own, was not a notice. And the
safety net that strips what no reader took (`role.read_answer`) did it with a warning, leaving the
role's sentence claiming the act in front of the person: true of EVERY act, not only this one.

NOW the notice is read leniently — what was seen is all it needs — and the net is ONE place
(`role._sweep`): a marker that names a known act and was not taken is said in the reply, in the
person's language, as not done (`voice.acts_not_done`), and logged as
`BEEVERFORGE_PRODUCT_LOST_MARKER act=<act>` with the whole marker, bounded and scrubbed.

CHANGED ON PURPOSE (2026-12-13): the line stood UNDER the sentence that claimed the act, so the
person read both. The role is asked once to write its reply again, and a claim it makes twice is
dropped: the line is said alone (`_not_done`). Only for the role's own notes — its plan, a decision
it asked for — does the reply stay, with the line under it
(`test_the_reply_never_claims_an_act_the_platform_did_not_do.py`).
"""

from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest

import beeverforge.product.channel as pc
from beeverforge.product.role import read_answer
from tests.the_chat_turn import chat_turn
from tests.the_sink_door import SINK_DOOR

ADMIN, KEY = "UADM", "C1"
LIVE = ("The acme project's pipeline rejects the factory's pushes because of a branch rule "
        "the product's team cannot change: only the platform team can lift it")
CLAIM_PT = "É algo que só quem opera a fábrica pode resolver, por isso passo-lhes já o problema."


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
def _world(monkeypatch):
    from beeverforge.lifecycle import ports
    from beeverforge.memory import transcript
    from beeverforge.ops import notice
    from beeverforge.product import staging as _staging

    sink = _Sink()
    monkeypatch.setattr(SINK_DOOR, lambda: sink)
    monkeypatch.setattr("beeverforge.observability.query.records_of_kind",
                        lambda project, kind, limit=500, **kw: sink.of_kind(project, kind, limit))
    monkeypatch.setattr(_staging, "_PENDING", {})
    monkeypatch.setattr(_staging, "_EXPIRED_TOMBSTONES", {})
    monkeypatch.setattr(transcript, "record", lambda *a, **k: "")
    monkeypatch.setattr(transcript, "recent", lambda *a, **k: [])
    monkeypatch.setattr(transcript, "recent_window",
                        lambda *a, **k: transcript.Window(turns=[]))
    monkeypatch.setattr(ports.Ports, "comment", lambda self, card, text: "said")
    notice._reset_for_tests()
    yield sink
    notice._reset_for_tests()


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
    name, channel = "books", "panel"

    def __init__(self, language: str = "pt-BR") -> None:
        self.language = language
        self.product = SimpleNamespace(admins=[ADMIN], agent_name="Nina", docs_repo="a/docs",
                                       channel_id=KEY, enabled=True, docs_branch="main",
                                       accept_on_behalf=False)


def _say(said: str, *, language: str = "pt-BR",
         text: str = "o pipeline recusa os pushes da fábrica por uma regra de branch") -> str:
    return str(chat_turn(_Project(language), text=text, user=ADMIN, thread=KEY, channel=KEY,
                         module=_Module(said)) or "")


def _not_done(act: str, language: str) -> str:
    """What the person reads of an act lost twice: alone, its claim dropped — or under the reply,
    for a note of the role's own."""
    from beeverforge.product.voice import acts_not_done

    return acts_not_done([act], language=language,
                         shape="" if act in ("plan", "decision") else "alone")


def _notices() -> list:
    from beeverforge.memory import messages

    return [m for m, _closed in messages.asked("books") if m.token.startswith("notice:")]


# ── the check: the notice as models write it ───────────────────────────────────────────────────

#: The form the old reader could not take: what was seen holds a `;` of its own, and the card
#: part says there is none — the live marker's tail, which the log cut, was of this shape.
LIVE_AS_WRITTEN = ("[[AVISO_OPERADORES: The acme project's pipeline rejects the factory's "
                   "pushes because of a branch rule the product team cannot change; only the "
                   "platform team can lift it; nenhum]]")


def test_THE_CHECK_the_live_notice_is_filed_and_its_id_said(caplog):
    caplog.set_level(logging.INFO)

    said = _say(f"{CLAIM_PT}\n{LIVE_AS_WRITTEN}")

    (row,) = _notices()
    from beeverforge.ops.notice import id_of

    assert id_of(row.token) in said, said
    assert "BEEVERFORGE_OPERATOR_NOTICE project=books" in caplog.text
    assert "unparsed marker" not in caplog.text and "[[" not in said, said


@pytest.mark.parametrize(("marker", "seen", "card"), [
    (f"[[AVISO_OPERADORES: {LIVE}]]", LIVE, ""),
    (f"[[AVISO_OPERADORES: {LIVE}; #27]]", LIVE, "#27"),
    # A CARD IN THE TEXT IS PROSE, NOT THE CARD PART (the review of the fix): "step #2", "prioridade
    # #1" are not cards, so only the card part names the notice's card
    ("[[AVISO_OPERADORES: the pipeline of #27 rejects the factory's pushes]]",
     "the pipeline of #27 rejects the factory's pushes", ""),
    (f"[[ AVISO_OPERADORES: {LIVE}; #27]]", LIVE, "#27"),
    ("[[AVISO_OPERADORES: Branch rule: main is protected; pushes from the factory's account are "
     "refused; nobody here can change it]]",
     "Branch rule: main is protected; pushes from the factory's account are refused; nobody here "
     "can change it", ""),
    ("[[AVISO_OPERADORES: the pipeline rejects the factory's pushes\nbecause of a branch rule; "
     "#27]]", "the pipeline rejects the factory's pushes because of a branch rule", "#27"),
    (f"[[AVISO_OPERADORES: {LIVE}.]]", LIVE, ""),
    (f"[[AVISO_OPERADORES: {LIVE}; #27.]]", LIVE, "#27"),
    (f"[[AVISO_OPERADORES: {LIVE}; nada]]", LIVE, ""),
    (LIVE_AS_WRITTEN, "The acme project's pipeline rejects the factory's pushes because of "
                      "a branch rule the product team cannot change; only the platform team can "
                      "lift it", ""),
])
def test_the_notice_is_read_in_every_form_a_model_writes_it(marker, seen, card):
    answer = read_answer(f"{CLAIM_PT}\n{marker}")

    assert answer.notices == [{"seen": seen, "card": card}], answer.notices
    assert "[[" not in answer.text and answer.lost_acts == []


def test_a_notice_over_the_limit_is_still_read_and_filed_bounded():
    from beeverforge.ops import notice

    long = "the pipeline rejects the factory's pushes " * 80
    answer = read_answer(f"{CLAIM_PT}\n[[AVISO_OPERADORES: {long}]]")

    assert len(answer.notices) == 1 and answer.notices[0]["seen"].startswith("the pipeline")
    made = notice.notify(_Project(), seen=answer.notices[0]["seen"], conversation=KEY)
    (row,) = _notices()
    assert made.inbox and len(row.text) < notice.SEEN_CHARS + 600


# ── the rule, for every act ─────────────────────────────────────────────────────────────────────

#: `{marker name: act}` of every act the reply can carry that DOES something for the person —
#: stages a proposal, records a decision or a plan, reopens a question, tells the operators. The
#: reading and the evidence (`[[USO]]`, `[[EVIDENCIA]]`) write nothing and claim nothing.
ACTS_THAT_DO = {"PEDIDO": "request", "PLANO": "plan", "ITEM_DO_PLANO": "plan", "AJUSTE": "adjust",
                "ACEITE": "accept", "ACORDO": "agree", "DESCARTE": "drop", "REGISTRO": "record",
                "FATO": "fact", "QUEBRAR": "break", "FECHAR": "close", "CORRIGIR": "correct",
                "TITULO": "correct", "ALINHAR": "align", "REFINAR": "refine", "ESPERA": "waits",
                "DEFEITO": "defect", "TICKET": "ticket", "ORDEM": "order", "FILA": "queue",
                "DECISAO": "decision", "REABRIR_ACEITE": "reopen", "ARQUIVAR": "file",
                "INSTRUIR": "instruct", "AVISO_OPERADORES": "report", "TESTES": "tests",
                "DE_FORA": "outside"}


def _acts_that_do_something() -> dict[str, str]:
    return dict(ACTS_THAT_DO)


def test_every_act_in_the_grammar_is_one_the_net_can_name():
    """The net names an act by its marker (`role.LOST_ACT_OF`): every marker the grammar and the
    always-on lines teach, the reading and the evidence aside, and nothing else."""
    from beeverforge.product import acts
    from beeverforge.product.role import LOST_ACT_OF

    taught = acts.grammar("facts") + "\n" + acts.always("facts")
    named = {m for m in ACTS_THAT_DO if f"[[{m}" in taught or m == "ITEM_DO_PLANO"}
    assert named == set(ACTS_THAT_DO), sorted(set(ACTS_THAT_DO) - named)
    assert LOST_ACT_OF == ACTS_THAT_DO
    assert set(LOST_ACT_OF.values()) <= set(acts.NAMES)


#: THE MALFORMATIONS, not one example of them (the second review of the fix): an empty body, an
#: empty body with a space — which every reader took and dropped in silence — and a name with no
#: colon, which the narrowed name reader called "naming no act".
MALFORMED = ("[[{name}:]]", "[[{name}: ]]", "[[{name} 66]]")


@pytest.mark.parametrize("name", sorted(ACTS_THAT_DO))
@pytest.mark.parametrize("language", ["en", "pt-BR"])
@pytest.mark.parametrize("shape", MALFORMED)
def test_a_malformed_act_beside_a_sentence_claiming_it_is_said_as_not_done(name, language, shape,
                                                                           caplog):
    act = _acts_that_do_something()[name]
    caplog.set_level(logging.INFO)

    said = _say("Done, I have taken care of it.\n" + shape.format(name=name), language=language)

    assert _not_done(act, language) in said, said
    assert ("Done, I have taken care of it." in said) == (act in ("plan", "decision")), said
    assert f"BEEVERFORGE_PRODUCT_LOST_MARKER act={act}" in caplog.text, caplog.text
    assert "[[" not in said and pc.find_waiting(KEY, KEY, project=_Project())[1] is None


def test_an_unclosed_act_is_said_as_not_done_too():
    said = _say(f"{CLAIM_PT}\n[[AVISO_OPERADORES: {LIVE}")

    assert _not_done("report", "pt-BR") in said and CLAIM_PT not in said, said
    assert _notices() == []


def test_the_log_keeps_the_whole_marker_bounded_and_scrubbed(caplog):
    token = "ghp_" + "Z9y8X7w6" * 5
    tail = "and this is the very end of the marker"
    caplog.set_level(logging.INFO)

    read_answer(f"ok\n[[ACORDO: the requirement about {token} " + "x" * 300 + f" {tail}]]")

    assert tail in caplog.text, "the marker was cut before its end"
    assert token not in caplog.text, "a credential reached the log"
    huge = "y" * 9000
    caplog.clear()
    read_answer(f"ok\n[[ACORDO: {huge}]]")
    assert len(caplog.text) < 5000, "the log line is not bounded"


@pytest.mark.parametrize("language", ["en", "pt-BR", "pt-PT"])
def test_the_not_done_line_is_said_in_the_persons_language(language):
    from beeverforge.product import acts
    from beeverforge.product.voice import acts_not_done

    for act in acts.NAMES:
        said = acts_not_done([act], language=language)
        assert said and "{" not in said, (act, said)
    named = {acts_not_done([act], language=language) for act in acts.NAMES}
    assert len(named) == len(set(acts.NAMES)), "a line that does not name what was not done"
    both = acts_not_done(["report", "waits"], language=language)
    assert acts_not_done(["report"], language=language) != both
    if language != "en":
        assert both != acts_not_done(["report", "waits"], language="en")


def test_the_tech_lead_reads_the_notice_the_same_way_and_says_one_it_could_not():
    from beeverforge.product.voice import acts_not_done
    from beeverforge.techlead import conversation

    prose, lines = conversation.tell_the_operators(
        _Project("en"), f"Reported.\n{LIVE_AS_WRITTEN}", question="why stuck?", thread="tl")
    assert len(_notices()) == 1 and "[[" not in prose and lines, (prose, lines)

    prose, lines = conversation.tell_the_operators(
        _Project("en"), "Reported to the operators.\n[[AVISO_OPERADORES: ]]", thread="tl")
    assert acts_not_done(["report"], language="en") in lines and "[[" not in prose, (prose, lines)
    assert len(_notices()) == 1, "an empty notice was filed"


@pytest.mark.parametrize("seen", [
    "the pipeline fails the ISO-9001 audit step on every push",
    "the deploy freeze since COVID-19 blocks the factory's pushes",
    "pushes to main are refused since version 2026 of the rule",
])
def test_a_word_that_only_looks_like_a_card_is_never_the_notices_card(seen):
    """ONLY A CARD AS A BOARD WRITES IT IN PROSE — `#27`, `acme/web#4` — is read as the notice's
    card from what was seen: "ISO-9001" and "COVID-19" are a key's shape in ordinary English, and a
    bare number is a year or a version. A notice keyed to a card that is not one comments nowhere
    and is not found again (review checklist: a matcher over free text stays silent on ordinary
    sentences)."""
    answer = read_answer(f"ok\n[[AVISO_OPERADORES: {seen}]]")

    assert answer.notices == [{"seen": seen, "card": ""}], answer.notices



# ── the review of the fix ───────────────────────────────────────────────────────────────────────

def test_an_unclosed_notice_never_swallows_the_marker_after_it():
    """A notice left open runs to no `]]` of another marker: the decision after it is read, and
    the notice is said as not sent — never filed with plumbing in what was seen."""
    answer = read_answer("Preciso que decida.\n[[AVISO_OPERADORES: the pipeline rejects pushes\n"
                         "[[DECISAO: qual é o prazo do #27?]]")

    assert answer.decisions == ["qual é o prazo do #27?"], answer
    assert answer.notices == [] and answer.lost_acts == ["report"], answer
    reopened = read_answer("Ok.\n[[AVISO_OPERADORES: the pipeline rejects pushes\n"
                           "[[REABRIR_ACEITE: REQ-0027]]")
    assert reopened.reopen == ["REQ-0027"] and reopened.notices == [], reopened


def test_an_unclosed_notice_over_two_lines_is_said_as_not_sent():
    """The net strips a marker left open to the end of ITS line, and keeps the next one: it cannot
    tell a wrapped marker's second line from the person's prose, and eating prose is the older
    defect (`test_the_net_that_protects_the_client`). What it never does is file half a notice or
    let the reply claim it."""
    answer = read_answer("Ok, I report it.\n[[AVISO_OPERADORES: the pipeline rejects pushes\n"
                         "because the branch rule changed")

    assert "AVISO_OPERADORES" not in answer.text and "pipeline rejects" not in answer.text
    assert answer.notices == [] and answer.lost_acts == ["report"], answer


@pytest.mark.parametrize(("marker", "act"), [("[[DECISÃO: qual é o prazo?]]", "decision"),
                                             ("[[TÍTULO: #27; Novo título]]", "correct"),
                                             ("[[aviso_operadores: ]]", "report")])
def test_a_marker_spelt_with_an_accent_or_in_lower_case_is_named_too(marker, act):
    answer = read_answer(f"Feito.\n{marker}")
    assert answer.lost_acts == [act], answer
    said = _say(f"Feito.\n{marker}")
    assert _not_done(act, "pt-BR") in said, said


@pytest.mark.parametrize("prose", ["Veja [[Plano de testes]] para o resto.",
                                   "See [[Ticket lifecycle]] on the wiki.",
                                   "O [[Pedido de compra]] está no manual.",
                                   "Veja a [[Decisão]] de ontem.",
                                   "O [[Pedido]] está no manual."])
def test_a_wiki_link_in_prose_is_no_act(prose):
    answer = read_answer(prose)

    assert answer.lost_acts == [], answer


def test_a_third_notice_is_said_as_not_sent():
    three = "\n".join(f"[[AVISO_OPERADORES: defect number {n} of the pipeline]]" for n in (1, 2, 3))
    answer = read_answer(f"I report the three.\n{three}")

    assert len(answer.notices) == 2 and answer.lost_acts == ["report"], answer


@pytest.mark.parametrize("last", ["2026", "403", "-"])
def test_a_card_part_that_is_a_bare_number_is_no_card(last):
    answer = read_answer(f"ok\n[[AVISO_OPERADORES: the deploy fails with an error; {last}]]")

    assert answer.notices[0]["card"] == "", answer.notices
    if last.isdigit():   # …and stays in what was seen: "403" is the operators' first clue
        assert last in answer.notices[0]["seen"], answer.notices


def test_a_reply_that_is_only_a_malformed_act_says_it_was_not_done():
    answer = read_answer("[[ACORDO:]]")
    assert answer.ok and answer.lost_acts == ["agree"], answer
    said = _say("[[ACORDO:]]")
    assert said.strip() == _not_done("agree", "pt-BR"), said


def test_the_not_done_line_claims_nothing_about_the_rest_of_the_reply():
    """Beside a proposal the same reply staged, the line says what did not happen and only that —
    never that nothing was proposed."""
    from beeverforge.product.voice import acts_not_done

    for language in ("en", "pt-BR"):
        one = acts_not_done(["report"], language=language)
        two = acts_not_done(["report", "waits"], language=language)
        for said in (one, two):
            assert "nothing was proposed" not in said and "nada foi proposto" not in said, said
        assert two.split(":")[0] != one.split(":")[0] and "{" not in two, (one, two)


def test_the_tech_lead_logs_the_whole_marker_it_could_not_read_through_the_one_place(caplog):
    from beeverforge.techlead import conversation

    token = "ghp_" + "P0o9I8u7" * 5
    caplog.set_level(logging.INFO)
    conversation.tell_the_operators(
        _Project("en"), f"Reported.\n[[AVISO_OPERADORES: the pipeline rejects pushes, {token} "
                        "tail-of-the-marker\nThe rest of the answer.", thread="tl")

    assert "BEEVERFORGE_PRODUCT_LOST_MARKER act=report" in caplog.text, caplog.text
    assert "tail-of-the-marker" in caplog.text and token not in caplog.text, caplog.text



def test_a_capitals_marker_without_its_colon_is_still_its_act():
    """THE SECOND REVIEW OF THE FIX: `[[ACORDO 66]]` and `[[ESPERA #27; #26]]` were stripped as
    "naming no act" once the name reader asked for a colon — a regression on the base, which named
    them. A name in capitals is a marker whatever follows it; only a name in ordinary case (a wiki
    link) needs its colon to be one."""
    for reply, act in (("Feito, registei o acordo.\n[[ACORDO 66]]", "agree"),
                       ("Feito.\n[[ESPERA #27; #26]]", "waits")):
        assert read_answer(reply).lost_acts == [act], reply


def test_the_tech_lead_s_open_notice_never_swallows_its_suggestion():
    """The Tech Lead's net stopped at no `[[` (the second review of the fix): a notice left open
    took the `[[SUGGEST …]]` after it, and the approvable action was lost without a word."""
    from beeverforge.techlead import conversation

    prose, lines = conversation.tell_the_operators(
        _Project("en"), "Reported.\n[[AVISO_OPERADORES: the pipeline rejects pushes\n"
                        "[[SUGGEST: requeue #27]]", thread="tl")

    assert "[[SUGGEST: requeue #27]]" in prose, prose
    assert "AVISO_OPERADORES" not in prose and lines, (prose, lines)
