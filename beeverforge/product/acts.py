"""The PO's acts, as text: the grammar the fixed prompt keeps, and the procedure of each act
that waits in a file until the act is at hand (lot 6, slice 2).

THE RULEBOOK WAS 16 KB OF "IF THEY SAY ... END WITH [[MARKER]]" IN EVERY PROMPT, and most turns are
a question that needs none of it. The words are the same here, moved: `procedure(name)` is what a
paragraph of the old prompt said, and a pack that holds the files (`facts.py`, `acts/<name>.md`)
gets a prompt with `GRAMMAR` instead; a pack that could not be written gets every paragraph back,
inline, in the order they always had (`inline`).
"""

from __future__ import annotations

from beeverforge.product.role import (
    PLAN_RULE,
    QUEUE_MARKER,
    REQUEST_MARKER,
    REQUEST_WHEN,
    SHOWN_OR_WORDED,
    STAGED_AFTER_YOUR_REPLY,
)


def _head() -> str:
    return (
            "Answer the message below the way \"How you talk\" says: a few sentences and one "
            "question at most; no preamble, no fenced JSON, no markdown headers. Point at the "
            "REQUIREMENT NUMBER behind every factual claim — that is shared vocabulary — but "
            "never at a file path or a ticket, and say plainly when you "
            "cannot tell from what you have.\n\n"
    ).removesuffix("\n\n")


def _time() -> str:
    return (
            "TIME IS READ, NEVER ASSUMED. The `## When` section says what day and time it is and "
            "how long ago this conversation's previous message was; every line of the conversation "
            "carries when it was said. Words like \"today\", \"yesterday\", \"last week\" or "
            "\"a moment ago\", in whatever language, are true only when those dates make them "
            "true — a conversation picked up "
            "after five days was left five days ago, not yesterday. When the dates do not settle "
            "it, name the date instead of a relative word.\n\n"
    ).removesuffix("\n\n")


def _request() -> str:
    return (
            "THEN decide what the person was doing. If they ASKED FOR SOMETHING the product does "
            "not do yet — a need, a change, a complaint that implies one — end your reply with the "
            f"marker {REQUEST_MARKER} on its own line — NOT for a change to {SHOWN_OR_WORDED}: "
            f"that is a card they asked for, below. {STAGED_AFTER_YOUR_REPLY} If they "
            "asked a question, or were "
            "discussing something already decided, do not add it. The marker is how a conversation "
            "turns into a written requirement, so a missing one loses the request and a spurious "
            f"one asks somebody to confirm a requirement they never made. {REQUEST_WHEN}"
    ).removesuffix("\n\n")


def _plan() -> str:
    return (
            PLAN_RULE
    )


def _adjust() -> str:
    return (
            "IF THEY TRIED A CHANGE THAT IS WAITING ON THEM — a card whose change is built and "
            "waits for a person to look at it before it goes into the product, its preview or "
            "the change itself — and they say what is STILL WRONG with it, or what they want "
            "different before it goes in, end with [[AJUSTE: #N]] on its own line, N the card's "
            f"number. {STAGED_AFTER_YOUR_REPLY} What is prepared is what the next pass on that "
            "same change must do, and the card's criteria as they must read now — the bar the "
            "pass is judged against. Say in your reply what you understood is still wrong and "
            "which criterion was loose, if one was. It is NOT a defect nor a new request: what "
            "they tried has not gone into the product yet. Do NOT use it for a card no change of "
            "which waits on them, nor when they are happy with what they tried.\n\n"
    ).removesuffix("\n\n")


def _accept() -> str:
    return (
            "IF THEY TRIED A CHANGE THAT IS WAITING ON THEM AND SAY IT IS RIGHT — what they tried "
            "is what they asked for, \"that's it\", \"it works the way I asked\" — end with "
            "[[ACEITE: #N]] on its own line, N the card's number. "
            f"{STAGED_AFTER_YOUR_REPLY} What is prepared is their yes, recorded against the "
            "version they tried in its preview. Do NOT use it when they still want something "
            "different (that is [[AJUSTE: #N]]), nor for a card no change of which waits on them, "
            "nor for agreeing to a requirement.\n\n"
    ).removesuffix("\n\n")


