"""THE SYNTHETIC REQUESTER: a goal, a language and scripted decisions, and a model that only words
their messages within that goal. What they decide — yes, no, accept — is never the model's.

THE DOOR IS AN INTERFACE (`Door`). This one drives the panel's API as the requester's own
credential; the repository holds no browser layer yet (#28), and one replaces `PanelDoor` without
the stages changing."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from tests.journey.long.core import Run, StageFailed
from tests.journey.long.install import REQUESTER, Installation


@dataclass(frozen=True)
class Scenario:
    goal: str
    language: str
    #: what the person answers to each thing the role stages for their yes
    decision: str = "approve"
    #: what they say after accepting, to check that no second door files the same work
    ask_again: str = "Ask the product owner to write the card for the requirement just accepted."
    #: what they ask to be changed after trying it, one pass each
    adjustments: tuple[str, ...] = ()
    max_turns: int = 12


SCENARIOS = {
    "en": Scenario("I want customers to export their bookings as a file they can open in a "
                   "spreadsheet, from a button on the bookings page.", "en",
                   adjustments=("Name the downloaded file bookings.csv.",
                                "Put the shipper in the first column of the file.")),
    "pt-BR": Scenario("Quero que os clientes exportem suas reservas em um arquivo que abra numa "
                      "planilha, por um botão na página de reservas.", "pt-BR",
                      adjustments=("O arquivo baixado deve se chamar reservas.csv.",
                                   "A primeira coluna do arquivo deve ser o embarcador.")),
}


@dataclass(frozen=True)
class Reply:
    text: str
    #: non-empty when the reply asks for a yes on something staged
    token: str = ""


class Door(Protocol):
    def say(self, message: str) -> Reply: ...
    def answer(self, token: str, decision: str) -> str: ...
    def accept(self, number: int) -> str: ...
    def act(self, action: str, **params: object) -> tuple[str, dict]:
        """A button of the product's pages: `(what it said, its data)`."""
        ...

    def rebuild(self, unit: str) -> None:
        """The card's button that builds its preview again."""
        ...

    def turns(self) -> list[dict]:
        """The person's conversation as the platform records it: `{role, actor, text}`."""
        ...

    def room(self) -> list[dict]:
        """The product's room, which they can read too."""
        ...


class PanelDoor:
    #: how long an answer handed off past the turn's bound may take to land
    ANSWER_WITHIN = 1800

    def __init__(self, run: Run, installation: Installation, project: str,
                 who: str = REQUESTER) -> None:
        self.run, self.installation, self.project, self.who = run, installation, project, who

    def act(self, action: str, **params: object) -> tuple[str, dict]:
        return self._pressed(action, f"/api/act/{action}",
                             {"params": {"project": self.project, **params}})

    def rebuild(self, unit: str) -> None:
        # the page's own address for it: `/api/act/` opens to a product credential for the rows
        # named `product_…` alone
        self._pressed("preview_rebuild", f"/api/preview/{self.project}/{unit}/rebuild", {})

    def _pressed(self, action: str, path: str, body: dict) -> tuple[str, dict]:
        status, body = self.run.world.http(
            "POST", self.installation.url + path, token=self.installation.tokens[self.who],
            body=body, timeout=min(1800, self.run.remaining()))
        if status != 200 or not isinstance(body, dict) or not body.get("ok"):
            said = body.get("message") or body.get("detail") if isinstance(body, dict) else body
            self.run.refused(f"{self.who}'s {action}", str(said))
            raise StageFailed(f"{self.who}'s {action} was refused ({status}): {said}")
        return body.get("message", ""), body.get("data") or {}

    def turns(self) -> list[dict]:
        return self.act("product_thread")[1].get("turns") or []

    def room(self) -> list[dict]:
        return self.act("product_thread", thread=self.project)[1].get("turns") or []

    def say(self, message: str) -> Reply:
        before = len([t for t in self.turns() if t["role"] == "agent"])
        text, data = self.act("product_say", message=message)
        if not data.get("pending"):
            return Reply(text, data.get("token") or "")

        def answered():
            said = [t for t in self.turns() if t["role"] == "agent"]
            return said[before:]

        late = self.run.wait_for("the product role's answer", answered, within=self.ANSWER_WITHIN)
        waiting = self.act("product_pending")[1]
        tokens = [r.get("token") for r in waiting.get("pending") or [] if r.get("token")]
        return Reply(late[-1]["text"], tokens[-1] if tokens else "")

    def answer(self, token: str, decision: str) -> str:
        return self.act("product_answer", token=token, answer=decision, yes=True)[0]

    def accept(self, number: int) -> str:
        return self.act("product_accept", number=str(number), yes=True)[0]


def phrase(scenario: Scenario, turns: list[tuple[str, str]], what: str) -> str:
    """The prompt whose answer is the requester's next message."""
    so_far = "\n".join(f"{who}: {text}" for who, text in turns) or "(nothing yet)"
    return "\n".join([
        "You are role-playing a customer of a shipping company's booking software, talking to its "
        "product owner. You are not a developer.",
        f"Your goal, and nothing beyond it: {scenario.goal}",
        f"Write in this language: {scenario.language}.",
        "", "## The conversation so far", so_far, "",
        "## What your next message does", what,
        "Answer the product owner's questions with the simplest choice that serves your goal. Add "
        "no new feature. Do not say yes or no to a proposal: that is decided elsewhere.",
        "Return only the message's text, two sentences at most."])
