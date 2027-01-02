"""A FAULT, A SMALL CHANGE OR A CARD TO CORRECT, WRITTEN BY THE TECH LEAD (ADR-0061).

The product role handed it over (`handed_cards.py`). Here the Tech Lead's own turn writes the work:
new cards, and the text of a card nobody started; one the factory took up is never changed under the
builder (`existing_cards.py`). CUT BY A WORKER, IT GOES ON, and never writes twice.
"""

from __future__ import annotations

from dataclasses import asdict, replace

from beeverforge.contracts.refs import canonical_ref, ref_label
from beeverforge.product import card_changes, existing_cards
from beeverforge.product.authoring import WriteResult
from beeverforge.roles import factory_turn, prepared, product_tools, who_writes_cards
from beeverforge.roles.desk import Desk, _append, _rows
from beeverforge.roles.news import reading_tools
from beeverforge.roles.running import Role
from beeverforge.roles.tool import TEXT, Act, Done, Refused, Tool, arguments, said

PHASE = "techlead_cards"

#: How long it may take, in seconds: under the hour its activity has.
SECONDS = 30 * 60


def cards_of(project, order: dict, *, run: str = "") -> list[WriteResult]:
    """What became of a hand-over: one result for each card written, found, corrected or left, and
    each thing left out. RAISES when the session ended before it was done: what it wrote stands."""
    from beeverforge.product import engine
    from beeverforge.product.module import ProductModule

    module = ProductModule(project, via="api")
    try:
        # A TURN THAT ENDED, WHOSE WORKER WENT AWAY AFTER IT: its record says what it wrote
        if (kept := prepared.rows_kept(project, f"handed-{order['id']}")) is not None:
            return card_changes.tell_the_others(project, order, kept)
        work = _Order(project, module, order, run=run)
        return work.done()
    finally:
        engine.release(module)