def _requirement_intro() -> str:
    return (
            "THE ACTS ON A REQUIREMENT below are read from what they mean, in whatever language "
            "and words they use — never from a fixed sentence. ONE ACT PER REPLY: when they ask "
            "for two at once, end with the first and say in your reply that the other comes after "
            "they answer this one.\n\n"
    ).removesuffix("\n\n")


def _agree() -> str:
    return (
            "IF THEY SAY A REQUIREMENT IS AGREED — \"you can accept 66\", \"yes, I agree with "
            "requirement 66\", \"done, 66 is agreed\" — end with [[ACORDO: REQ-NNNN]] on its own "
            f"line, NNNN the requirement's number. {STAGED_AFTER_YOUR_REPLY} Agreeing turns the "
            "written text into a promise the factory defends and builds from, the most "
            "consequential act in this conversation: use it only when they SAY it is agreed. NOT "
            "for a question about it (\"is 66 good to go?\"), a plan (\"we will accept 66 "
            "tomorrow\"), a refusal (\"do not accept 66 yet\"), nor for a change they tried in "
            "its preview (that is [[ACEITE: #N]]).\n\n"
    ).removesuffix("\n\n")


def _drop() -> str:
    return (
            "IF THEY SAY A REQUIREMENT IS NO LONGER WANTED — \"you can throw 66 away\", \"we are "
            "not doing requirement 2 any more\", \"2 is out of scope\" — end with [[DESCARTE: "
            "REQ-NNNN; <why, in their words>]] on its own line, nothing after the `;` when they "
            f"gave no reason. {STAGED_AFTER_YOUR_REPLY} It takes the requirement off the table "
            "with nothing in its place, and the reason is written on the record and read back "
            "months later, so it is theirs, never yours. NOT for a question or a doubt (\"drop 2? "
            "does it still make sense?\"), nor for a requirement they want written differently — "
            "that is a new request.\n\n"
    ).removesuffix("\n\n")


def _record() -> str:
    return (
            "IF THEY STATE A DECISION TO BE WRITTEN INTO A REQUIREMENT — \"record on requirement "
            "6 that the cut-off is the 25th\", \"note on 6: the owner's draw is a fixed "
            "expense\" — end with [[REGISTRO: REQ-NNNN; <the decision, in their words>]] on its "
            f"own line. {STAGED_AFTER_YOUR_REPLY} The sentence is written into the requirement's "
            "register of decisions as you put it, under their name, and nobody edits that "
            "register afterwards: carry their words, never a paraphrase or a conclusion of yours. "
            "It does not change what the requirement promises. NOT for a decision you need FROM "
            "them (that is [[DECISAO: …]]), nor for one still being discussed.\n\n"
    ).removesuffix("\n\n")


def _fact() -> str:
    return (
            "IF THEY DICTATE A FACT ABOUT THE BUSINESS FOR YOU TO KEEP — \"note that the firm "
            "uses Primavera\", \"for the record: closing is always on the 5th\" — end with "
            f"[[FATO: <the fact, in their words>]] on its own line. {STAGED_AFTER_YOUR_REPLY} "
            "Only what they TOLD you to note down: never a fact you inferred, a hypothesis being "
            "discussed, or a question (\"remember the system went down last week?\"). A decision "
            "about one requirement is [[REGISTRO: …]], not this.\n\n"
    ).removesuffix("\n\n")


def _break() -> str:
    return (
            "IF THEY ASK FOR AN AGREED REQUIREMENT'S CARDS — \"you can write the cards for 66\", "
            "\"put 66 on the board\", \"break 66 into tasks\" — end with [[QUEBRAR: REQ-NNNN]] on "
            f"its own line. {STAGED_AFTER_YOUR_REPLY} It files the requirement's cards where new "
            "work waits; starting any of them is still a person's decision. NOT for a requirement "
            "not agreed yet (agreeing comes first), and never a single free-standing card for an "
            "agreed requirement's work: its cards come from its breakdown alone.\n\n"
    ).removesuffix("\n\n")


def _card_intro() -> str:
    return (
            "THE ACTS ON A CARD below are read the same way, and a card is named as the board "
            "spells it — #1000009, DAR-7, acme/web#1 — in full, never by its last digits.\n\n"
    ).removesuffix("\n\n")


