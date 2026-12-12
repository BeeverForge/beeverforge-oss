"""A requirement is recorded as the conversation goes, with no "create a request" step (#1012).

THE PROBLEM. A conversation became a requirement only when the person took a separate step, and
people do not take it: conversations ended with nothing recorded. The owner asked for the role to
be fluid — it records the requirement as the conversation goes, and the person confirms what was
understood inside the conversation, in one obvious step.

WHAT IS PROVEN HERE, through the real turn (`engine.turn`), the real staging, the real confirmation
executor, the real yes gate and the real voice — doubled only where a model or a repository
answers (the role's reply, the drafter, the judge, the write itself). Four scripted conversations:

  1. A CLEAR REQUEST. The person says what they need; the role summarises and the proposal is
     staged with the sentence "reply yes"; a plain "ok, pode registar" / "yes that's it" records
     it, without a button; the reply says its number and its state.
  2. A VAGUE ONE. The role's instructions say: one question, then propose — no long discovery.
  3. A CHANGE OF MIND. "No, actually…" before the yes replaces the staged draft with the corrected
     one; after it is recorded, the change is a new draft that SUPERSEDES the recorded number.
  4. A REQUEST BY SOMEONE WHO CANNOT CONFIRM. A person who is not an admin confirms their OWN
     proposal into `proposed` — recorded, waiting for an admin to accept — and only an admin
     accepts (ADR-0047 §4, amended).

AND THE TWO WAYS A PROPOSAL USED TO VANISH. One that expires, or is set aside by another act, is
said to be gone the next time the person writes, and offered again.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

import beeverforge.product.channel as pc
from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.product import staging
from beeverforge.product.role import ProductAnswer, RequirementDraft
from tests.the_chat_turn import chat_turn

ADMIN, CLIENT, KEY = "U1", "U7", "C0PROD"

FIRST = RequirementDraft(title="Export the reservations as CSV",
                         must_be_true=["a button downloads a CSV of the period's reservations"])
CHANGED = RequirementDraft(title="Export the reservations as CSV, by period and status",
                           must_be_true=["the CSV can be filtered by status as well"])
REVISED = RequirementDraft(title="Export the reservations as CSV or Excel", supersedes=[7],
                           must_be_true=["the export offers CSV and Excel"])


def _project():
    return Project(name="books", repo_path="/t", language="en",
                   tracker=ProviderRef(kind="github", repo="a/b"),
                   forge=ProviderRef(kind="github", repo="a/b"),
                   product=ProductConfig(docs_repo="a/docs", channel_id=KEY, admins=[ADMIN],
                                         agent_name="Nina"))


@pytest.fixture(autouse=True)
def _clean():
    pc._PENDING.clear()
    staging._EXPIRED_TOMBSTONES.clear()
    staging._LAPSED.clear()
    yield
    pc._PENDING.clear()
    staging._EXPIRED_TOMBSTONES.clear()
    staging._LAPSED.clear()


class _Po:
    """The boundary fake: the role's reply and its drafter are scripted, the judge answers what it
    is told, and the write is recorded. Everything between is production code."""

    def __init__(self, *drafts, verdict="neither", requests=(True,)):
        self.drafts, self.verdict, self.requests = list(drafts), verdict, list(requests)
        self.drafted, self.written, self.judged, self.accepted = [], [], [], []

    # --- what the turn asks of a module
    def settle_acceptance(self, text, **_):
        return None

    def close_decisions_answered(self, *, channel=""):
        return 0

    def context(self):
        return SimpleNamespace(available=True, reason="")

    def next_requirement_number(self):
        return 7 + len(self.written)

    def confirmed(self, reply, *, proposal):
        self.judged.append(reply)
        return self.verdict

    def answer(self, question, **_):
        is_request = self.requests.pop(0) if self.requests else False
        return SimpleNamespace(ok=True, decisions=[], gesture="", violates=None, is_ticket=False,
                               is_defect=False, ticket_title="", is_request=is_request,
                               text="You need the reservations as a CSV, by period." if is_request
                               else "Noted.")

    def draft(self, request, *, asked_by="", **written_from):
        self.drafted.append({"request": request, **written_from})
        return ProductAnswer(ok=True, draft=self.drafts.pop(0))

    # --- the writes
    def propose(self, answer, *, actor, asked_by="", date="", source="", seen=None,
                on_own_behalf=False):
        self.written.append({"title": answer.draft.title, "actor": actor,
                             "supersedes": list(answer.draft.supersedes),
                             "on_own_behalf": on_own_behalf})
        return SimpleNamespace(ok=True, number=6 + len(self.written), url="", merged=True,
                               existed=False, detail="", refusal="")

    def open_cards_for(self, number, *, actor, **_):
        return [SimpleNamespace(ok=True, ref="#501", url="", detail="", existed=False)]

    def accept(self, number, *, actor):
        self.accepted.append((number, actor))
        return SimpleNamespace(ok=True, existed=False, detail="", nothing_to_build=False)


def _say(po, text, *, user=ADMIN):
    return str(chat_turn(_project(), text=text, user=user, thread=KEY, channel=KEY, module=po))


def _waiting(user=ADMIN):
    return pc.find_waiting(KEY, KEY, project=_project(), person=user)[1]


# ── 1. a clear request ──────────────────────────────────────────────────────────────────────────

def test_the_proposal_says_the_person_can_just_answer_yes():
    po = _Po(FIRST)

    said = _say(po, "I need the reservations exported as a CSV, by period.")

    assert _waiting() is not None
    assert "reply *yes*" in said.lower()


#: THE REPLY IS IN THE LANGUAGE OF THE YES (lot 2 voice, #1028: "the language of the message they
#: wrote, the model's words and the sentences the platform adds alike"; a bare "sim" is Portuguese on
#: purpose, `language/spoken.py::read`). The project here is English and the request was written in
#: English, so a Portuguese yes is answered in Portuguese, and what these cases pin is the same
#: either way: it recorded, with no model call, and says the number and that it is proposed.
_SAID_IN = {"en": ("requirement 7", "proposed"), "pt": ("requisito 7", "propost")}


@pytest.mark.parametrize(("yes", "language"), [
    ("sim", "pt"), ("isso", "pt"), ("ok, pode registar", "pt"), ("ok pode registrar", "pt"),
    ("yes that's it", "en"), ("that's it", "en"), ("yes, record it", "en"), ("yes please", "en"),
    ("isso mesmo", "pt"), ("perfeito, pode registar", "pt"),
])
def test_a_plain_yes_in_the_conversation_records_it_without_asking_the_judge(yes, language):
    po = _Po(FIRST, verdict="neither")
    _say(po, "I need the reservations exported as a CSV, by period.")

    said = _say(po, yes)

    assert [w["title"] for w in po.written] == [FIRST.title], f"{yes!r} recorded nothing"
    assert po.judged == [], f"{yes!r} had to be judged by a model: the fast gate must read it"
    number, state = _SAID_IN[language]
    assert number in said and state in said.lower()
    assert _waiting() is not None and _waiting()["kind"] == "accept", "the acceptance is next"


@pytest.mark.parametrize("yes", ["Yes — record it, and thanks!", "claro, pode registar isso"])
def test_a_longer_yes_is_read_by_the_judge_and_records_it(yes):
    po = _Po(FIRST, verdict="approve")
    _say(po, "I need the reservations exported as a CSV, by period.")

    _say(po, yes)

    assert [w["title"] for w in po.written] == [FIRST.title]


# ── 2. a vague request ──────────────────────────────────────────────────────────────────────────

def test_the_roles_instructions_propose_early_and_ask_one_question_at_most():
    from beeverforge.product.role import REQUEST_WHEN

    assert "as soon as" in REQUEST_WHEN
    assert "ONE question" in REQUEST_WHEN and "when they answer, propose" in REQUEST_WHEN
    assert "interrogat" in REQUEST_WHEN.lower() or "discovery" in REQUEST_WHEN.lower()


def test_the_answer_prompt_carries_the_rule_about_when_to_propose():
    from beeverforge.contracts import AgentRunResult
    from beeverforge.product.role import REQUEST_WHEN, ProductRole

    prompts: list[str] = []

    class _Agent:
        name = "recording"

        def ask(self, *, sandbox, workspace, prompt, phase="ask"):
            prompts.append(prompt)
            return AgentRunResult(ok=True, summary="Noted.")

    ProductRole(_Agent(), language="en").answer(sandbox=None, workspace=None,
                                                question="we need exports")

    assert prompts and REQUEST_WHEN in prompts[0]


# ── 3. a change of mind ─────────────────────────────────────────────────────────────────────────

def test_a_no_actually_before_the_yes_replaces_the_staged_draft_with_the_corrected_one():
    po = _Po(FIRST, CHANGED, verdict="reject", requests=(True, True))
    _say(po, "I need the reservations exported as a CSV, by period.")

    said = _say(po, "No, actually it also has to filter by status.")

    assert po.written == [], "nothing was recorded by a no"
    assert po.drafted[1]["replacing"], "the corrected draft is written from the one it replaces"
    assert _waiting()["answer"].draft.title == CHANGED.title
    assert CHANGED.title in said

    po.verdict = "neither"
    _say(po, "yes")
    assert [w["title"] for w in po.written] == [CHANGED.title]


def test_a_change_of_mind_after_it_is_recorded_is_a_new_draft_that_supersedes_the_number():
    po = _Po(FIRST, REVISED, requests=(True, True))
    _say(po, "I need the reservations exported as a CSV, by period.")
    _say(po, "yes")
    _say(po, "yes")      # the acceptance, on the requirement
    assert po.accepted == [(7, ADMIN)]

    said = _say(po, "I changed my mind, it should offer Excel too.")
    assert _waiting()["answer"].draft.supersedes == [7]
    assert "reply *yes*" in said.lower()

    done = _say(po, "yes")
    assert po.written[-1]["supersedes"] == [7]
    assert "requirement 8" in done and "proposed" in done.lower()


# ── 4. a request by someone who cannot confirm ──────────────────────────────────────────────────

def test_a_person_who_is_not_an_admin_records_their_own_request_as_proposed():
    po = _Po(FIRST)
    _say(po, "I need the reservations exported as a CSV, by period.", user=CLIENT)

    said = _say(po, "yes, that's it", user=CLIENT)

    [wrote] = po.written
    assert wrote["actor"] == CLIENT and wrote["on_own_behalf"] is True
    assert "REQ-0007" in said and "proposed" in said.lower()
    assert ADMIN in said and "accept" in said.lower(), "who it waits for is said plainly"
    assert "agreed" not in said.lower().replace("not an agreement", "")
    assert po.accepted == [], "only an admin accepts"
    assert _waiting(CLIENT) is None, "no second yes is staged for somebody who cannot give it"


def test_a_person_who_is_not_an_admin_cannot_accept_it_themselves():
    po = _Po(FIRST)
    _say(po, "I need the reservations exported as a CSV, by period.", user=CLIENT)
    _say(po, "yes", user=CLIENT)
    staging.remember(staging.key_for(KEY, CLIENT), {"kind": "accept", "number": 7, "cards": [],
                                          "asked_by": CLIENT, "channel": KEY, "title": "t"},
                person=CLIENT, project=_project())

    said = _say(po, "yes", user=CLIENT)

    assert po.accepted == []
    assert "approve" in said.lower() or "permission" in said.lower()


def test_somebody_elses_proposal_is_still_theirs_alone_to_confirm():
    po = _Po(FIRST)
    _say(po, "I need the reservations exported as a CSV, by period.", user=CLIENT)

    said = _say(po, "yes", user="U9")

    assert po.written == [] and said


# ── the two ways a proposal used to vanish ──────────────────────────────────────────────────────

def test_a_proposal_that_expired_is_said_to_be_gone_and_offered_again():
    po = _Po(FIRST)
    _say(po, "I need the reservations exported as a CSV, by period.")
    _waiting()["staged_at"] -= 3 * 60 * 60      # it waited three hours

    said = _say(po, "sim")

    assert po.written == []
    # "sim" is Portuguese, so the sentence about the lapse is too (lot 2 voice, #1028)
    assert "expirou" in said.lower() and FIRST.title in said
    assert _waiting() is not None and _waiting()["answer"].draft.title == FIRST.title
    _say(po, "yes")
    assert [w["title"] for w in po.written] == [FIRST.title]


def test_a_proposal_set_aside_by_another_act_is_offered_again_afterwards():
    po = _Po(FIRST)
    _say(po, "I need the reservations exported as a CSV, by period.")
    notice = staging.remember(staging.key_for(KEY, ADMIN),
                         {"kind": "fact", "term": "erp", "body": "we use Primavera",
                          "said_by": ADMIN, "channel": KEY},
                         person=ADMIN, project=_project())
    assert FIRST.title in notice, "the notice says WHICH proposal was set aside"
    staging.forget(staging.key_for(KEY, ADMIN))

    said = _say(po, "ok, pode registar")

    # "ok, pode registar" is Portuguese, so the sentence about the lapse is too (lot 2 voice)
    assert FIRST.title in said and "ficou de lado" in said.lower()
    assert _waiting() is not None and _waiting()["answer"].draft.title == FIRST.title


# ── a lapsed proposal never takes over the next message ─────────────────────────────────────────

def _lapse(po):
    _say(po, "I need the reservations exported as a CSV, by period.")
    _waiting()["staged_at"] -= 3 * 60 * 60      # it waited three hours


def test_an_unrelated_message_after_a_lapse_is_answered_normally_with_one_line_after_it():
    po = _Po(FIRST, requests=(True, False, False))
    _lapse(po)

    said = _say(po, "what is the status of the other thing?")

    assert said.startswith("Noted."), "the person's message is answered as it always was"
    assert said.count(FIRST.title) == 1 and "expired" in said.lower()
    assert "record it" in said.lower() and "nothing was recorded" in said.lower()
    assert _waiting() is None, "the proposal is not put back in front of them unasked"

    again = _say(po, "and another thing")
    assert again == "Noted." and FIRST.title not in again, "the line is said once, never repeated"


def test_record_it_after_the_line_brings_the_proposal_back():
    po = _Po(FIRST, requests=(True, False))
    _lapse(po)
    _say(po, "what is the status of the other thing?")

    said = _say(po, "record it")

    assert FIRST.title in said and "reply *yes*" in said.lower()
    assert _waiting()["answer"].draft.title == FIRST.title
    _say(po, "yes")
    assert [w["title"] for w in po.written] == [FIRST.title]


@pytest.mark.parametrize("words", ["regista", "registar", "Registar isso", "record it"])
def test_record_it_in_either_language_brings_a_lapsed_proposal_back(words):
    po = _Po(FIRST)
    _lapse(po)

    assert FIRST.title in _say(po, words) and _waiting() is not None


def test_a_message_that_merely_contains_record_is_not_a_request_to_bring_it_back():
    po = _Po(FIRST, requests=(True, False))
    _lapse(po)

    said = _say(po, "please record the meeting notes somewhere")

    assert said.startswith("Noted.") and _waiting() is None


# ── the word list, on the fast path ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text", ["ok, pode registar", "yes that's it", "that's it", "isso",
                                  "yes, record it", "sim, regista", "exactly"])
def test_the_common_short_agreements_in_both_languages_are_a_yes(text):
    assert pc.is_yes(text)


@pytest.mark.parametrize("text", ["ok, pode registar? e quem audita", "that's it?",
                                  "yes but change the deadline first", "record it later",
                                  "it", "record"])
def test_what_is_not_a_plain_agreement_is_left_to_the_judge(text):
    assert not pc.is_yes(text)


# ── the real module: recording is theirs, accepting is an admin's ───────────────────────────────

def test_the_module_records_for_a_person_off_the_allowlist_only_on_their_own_behalf(tmp_path,
                                                                                  monkeypatch):
    import beeverforge.product.module as module
    from tests.test_product_module import OUTSIDER, _module

    monkeypatch.setattr(module, "propose_requirement",
                        lambda **kw: module.WriteResult(ok=True, url="u", number=3, merged=True))
    monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for",
                        lambda p, r="", *, token=None: "url")
    mod, _ = _module(tmp_path, answer='{"title":"t","must_be_true":["x"]}')
    drafted = mod.draft("let clients export")

    assert mod.propose(drafted, actor=OUTSIDER).ok is False, "recording for another is still gated"
    assert mod.propose(drafted, actor=OUTSIDER, on_own_behalf=True).ok is True
    assert mod.propose(drafted, actor="", on_own_behalf=True).ok is False, "nobody is not a person"
    assert mod.propose(drafted, actor="guest:slack:abc123", on_own_behalf=True).ok is False, (
        "a guest is somebody the add-on could not map: nobody the platform knows")


def test_an_admin_accepts_what_a_person_off_the_allowlist_asked_for_and_not_what_an_admin_did():
    from beeverforge.product.module import _not_the_requester
    from tests.test_product_module import ADMIN, OUTSIDER
    from tests.test_the_second_yes_is_the_requesters import _project as project_of

    project = project_of(slack_admins=[ADMIN, "U0OTHER"])
    cfg = project.product

    assert _not_the_requester(cfg, actor=ADMIN, requester=OUTSIDER, project=project) == ""
    assert _not_the_requester(cfg, actor=ADMIN, requester="U0OTHER", project=project), (
        "an admin's own request is still accepted by that admin alone (ADR-0047 §4)")


# ── "record it" reaches the lapsed draft even while the act that displaced it is waiting ────────

def _set_aside_by_a_fact_that_stays_waiting(po):
    _say(po, "I need the reservations exported as a CSV, by period.")
    staging.remember(staging.key_for(KEY, ADMIN),
                     {"kind": "fact", "term": "erp", "body": "we use Primavera",
                      "said_by": ADMIN, "channel": KEY},
                     person=ADMIN, project=_project())


@pytest.mark.parametrize("words", ["registar", "record it", "Registar isso"])
def test_record_it_brings_the_set_aside_draft_back_while_the_displacer_is_still_waiting(words):
    """The notice that a draft was set aside is printed above the proposal that displaced it, which
    is waiting: "record it" was read as a yes to THAT one and filed the wrong thing."""
    po = _Po(FIRST)
    _set_aside_by_a_fact_that_stays_waiting(po)

    said = _say(po, words)

    # the notice is in the language of the message: "Registar isso" is answered in Portuguese
    assert FIRST.title in said and any(w in said.lower() for w in ("set aside", "deixei de lado"))
    assert _waiting()["answer"].draft.title == FIRST.title, "the draft, not the fact, is staged"
    _say(po, "yes")
    assert [w["title"] for w in po.written] == [FIRST.title]


def test_a_plain_yes_still_confirms_the_displacer_while_it_waits():
    po = _Po(FIRST)
    _set_aside_by_a_fact_that_stays_waiting(po)

    _say(po, "sim")

    assert po.written == [], "a yes to the displacer files no requirement"
    assert _waiting() is None, "the displacer was confirmed and the draft is not back unasked"


def test_record_it_after_a_new_request_displaced_the_expired_draft_brings_the_old_one_back():
    po = _Po(FIRST, CHANGED, requests=(True, True, False))
    _lapse(po)
    _say(po, "I need the CSV filtered by status as well.")
    assert _waiting()["answer"].draft.title == CHANGED.title

    said = _say(po, "record it")

    assert FIRST.title in said
    assert _waiting()["answer"].draft.title == FIRST.title
    assert po.written == []


def test_the_newer_draft_record_it_replaces_is_set_aside_and_said_never_lost():
    """"Record it" right after a new request brings the lapsed draft back over the NEWER one the
    person had just read. That newer draft is never dropped in silence: the reply names it as set
    aside, and "record it" brings it back in its turn."""
    po = _Po(FIRST, CHANGED, requests=(True, True, False))
    _lapse(po)
    _say(po, "I need the CSV filtered by status as well.")

    said = _say(po, "record it")

    assert CHANGED.title in said and "set aside" in said.lower(), said
    held = staging.peek_lapsed(KEY, KEY, person=ADMIN)
    assert held is not None and held[1]["answer"].draft.title == CHANGED.title
    assert held[3] is True, "the line was shown in this reply: it is not said again"

    again = _say(po, "record it")

    assert CHANGED.title in again and _waiting()["answer"].draft.title == CHANGED.title
    assert FIRST.title in again and "set aside" in again.lower(), "and the first is set aside"
    _say(po, "yes")
    assert [w["title"] for w in po.written] == [CHANGED.title]


def test_the_lapsed_line_is_marked_said_only_when_it_is_shown():
    from beeverforge.product.engine import settle

    po = _Po(FIRST)
    _lapse(po)

    settled = settle(_project(), text="what is the status?", user=ADMIN, thread=KEY,
                     module=po, channel=KEY)

    assert settled.note and settled.lapsed_key
    assert staging.peek_lapsed(KEY, KEY, person=ADMIN)[3] is False, "not shown yet: not said"


@pytest.mark.parametrize("text", ["exactly", "Exactly!", "that's it", "thats it", "that is it."])
def test_the_floors_merge_gesture_is_not_an_exactly_or_a_thats_it(text):
    """`is_bare_assent` is the bar for a gesture that MERGES: agreement with an opinion is not it."""
    from beeverforge.language.assent import asserts_assent, is_bare_assent

    assert not is_bare_assent(text)
    assert asserts_assent(text), "the product channel still reads it as a yes to what it staged"


def test_the_requesters_approve_click_on_their_own_draft_records_it_as_proposed():
    from tests.the_chat_turn import AS_NAMED, CHAT

    po = _Po(FIRST)
    _say(po, "I need the reservations exported as a CSV, by period.", user=CLIENT)
    key = staging.key_for(KEY, CLIENT)
    token = staging.proposal_token(key, _waiting(CLIENT))

    said = pc.confirm_by_click(_project(), people=AS_NAMED, via=CHAT, token=token, approved=True,
                               user=CLIENT, module=po)

    [wrote] = po.written
    assert wrote["actor"] == CLIENT and wrote["on_own_behalf"] is True
    assert "proposed" in said.lower() and po.accepted == []
    assert _waiting(CLIENT) is None, "the click consumed the draft"


def test_the_draft_gate_names_the_transport_the_yes_came_through(monkeypatch):
    """`via` is provenance, handed to every gate: the own-behalf check was the one that dropped it."""
    from beeverforge.product import module as product_module

    seen = []
    real = product_module.may_act

    def spy(project, user, *, via="api"):
        seen.append(via)
        return real(project, user, via=via)

    monkeypatch.setattr(product_module, "may_act", spy)
    po = _Po(FIRST)
    po._via = "slack"
    _say(po, "I need the reservations exported as a CSV, by period.", user=CLIENT)

    _say(po, "yes", user=CLIENT)

    assert seen and set(seen) == {"slack"}, seen
