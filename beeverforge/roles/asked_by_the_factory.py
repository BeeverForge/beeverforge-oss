"""A QUESTION OF THE FACTORY'S OWN, ANSWERED BY THE SESSION'S ROLE (ADR-0061, `engine.consult`).

WHO ASKS. The job's gathering (what is this file for?), the tech lead before a person is asked
(does the record say it?), the platform recording a decision (which open question does it answer?).
Nobody is talking: on a project whose product role is a session they were still put to the other
role, cold, with none of the memory and none of the tools the one people talk to has.

NOW THE SAME ROLE ANSWERS THEM, reading only: it is handed the tools that only read, so there is
nothing to refuse. The turn has a place of its own (`factory_turn.py`) and is in nobody's
conversation. It is ended in the time such a question always had, or sooner when the activity it
runs in has less.

WHAT IT ANSWERS IS WHAT THE FACTORY'S QUESTION ALWAYS GOT (`role.ProductAnswer`): the words, and
what they stand on. A caller settles a question only on evidence that checks out
(`knowledge/gather.established`), so the role names it on one line by itself, and the platform
checks it against the product's record as it checks any other (`module._bound_answer`).
"""

from __future__ import annotations

import logging
import re

from beeverforge.roles import factory_turn, session
from beeverforge.roles.news import reading_tools
from beeverforge.roles.running import Role

log = logging.getLogger("beeverforge.roles")

PHASE = "product_consult"

#: How long one question may take, in seconds: what the activities that put several of them in a
#: row count for each (`workflow._gather`).
SECONDS = 12 * 60

STANDS_ON = "STANDS ON:"

_STANDS = re.compile(rf"^[\s>*_`-]*{STANDS_ON[:-1]}[*_`]*\s*:[*_`]*(?P<what>.*)$", re.I | re.M)
_REQUIREMENT = re.compile(r"^REQ[- ]?0*(\d+)\b", re.I)


def said_to_it(question: str, *, context: str, now: str) -> str:
    """The question as the session reads it. It says first who asks, because the page the session
    works from describes a person's message and this is not one."""
    return "\n\n".join(x for x in (
        f"[{now}, the factory asks you a question of its own. This is NOT a person: nobody spoke, "
        "so nothing can be agreed, written or started on it, and you have only your reading "
        "tools.]",
        f"It is about: {context}" if context else "",
        f"The question:\n{question}",
        "Look before you answer: the documents, the code, the board, and what people said. Answer "
        "the question and nothing else, in the form it asks for: your words are read by a program "
        "or written on a card, so no greeting, no question back, and nothing about how you looked. "
        "When what you can read does not say it, say that and guess nothing.",
        f"Then, on one last line by itself, what your answer stands on and you opened: "
        f"`{STANDS_ON}` followed by each, separated by `;` — a requirement as REQ-12, a page of "
        f"what is known of the code (the .okf folder of the documents) by its path, a source file "
        f"by its path under src/ — or the word nothing.") if x)


def answer(project, question: str, *, context: str = "", module=None):
    """The role's answer to the factory's `question`, as a `ProductAnswer`. Never an exception for
    a role that could not be asked: every caller reads `ok`, and puts the question to a person."""
    from beeverforge.product import engine
    from beeverforge.product.module import ProductModule
    from beeverforge.product.role import ProductAnswer
    from beeverforge.product.semaphore import refuse_a_model_here

    refuse_a_model_here(PHASE)
    mine = module is None
    module = module or ProductModule(project, via="api")
    place = factory_turn.Place.new(project, "question")
    try:
        known = module.context()
        if not known.available:
            return ProductAnswer(ok=False, error=str(getattr(known, "reason", "") or ""))
        text = factory_turn.take(
            project, module, place=place, turn=place.name, about=question,
            role=Role(phase=PHASE, instructions=session.page_of(project), tools=reading_tools(),
                      seconds=SECONDS),
            said=lambda _again: said_to_it(question, context=context, now=session._now(project)))
        return _as_an_answer(module, text)
    except Exception as exc:  # noqa: BLE001 — said, and the caller asks a person instead
        from beeverforge.product.model import scrub_credentials

        why = scrub_credentials(f"{type(exc).__name__}: {exc}")[:300]
        log.warning("BEEVERFORGE_ROLE_FACTORY_QUESTION_UNANSWERED project=%s about=%s: %s",
                    getattr(project, "name", "?"), context[:80], why)
        return ProductAnswer(ok=False, error=why)
    finally:
        factory_turn.erase(project, module, place)
        if mine:
            engine.release(module)


def _as_an_answer(module, text: str):
    """What the session said, with what it stands on checked against the record."""
    from beeverforge.product.module import (
        _bound_answer,
        _in_repository_terms,
        _signal_gaps,
    )
    from beeverforge.product.role import ProductAnswer, Reading

    said, stands = _STANDS.sub("", text).strip(), [m["what"] for m in _STANDS.finditer(text)]
    cited = [one.strip().strip("`*\"'").strip() for line in stands for one in line.split(";")]
    reading = Reading(kind="question")
    for one in cited:
        if found := _REQUIREMENT.match(one):
            reading.requirements.append(int(found[1]))
        elif one.startswith("src/"):
            reading.code.append(one)
        elif one and one.lower().rstrip(".") != "nothing":
            reading.concepts.append(one)
    given = _bound_answer(module, ProductAnswer(ok=bool(said), text=said, reading=reading,
                                                error="" if said else "it only named its sources"))
    # CODE NO PAGE DESCRIBES, READ FOR THIS, is asked of the knowledge pipeline as ever
    _signal_gaps(module, given)
    return given.model_copy(update=_in_repository_terms(module, {"text": given.text},
                                                        product_wide=True))
