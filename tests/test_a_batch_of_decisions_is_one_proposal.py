# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

from types import SimpleNamespace

import pytest

import beeverforge.product.channel as pc
from beeverforge.product.authoring import WriteResult
from beeverforge.product.role import read_answer
from tests.the_chat_turn import chat_turn

ADMIN, KEY = "UADM", "C1"


REASON = "consolidated reconciliation"


#: The dozen corrections of the call: each card and the card it waits for.
DOZEN = [(f"#{301 + n}", f"#{401 + n}") for n in range(12)]


def _markers(pairs, reason: str = REASON) -> str:
    return "\n".join(f"[[ESPERA: {card}; {waits}; {reason}]]" for card, waits in pairs)


class _Module:
    """The product module as the turn sees it: the model's text read by the role's own parser, and
    every write recorded — none may run before the yes. `refuse` names the cards whose door says
    no, with the door's sentence."""

    def __init__(self, said: str, *, refuse: dict[str, str] | None = None,
                 carries: dict[str, str] | None = None) -> None:
        self.said, self.refuse, self.carries = said, dict(refuse or {}), dict(carries or {})
        self.wrote: list[tuple[str, str, dict]] = []

    def context(self):
        return SimpleNamespace(available=True, corpus=SimpleNamespace(by_number=lambda n: None),
                               reason="")

    def answer(self, question, **_):
        return read_answer(self.said)

    def correct_split(self, number, **kw):
        self.wrote.append(("correct_split", number, kw))
        if f"#{number}" in self.refuse:
            return WriteResult(ok=False, ref=f"#{number}", refusal="not_waiting",
                               detail=self.refuse[f"#{number}"])
        return WriteResult(ok=True, ref=f"#{number}")

    def close_card(self, number, **kw):
        self.wrote.append(("close_card", number, kw))
        return SimpleNamespace(ok=True, detail="", existed=False, ref=f"#{number}")

    def what_only_it_carries(self, number, other):
        from beeverforge.product.module import Carried

        said = self.carries.get(f"#{str(number).lstrip('#')}")
        return Carried(criteria=(said,)) if said else Carried()

    def settle_acceptance(self, *_a, **_k):
        return None

    def confirmed(self, *_a, **_k):
        return "neither"

    def close_decisions_answered(self, **_):
        return 0

    def record_decisions(self, *_a, **_k):
        return None


class _Project:
    name, language = "books", "en"

    def __init__(self, language: str = "en") -> None:
        self.language = language
        self.product = SimpleNamespace(admins=[ADMIN], agent_name="Nina", docs_repo="a/docs",
                                       channel_id=KEY, enabled=True, docs_branch="main",
                                       accept_on_behalf=False)


@pytest.fixture(autouse=True)
def _clean_stage(monkeypatch):
    from beeverforge.memory import transcript
    from beeverforge.product import staging as _staging

    monkeypatch.setattr(_staging, "_PENDING", {})
    monkeypatch.setattr(_staging, "_EXPIRED_TOMBSTONES", {})
    monkeypatch.setattr(transcript, "record", lambda *a, **k: "")
    monkeypatch.setattr(transcript, "recent", lambda *a, **k: [])
    monkeypatch.setattr(transcript, "recent_window",
                        lambda *a, **k: transcript.Window(turns=[]))
    yield


def _say(module: _Module, text: str, *, project: _Project | None = None) -> str:
    return str(chat_turn(project or _Project(), text=text, user=ADMIN, thread=KEY, channel=KEY,
                         module=module) or "")


def _staged(project: _Project | None = None) -> dict | None:
    return pc.find_waiting(KEY, KEY, project=project or _Project())[1]
