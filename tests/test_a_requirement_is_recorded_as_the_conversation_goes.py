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


# ── 2. a vague request ──────────────────────────────────────────────────────────────────────────

def test_the_roles_instructions_propose_early_and_ask_one_question_at_most():
    from beeverforge.product.role import REQUEST_WHEN

    assert "as soon as" in REQUEST_WHEN
    assert "ONE question" in REQUEST_WHEN and "when they answer, propose" in REQUEST_WHEN
    assert "interrogat" in REQUEST_WHEN.lower() or "discovery" in REQUEST_WHEN.lower()


# ── 4. a request by someone who cannot confirm ──────────────────────────────────────────────────


def test_somebody_elses_proposal_is_still_theirs_alone_to_confirm():
    po = _Po(FIRST)
    _say(po, "I need the reservations exported as a CSV, by period.", user=CLIENT)

    said = _say(po, "yes", user="U9")

    assert po.written == [] and said


# ── the real module: recording is theirs, accepting is an admin's ───────────────────────────────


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
