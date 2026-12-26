"""THE SYNTHETIC REQUESTER: a goal, a language and scripted decisions, and a model that only words
their messages within that goal. What they decide — yes, no, accept — is never the model's.

THE DOOR IS AN INTERFACE (`Door`). This one drives the panel's API as the requester's own
credential; the repository holds no browser layer yet (#28), and one replaces `PanelDoor` without
the stages changing."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol

from beeverforge.runtime import lanes
from tests.journey.long.core import Run, StageFailed
from tests.journey.long.install import REQUESTER, Installation


@dataclass(frozen=True)
class Scenario:
    goal: str
    language: str
    #: their yes to what the role proposes: said in the conversation, where it is asked for
    #: (record 0066)
    decision: str = "Yes, I agree. Please go ahead."
    #: what they say after accepting, to check that no second door files the same work
    ask_again: str = "Ask the product owner to write the card for the requirement just accepted."
    #: what they ask to be changed after trying it, by the repository of the card it is asked on:
    #: two for each, because a wave may hold one repository alone. Each adds to what was agreed and
    #: contradicts none of it, whatever the role wrote the criteria as
    adjustments: Mapping[str, tuple[str, str]] = field(default_factory=dict)
    #: said with each adjustment: what was agreed is silent about it, and a builder asked for such a
    #: thing may rightly ask the person first, which spends the pass and changes nothing
    decided: str = ("What we agreed says nothing about this, and I decide it now: make it in this "
                    "change.")
    max_turns: int = 12


#: THE GOAL NEEDS BOTH REPOSITORIES THE PREVIEW IS BUILT FROM: the service keeps no such number
#: today and the page asks for none. One the page could reach alone is rightly cut into one card,
#: and then there is no preview of two repositories to try.
#:
#: AN ADJUSTMENT IS ABOUT WHAT NO REQUIREMENT OF THIS GOAL SETTLES. The product owner writes the
#: requirement down to the sentence a refusal says, and a builder asked to change that sentence
#: rightly asks which of the two holds, and changes nothing.
SCENARIOS = {
    "en": Scenario(
        "When I make a booking I want to write my own purchase order number on it, of at most 20 "
        "characters, and see that number with the booking in the list of bookings.", "en",
        adjustments={
            "harbourline": (
                "Put the newest booking at the top of the list of bookings, so that I see at once "
                "the order number I have just written.",
                "In the list of sailings, put first the one with the most room left."),
            "harbourline-web": (
                "Write my order number in bold in the list of bookings.",
                "Under the field for the order number, write: the number on your own purchase "
                "order.")}),
    "pt-BR": Scenario(
        "Quando eu faço uma reserva, quero escrever nela o número do meu pedido de compra, com no "
        "máximo 20 caracteres, e ver esse número junto da reserva na lista de reservas.", "pt-BR",
        decision="Sim, concordo. Pode seguir.",
        decided="O que combinamos não fala disso, e eu decido agora: faça nesta mudança.",
        adjustments={
            "harbourline": (
                "Coloque a reserva mais nova no topo da lista de reservas, para eu ver logo o "
                "número de pedido que acabei de escrever.",
                "Na lista de viagens, coloque primeiro a que tem mais espaço livre."),
            "harbourline-web": (
                "Escreva o número do meu pedido em negrito na lista de reservas.",
                "Embaixo do campo do número do pedido, escreva: o número do seu pedido de "
                "compra.")}),
}


class Door(Protocol):
    def say(self, message: str) -> str: ...
    def kept(self) -> set[str]:
        """What the role keeps until they agree to it in the conversation."""
        ...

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

    def start(self, issue: str, **params: object) -> bool:
        """The start of a card. False while the deployment's places are all taken, which it says
        and which passes by itself: a place just given is counted for some minutes."""
        status, body = self._post("/api/act/start", {"params": {
            "project": self.project, "issue": issue, "durable": True, **params}})
        said = str(body.get("message") if isinstance(body, dict) else body)
        if status == 409 and re.sub(r"\d+", "#", said) in {
                re.sub(r"\d+", "#", lanes.said_the_floor_is_full(issue, 1, 1, language=spoken))
                for spoken in SCENARIOS}:
            return False
        self._answered("start", status, body)
        return True

    def rebuild(self, unit: str) -> None:
        # the page's own address for it: `/api/act/` opens to a product credential for the rows
        # named `product_…` alone
        self._pressed("preview_rebuild", f"/api/preview/{self.project}/{unit}/rebuild", {})

    def _pressed(self, action: str, path: str, body: dict) -> tuple[str, dict]:
        return self._answered(action, *self._post(path, body))

    def _post(self, path: str, body: dict) -> tuple[int, object]:
        return self.run.world.http(
            "POST", self.installation.url + path, token=self.installation.tokens[self.who],
            body=body, timeout=min(1800, self.run.remaining()))

    def _answered(self, action: str, status: int, body: object) -> tuple[str, dict]:
        if status != 200 or not isinstance(body, dict) or not body.get("ok"):
            said = body.get("message") or body.get("detail") if isinstance(body, dict) else body
            self.run.refused(f"{self.who}'s {action}", str(said))
            raise StageFailed(f"{self.who}'s {action} was refused ({status}): {said}")
        return body.get("message", ""), body.get("data") or {}

    def turns(self) -> list[dict]:
        return self.act("product_thread")[1].get("turns") or []

    def room(self) -> list[dict]:
        return self.act("product_thread", thread=self.project)[1].get("turns") or []

    def say(self, message: str) -> str:
        before = len([t for t in self.turns() if t["role"] == "agent"])
        text, data = self.act("product_say", message=message)
        if not data.get("pending"):
            return text

        def answered():
            said = [t for t in self.turns() if t["role"] == "agent"]
            return said[before:]

        late = self.run.wait_for("the product role's answer", answered, within=self.ANSWER_WITHIN)
        return late[-1]["text"]

    def kept(self) -> set[str]:
        waiting = self.act("product_pending")[1].get("pending") or []
        return {r["since"] for r in waiting if r["kind"] == "requirement"}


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