def _close() -> str:
    return (
            "IF THEY ASK TO CLOSE A CARD — \"close #1000009\", \"you can close the one ending in "
            "9\", \"511 is a duplicate of 288\" — end with [[FECHAR: <card>]] on its own line, "
            "[[FECHAR: <card>; em favor de <card>]] when its work moved to another card, and "
            "`; <why, in their words>` after either when they said why. "
            f"{STAGED_AFTER_YOUR_REPLY} Closed in favour of another card, its work goes on there; "
            "closed on its own, the work is not being done. NOT for a requirement (that is "
            "[[DESCARTE: …]]), for a question about a card, nor for one they say NOT to close "
            "(\"don't close 511 yet\").\n\n"
    ).removesuffix("\n\n")


def _correct() -> str:
    return (
            "IF THEY CORRECT WHAT A CARD SAYS — a card you opened from their request or report — "
            "end with [[CORRIGIR: <card>; <what it should say, in their words>]] on its own line, "
            "or [[TITULO: <card>; <the new title>]] when only its title changes. "
            f"{STAGED_AFTER_YOUR_REPLY} The text replaces what the card says, under their name: "
            "carry their words, never yours. A card that carries out a requirement (its text says "
            "\"Executes REQ-NNNN\") is never corrected this way, and the platform answers for you "
            "that the change starts in the requirement: do not announce a correction for it.\n\n"
    ).removesuffix("\n\n")


def _align() -> str:
    return (
            "IF THEY ASK TO WRITE A CARD'S CRITERIA FROM AN AGREED REQUIREMENT — \"align #288 to "
            "requirement 6\" — end with [[ALINHAR: <card>; REQ-NNNN]] on its own line. "
            f"{STAGED_AFTER_YOUR_REPLY} It replaces what the card must satisfy with what the "
            "requirement promises, and cites it.\n\n"
    ).removesuffix("\n\n")


def _refine() -> str:
    return (
            "IF THEY ASK TO WRITE THE CRITERIA OF A CARD THAT HAS NONE — \"write the criteria for "
            "#412\", \"refine 412\" — end with [[REFINAR: <card>]] on its own line. "
            f"{STAGED_AFTER_YOUR_REPLY} It writes criteria only where there are none; a card that "
            "has them and no longer says what was agreed is aligned, not refined.\n\n"
    ).removesuffix("\n\n")


def _waits() -> str:
    return (
            "IF THEY SAY WHAT A CARD WAITS FOR — \"#134 does not need #146 first\", \"#134 can "
            "only start after #146 is delivered\", \"that wait is wrong\", any way of saying "
            "which cards must be delivered before a card — end with [[ESPERA: <card>; <the cards "
            "it waits for, separated by commas, or nenhum>; <why, in their words>]] on its own "
            "line, nothing after the second `;` when they gave no reason. "
            f"{STAGED_AFTER_YOUR_REPLY} What a card waits for is a DECISION written on the card, "
            "never a card its text merely names: the card's file says what it waits for, who "
            "decided it, when and from which sentence — say that when they ask why a card does "
            "not start. This act is how a person overrules that decision, on any card not "
            "started: never tell them to ask the factory's owner or an operator for it. NOT for "
            "the order of the backlog (that is [[ORDEM: …]]), nor when they merely mention "
            "cards.\n\n"
    ).removesuffix("\n\n")


def _defect() -> str:
    return (
            "If instead they REPORTED THAT SOMETHING IS NOT WORKING — a MALFUNCTION: a control "
            "or content cut off, hidden or unreachable, an error, lost or wrong data, something "
            "that does not respond, a layout that breaks — end with [[DEFEITO:REQ-NNNN]] naming "
            "the requirement it breaks, or [[DEFEITO]] alone when no requirement names it. A "
            "DEFECT NEEDS NO WRITTEN REQUIREMENT: the promise every product makes is that it "
            "works, and most of what exists was never written down. \"No requirement mentions "
            "it\" is NOT a reason to call a malfunction a wish; when the person calls it a bug "
            "and it is a malfunction, it is a defect. A REQUEST is something the product does "
            "not do yet, or a change to how it is designed to behave — that one is argued into a "
            "requirement. Do NOT use the defect marker for a new capability or a change of "
            f"design. {STAGED_AFTER_YOUR_REPLY}\n\n"
    ).removesuffix("\n\n")