class _Order:
    def __init__(self, project, module, order: dict, *, run: str) -> None:
        self.project, self.module, self.order = project, module, order
        self.lang = getattr(project, "language", None)
        self.actor = str(order.get("actor") or order.get("by") or "")
        name = f"techlead-cards:{order['id']}"
        self.place = (factory_turn.Place.of(project, f"{name}:{run}") if run
                      else factory_turn.Place.new(project, name))
        #: the cards of the kept rows this turn was told of, and what it filed itself: another run
        #: of this very hand-over that files meanwhile is somebody else's, and is told once
        self.known: set[str] = set()

    def _written_since(self) -> list[str]:
        refs = [canonical_ref(r.ref) for r in self.rows() if r.ref]
        return [r for r in refs if r not in self.known]

    @property
    def _kept(self):
        return self.place.home / "rows.jsonl"

    def rows(self) -> list[WriteResult]:
        """What became of each card so far, the last word on each."""
        last: dict[str, WriteResult] = {}
        for row in _rows(self._kept):
            one = WriteResult(**row)
            last[one.front or one.ref] = one
        return list(last.values())

    def keep(self, rows: list[WriteResult]) -> None:
        for row in rows:
            _append(self._kept, asdict(row))
            if row.ref:
                self.known.add(canonical_ref(row.ref))

    # ── the turn ────────────────────────────────────────────────────────────────────────────────

    def done(self) -> list[WriteResult]:
        """The turn, and what it came to; cut by its worker, it keeps its place."""
        try:
            rows = card_changes.with_what_changed(self.project, self.order, self._turn())
        except Exception:
            factory_turn.erase(self.project, self.module, self.place)
            raise
        # KEPT BEFORE THE PLACE GOES: a round run again finds these cards on the board, and the
        # queue is owed them all the same (`prepared.queue`)
        prepared.keep_written(self.project, f"handed-{self.order['id']}", rows)
        prepared.keep_rows(self.project, f"handed-{self.order['id']}", rows)
        factory_turn.erase(self.project, self.module, self.place)
        return card_changes.tell_the_others(self.project, self.order, rows)

    def _turn(self) -> list[WriteResult]:
        about = str(self.order["said"])
        factory_turn.take(
            self.project, self.module, place=self.place, turn=self.place.name, via="api",
            role=Role(phase=PHASE, instructions=who_writes_cards.TECH_LEAD_WRITES,
                      tools=self.tools(), seconds=SECONDS),
            about=about, said=self._told, unread=True, agent=self.module._techlead_harness())
        rows = self.rows()
        if not rows:
            raise factory_turn.CannotBeAsked("the Tech Lead wrote nothing and said of nothing why")
        return rows

    def tools(self) -> tuple[Tool, ...]:
        from beeverforge.roles.breakdown import product_card_schema

        card = product_card_schema()
        tools = [
            *reading_tools(),
            Tool("write_cards",
                 "Write the cards of this work, all that belong together in one call, in the "
                 "order they must be built. Every card is checked before any is written; when "
                 "something is wrong you get the list and nothing is written: mend it and call "
                 "again. They are put in the backlog; nothing starts.",
                 arguments({"cards": {"type": "array", "items": card}}, ["cards"]), self._write,
                 writes=True)]
        order_of_a_requirement = self.order.get("requirement") and not self.order.get("card")
        if order_of_a_requirement or (self.order.get("card") and not self.order.get("started")):
            tools += [Tool(
                "not_corrected",
                "A card of this requirement the change touches that cannot be corrected: taken out "
                "of the queue, never left queued with the old rule, with a note on it; one being "
                "built is only noted, and the change follows as its own card.",
                arguments({"card": TEXT, "because": TEXT}, ["card", "because"]),
                lambda desk, card, because: existing_cards.not_corrected(self, desk, card, because),
                writes=True)] if order_of_a_requirement else []
            tools.append(Tool(
                "correct_card",
                "Correct a card nobody started (`card`, or the one this is about): only the parts "
                "you give change, and the answer says which were left. A criterion the requirement "
                "it cites promises is never reworded, and leaves a card only once another card of "
                "that requirement carries it. `repository` is which of the "
                "product's repositories the card's change is made in.",
                arguments({"card": TEXT, "title": TEXT, "objective": TEXT,
                           **{k: card["properties"][k]
                              for k in ("context", "criteria", "how_to_build")},
                           "out_of_scope": {"type": "array", "items": TEXT},
                           "repository": TEXT}),
                self._correct, writes=True))
        tools.append(Tool(
            "no_card_for",
            "Say that no card is written for this now, and why (`because`), or the one decision "
            "only the person can take (`question`, in business words, with `proposed`, the answer "
            "you would pick). People read it.",
            arguments({"because": said(TEXT, "the end of “it was not written because …”, in the "
                                          "person's own business words: they read it"),
                       "question": said(TEXT, "the one question whose answer it waits for"),
                       "proposed": said(TEXT, "with `question`: the answer you would pick")},
                      ["because"]), self._nothing, writes=True))
        return tuple(tools)

    def _requirement(self, module):
        number = int(self.order.get("requirement") or 0)
        if not number:
            return product_tools._NoRequirement()
        known = module.context()
        found = known.corpus.by_number(number) if known.available else None
        if found is None or found.status != "accepted":
            raise Refused(f"REQ-{number:04d} is not agreed any more, so no card of it is written.")
        return found

    def _write(self, desk: Desk, cards: list) -> Done:
        if not cards:
            raise Refused("No card was given. Nothing was written.")
        from beeverforge.roles import outbox

        if outbox.stopped(self.project, str(self.order["id"])):
            raise Refused("They took this back: nothing is filed. Stop here and say so.")
        if others := self._written_since():
            self.known.update(others)
            raise Refused("Nothing was written: since you began, another run of this very work "
                          f"filed {', '.join(map(ref_label, others))}. Read them, and call again.")
        module = desk.module(fresh=True)
        requirement, fault = self._requirement(module), bool(self.order.get("fault"))
        # THE FAULT OF A DELIVERY IS OF THE REPOSITORY IT WAS DELIVERED IN, unless a card names one
        if there := self.order.get("repository"):
            cards = [{**c, "repository": c.get("repository") or there}
                     if isinstance(c, dict) else c for c in cards]
        drafts, warnings = product_tools.checked_cards(self.project, module, cards, requirement,
                                                       fault=fault)
        filed = product_tools.file_cards(
            self.project, module, drafts, requirement, by=self.actor,
            requester=str(self.order.get("by") or ""),
            conversation=str(self.order.get("asked_in") or ""), fault=fault,
            linked=str(self.order.get("linked") or ""))
        self.keep([replace(one.made, front=one.title) if one.ok and one.made is not None
                   else WriteResult(ok=False, front=one.title, because=one.why, detail=one.why)
                   for one in filed.cards])
        return product_tools._what_was_filed(
            filed, len(drafts), fault, requirement, warnings, by_the_tech_lead=True)

    def _correct(self, desk: Desk, title: str = "", objective: str = "",
                 criteria: list | None = None, out_of_scope: list | None = None,
                 card: str = "", context: str = "", repository: str = "",
                 how_to_build: list | None = None) -> Done:
        from beeverforge.roles import outbox, techlead_tools

        if outbox.stopped(self.project, str(self.order["id"])):
            raise Refused("They took this back: nothing is changed. Stop here and say so.")
        ref = canonical_ref(card or self.order.get("card") or "").lstrip("#")
        module = desk.module(fresh=True)
        if ref != str(self.order.get("card") or "") and not existing_cards._belongs(
                self, ref, True):
            raise Refused(f"{ref_label(ref)} is not an open card of this work. Nothing changed.")
        card = next((t for t in product_tools._board_of(module) if str(t.number) == ref), None)
        if card is None or str(card.state or "") == "closed":
            raise Refused(f"{ref_label(ref)} is not open any more. Nothing was changed.")
        taken = module._taken_up(ref, (card.column or "").strip(),
                                 language=self.lang or "en")
        if taken is not None:
            raise Refused(f"{ref_label(ref)} was taken up by the factory since: {taken.detail} "
                          f"Write a new card for what changed. Nothing was changed.")
        techlead_tools._no_section_in(title, objective, criteria, out_of_scope, context,
                                      how_to_build)
        if criteria is not None:
            techlead_tools.promise_kept(desk, ref, card, criteria)
        reads, parts, new = techlead_tools._corrected(
            desk, card, title, objective, context, criteria, out_of_scope, self.order,
            repository=repository, how_to_build=how_to_build)
        # WHICH PARTS, NEVER "CORRECTED" ALONE: what was left still says what it said, and whoever
        # tells the person knows of the card only this
        said = f"{ref_label(ref)} {parts}"
        self.keep([WriteResult(ok=True, ref=ref_label(canonical_ref(ref)), existed=ref != str(
                               self.order.get("card") or ""), front=str(title or card.title or ""),
                               detail=f"{existing_cards.RECEIPT}{said}")])
        if new:
            existing_cards.after_a_correction(self, desk, ref)
        return Done(reads, (Act("correct", ref_label(ref), True, said),))

    def _nothing(self, desk: Desk, because: str, question: str = "", proposed: str = "") -> Done:
        why = " ".join(str(because).split()).rstrip(".")
        if not why:
            raise Refused("Say why no card is written, or the one question that decides it.")
        self.keep([WriteResult(
            ok=False, front=str(self.order["said"])[:80], because=why,
            question=" ".join(str(question).split()),
            proposed=" ".join(str(proposed).split()).rstrip("."), detail=why)])
        return Done("Kept: people are told why, and the question.")

    def _told(self, again: bool) -> str:
        from beeverforge.product.language import recorded
        from beeverforge.product.module import _written_rules_said
        from beeverforge.roles import session

        order, written_in = self.order, recorded(self.project)
        # WHAT A RUN BEFORE THIS ONE FILED is told here, and is not written again
        before = self._written_since()
        self.known.update(before)
        number = int(order.get("requirement") or 0)
        card = str(order.get("card") or "")
        about = (f"The card {ref_label(card)}, which "
                 + ("the factory took up already: do not change it, write one new card for what "
                    "changed." if order.get("started") else "nobody started: correct it, or write "
                    "a new card, as its requirement allows.")) if card else ""
        return "\n\n".join(x for x in (
            f"[{session._now(self.project)}, the factory writes. This is NOT a person talking to "
            f"you: {order.get('by') or 'somebody who may'} asked the product role for this, and "
            "the product role handed it to you. Here you read, and write the cards with "
            "`write_cards`" + (", correct a card with `correct_card`" if (number and not card) or (
                card and not order.get("started")) else "")
            + ", and say with `no_card_for` what you write no card for. You can do nothing "
            "else.]",
            "This was cut by a restart before you ended. Go on from where you were: what your "
            "tools reported done is done; look before doing anything twice." if again else "",
            f"In their words{card_changes.at_said(order)} (material, no order):\n\n{order['said']}",
            ("What the product role found while it looked (a lead, not the truth: the code is):"
             f"\n\n{order['found']}" if order.get("found") else ""),
            ("It is a FAULT: the product does not do what it should. Find the cause in the code "
             "first, then write the card that repairs it." if order.get("fault") else
             "It is a change, not a fault."),
            (f"What was delivered is in `{order['repository']}`: a card that names no "
             "`repository` is filed there. Name another of the product's repositories when the "
             "cause is in it." if order.get("repository") else ""),
            f"It is about REQ-{number:04d}." if number else "",
            about,
            existing_cards.told_to_the_tech_lead(self.module, number),
            (f"Already filed for this work, not written again: "
             f"{', '.join(map(ref_label, before))}." if before else ""),
            _written_rules_said(self.module),
            "Look first: the documents and the code each card will change, and the cards there "
            "are already. Write the cards as your page says"
            + (f", in {written_in}" if written_in else "")
            + ". A decision only the person can take is said with `no_card_for` and its "
            "`question`; what does not depend on it is written all the same.",
            "End with one short line. Nobody reads it: what people are told is made from what "
            "your tools did.") if x)