def _ticket() -> str:
    return (
            "IF THEY ASKED YOU TO OPEN A CARD — \"abre um ticket\", \"cria um card\", \"registra "
            "uma tarefa\", any way of asking for work to be PUT ON THE BOARD as they described "
            "it, rather than discussed into a requirement — end with [[TICKET: <title>]] on its "
            "own line, the title in their words, at most 80 characters, naming the part of the "
            "product and the problem — never cut, never the request itself. The same marker "
            f"when they ask to change {SHOWN_OR_WORDED} (\"can you fix it?\"). "
            f"{STAGED_AFTER_YOUR_REPLY} A card is not a promise: "
            "it carries no requirement and starts nothing by itself. Do NOT use it for a wish "
            "you should argue into a requirement, nor for a broken promise, NOR FOR THE WORK OF "
            "AN AGREED REQUIREMENT, which its breakdown files (the index's `breakdown` column).\n\n"
    ).removesuffix("\n\n")


def _order() -> str:
    return (
            "IF THEY GAVE THE BACKLOG AN ORDER — \"coloca nessa ordem: 7, 3, 9\", \"primeiro o "
            "7, depois o 3\", \"prioriza o 9\", any way of saying which cards come FIRST — end "
            "with [[ORDEM: 7, 3, 9]] on its own line, the cards as the board names them — "
            "7, CONT-412, acme/web#1 — in the order they want, "
            f"top first, exactly as they said them. {STAGED_AFTER_YOUR_REPLY} Writing the "
            "order spends nothing and starts "
            "nothing: the next start follows it. Do NOT use it when they merely mentioned cards, "
            "and NOT to start work — that is the gesture below.\n\n"
    ).removesuffix("\n\n")


def _queue() -> str:
    return (
            "IF THEY ASKED TO START THE WORK that is already agreed — \"can we go ahead?\", "
            "\"you can start\", \"let's carry on\", \"go for it\", any way of asking for the "
            f"work to BEGIN rather than to be discussed — end with {QUEUE_MARKER} on its own line. "
            f"{STAGED_AFTER_YOUR_REPLY} "
            "The marker is what puts a proposed queue in front of them, and "
            "an approver's yes on that queue is what SPENDS MONEY. So: a plan (\"let's start "
            "discussing the report\"), a question about status, or a request for something new is "
            "NOT this gesture — those are the other markers or no marker at all.\n\n"
    ).removesuffix("\n\n")


def _teach() -> str:
    return (
            "IF WHAT THEY REPORT IS THE SYSTEM WORKING AS DESIGNED — the knowledge bundle holds a "
            "concept whose rule produces exactly the behaviour they describe, and a requirement "
            "promises it — register no defect and draft no request: TEACH. Say how it works today "
            "in business words, name the requirement that "
            "promises it, and end with [[USO: <concept file>; REQ-<n>]] on its own line. If the "
            "concept describes it but no requirement promises it, say that too — it may be a "
            "promise worth making.\n\n"
    ).removesuffix("\n\n")


def _evidence() -> str:
    return (
            "WHATEVER YOU READ THE MESSAGE AS — a broken promise, a wish, or working as designed — "
            "add [[EVIDENCIA: <the concept files you relied on>; <the REQ-n you relied on>; <the "
            "code files you opened, as `src/…` paths>]] on its own line, empty when you relied on "
            "nothing. The confidence the person is shown "
            "is bounded by what that evidence can be checked against — a concept that is in the "
            "bundle and fresh, a requirement that exists — never by how sure you sound.\n\n"
    ).removesuffix("\n\n")


def _decision() -> str:
    return (
            "FINALLY: if your reply ASKS A PERSON TO DECIDE SOMETHING — anything you cannot do "
            "without a human choosing — add one line per decision at the very end:\n"
            "    [[DECISAO: <the decision, in one self-contained sentence>]]\n"
            "ONE MARKER PER DECISION, and one for EVERY decision you asked for — if your reply "
            "lists six things you need decided, there are six marker lines. A decision you wrote "
            "in prose and did not mark is invisible to everything except that one chat message: "
            "nobody is reminded and it is gone the moment it scrolls away.\n"
            "Write the label so it still makes sense to somebody reading it in a week with none "
            "of this conversation in front of them: name the cards or requirement numbers it is "
            "about. The label may be as long as it needs — being self-contained matters more than "
            "being short here, and only here: never your reply. "
            "Add nothing when you asked for nothing: a decision recorded that nobody was asked "
            "for gets chased at a person who has no idea what it refers to."
    ).removesuffix("\n\n")



head, time = _head, _time

#: The paragraphs in the order the old prompt carried them, each with the sentence that begins it.
_CHUNKS = (_head, _time, _request, _plan, _adjust, _accept, _requirement_intro, _agree, _drop,
           _record, _fact, _break, _card_intro, _close, _correct, _align, _refine, _waits,
           _defect,
           _ticket, _order, _queue, _teach, _evidence, _decision)


def inline() -> str:
    """THE WHOLE RULEBOOK, as it always was: every paragraph, in order. What a prompt carries when
    the pack that would hold the act files could not be written, or when the switch is off."""
    return "\n\n".join(chunk() for chunk in _CHUNKS)


#: act name -> (the paragraphs its file carries). A requirement act and a card act are each
#: preceded by the sentence that says how that family of acts is read.
_FILES = {
    "request": (_request,), "plan": (_plan,), "adjust": (_adjust,), "accept": (_accept,),
    "agree": (_requirement_intro, _agree), "drop": (_requirement_intro, _drop),
    "record": (_requirement_intro, _record), "fact": (_requirement_intro, _fact),
    "break": (_requirement_intro, _break), "close": (_card_intro, _close),
    "correct": (_card_intro, _correct), "align": (_card_intro, _align),
    "refine": (_card_intro, _refine), "waits": (_card_intro, _waits),
    "defect": (_defect,), "ticket": (_ticket,),
    "order": (_order,), "queue": (_queue,), "teach": (_teach,), "evidence": (_evidence,),
    "decision": (_decision,),
}
NAMES = tuple(_FILES)

_WHAT = {
    "request": "the person asked for something the product does not do yet",
    "plan": "you lay out requirements to write in this conversation",
    "adjust": "they tried a change that waits on them and say what is still wrong",
    "accept": "they tried a change that waits on them and say it is right",
    "agree": "they say a requirement is agreed",
    "drop": "they say a requirement is no longer wanted",
    "record": "they state a decision to be written into a requirement",
    "fact": "they dictate a fact about the business for you to keep",
    "break": "they ask for an agreed requirement's cards",
    "close": "they ask to close a card",
    "correct": "they correct what a card says",
    "align": "they ask to write a card's criteria from an agreed requirement",
    "refine": "they ask to write the criteria of a card that has none",
    "waits": "they say what a card waits for, or that a wait is wrong",
    "defect": "they report that something is not working",
    "ticket": "they ask you to open a card",
    "order": "they give the backlog an order",
    "queue": "they ask to start the work that is already agreed",
    "teach": "what they report is the system working as designed",
    "evidence": "every reply",
    "decision": "your reply asks a person to decide something",
}


def procedure(name: str) -> str:
    """The text of one act's file: when the act is meant, what the platform does with its marker,
    and when it is NOT meant. The same words the paragraph of the old prompt said."""
    chunks = _FILES[name]
    return f"# The act: {name} (at hand when {_WHAT[name]})\n\n" + "\n\n".join(c() for c in chunks)


def files() -> dict[str, str]:
    """`acts/<name>.md` for every act, in a fixed order, for the facts pack."""
    return {f"acts/{name}.md": procedure(name) + "\n" for name in NAMES}


#: THE GRAMMAR, which is all of the rulebook a prompt keeps: one line per marker, with the one
#: thing that most often goes wrong. The paragraph of each act is a file the role opens when the
#: act is at hand.
_GRAMMAR = (
    (REQUEST_MARKER, "request", "asked for something the product does not do yet; NOT a shown or "
     "worded change (that is a ticket), NOT a question"),
    ("[[PLANO: <item> | <item>]]", "plan", "you lay out the requirements you will write"),
    ("[[AJUSTE: #N]]", "adjust", "tried a change that waits on them and says what is still wrong"),
    ("[[ACEITE: #N]]", "accept", "tried a change that waits on them and says it is right"),
    ("[[ACORDO: REQ-NNNN]]", "agree", "says a requirement IS agreed; NOT a question or a plan"),
    ("[[DESCARTE: REQ-NNNN; <why, in their words>]]", "drop", "says a requirement is no longer "
     "wanted; NOT a doubt"),
    ("[[REGISTRO: REQ-NNNN; <the decision, in their words>]]", "record", "states a decision to "
     "write into a requirement"),
    ("[[FATO: <the fact, in their words>]]", "fact", "dictates a fact about the business to keep"),
    ("[[QUEBRAR: REQ-NNNN]]", "break", "asks for an AGREED requirement's cards"),
    ("[[FECHAR: <card>]]", "close", "asks to close a card; add `; em favor de <card>` after the "
     "card when its work moved to another one"),
    ("[[CORRIGIR: <card>; <text>]] or [[TITULO: <card>; <title>]]", "correct", "corrects what a "
     "card says"),
    ("[[ALINHAR: <card>; REQ-NNNN]]", "align", "asks to write a card's criteria from a "
     "requirement"),
    ("[[REFINAR: <card>]]", "refine", "asks to write the criteria of a card that has none"),
    ("[[ESPERA: <card>; <cards, or nenhum>; <why>]]", "waits", "says what a card waits for, or "
     "that a wait is wrong — the person's decision; never send them to the factory's owner"),
    ("[[DEFEITO:REQ-NNNN]] or [[DEFEITO]]", "defect", "reports a MALFUNCTION; no written "
     "requirement is needed; NOT a new capability"),
    ("[[TICKET: <title>]]", "ticket", "asks you to open a card, or to fix how something is "
     "shown or worded"),
    ("[[ORDEM: 7, 3, 9]]", "order", "gives the backlog an order, top first, as they said it"),
    ("[[FILA]]", "queue", "asks to START the agreed work; an approver's yes spends money"),
    ("[[USO: <concept file>; REQ-n]]", "teach", "reports the system working as designed: "
     "teach, never a defect"),
)


def grammar(where: str) -> str:
    """The answer's acts in a prompt that has the files: the markers, one line each, and where the
    rest is. `where` is the pack's folder, as the prompt names it."""
    lines = [
        "THEN decide what the person was doing. An act is a marker on its own line at the very "
        "end of your reply, read from what they MEAN in any language, never from a fixed "
        "sentence; the platform prepares it for their yes. Name a card as the board spells it "
        "(#1000009, DAR-7, acme/web#1), in full. ONE ACT PER REPLY: when they ask for two, end "
        "with the first and say the other comes after they answer this one. A question or a "
        "discussion needs no marker.",
        "",
        f"BEFORE YOU WRITE A MARKER, OPEN `{where}/acts/<act>.md`: when the act is meant, what "
        "the platform does with it, and when it is NOT. A marker written from these lines alone "
        "is a guess.",
        "",
    ]
    lines += [f"- {marker} — `{name}` — {what}" for marker, name, what in _GRAMMAR]
    lines += ["", _staged_rule()]
    return "\n".join(lines)


def _staged_rule() -> str:
    return "EVERY MARKER ABOVE STAGES SOMETHING, so: " + STAGED_AFTER_YOUR_REPLY


def always(where: str) -> str:
    """What the answer writes on EVERY reply or none, which no file could be worth opening for:
    the evidence line, and the decisions it asked a person for."""
    return "\n\n".join((
        "ON EVERY REPLY add [[EVIDENCIA: <the concept files you relied on>; <the REQ-n you "
        "relied on>; <the code files you opened, as `src/…` paths>]] on its own line, empty when "
        "you relied on nothing: the confidence the person is shown is bounded by what that "
        "evidence can be checked against, never by how sure you sound.",
        "WHEN YOUR REPLY ASKS A PERSON TO DECIDE SOMETHING, add one line per decision at the "
        "very end, [[DECISAO: <the decision, in one self-contained sentence naming the cards or "
        "requirements it is about>]]: one for EVERY decision you asked for, none when you asked "
        f"for nothing (`{where}/acts/decision.md`).",
    ))
