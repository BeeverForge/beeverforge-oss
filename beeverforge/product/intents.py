"""What a person can ASK the product role to do, beyond talking.

The announcement, the board triage and the Needs Action sweep are things this role can do on its
own. Until something schedules them they are functions nobody calls — so the cheapest way to make
them real is to let a person ask, in the channel, in their own words.

IT LIVED IN `beeverforge/runtime/slack/` UNTIL #105, and nothing about it was ever Slack: 587 lines
whose
only import is `re`, matching a client's own sentence to an intent. Not one line of this file
changed on the way out, which is the evidence — a module that needed editing to leave a vendor's
package would have been coupled to it. ADR-0038 rule 3 says that package renders and parses; this
parses a PERSON, not a transport, and every word below already said "the channel" rather than
"Slack". A guard now scans that package for modules indifferent to Slack
(`test_provider_seams.py::test_nothing_in_the_slack_package_is_INDIFFERENT_TO_slack`), because the
seam guard that existed skipped the whole directory and could never have seen this.

MATCHED CONSERVATIVELY. These are the few messages that must NOT be answered as conversation, and
the cost of the two mistakes is not symmetric: a missed intent means somebody rephrases, while a
false one means the role answers a question by running a board sweep. So the patterns are anchored
and specific, and anything unrecognised falls through to the conversation — which is the path that
handles being wrong gracefully.

THE READING ONES NEVER WRITE. Triage reports, the sweep reports, the announcement announces —
the first-pass rule from ADR-0019, and it holds for the same reason: on request or on a schedule,
this role has the least context exactly when it is asked to look at everything at once.

AND THE WRITING ONES ARE GONE (#565). This file's premise — "a missed intent means somebody
rephrases" — is false in a conversation with a model: the person does not know there is a sentence
to find, and the model that understood them had no act to hand it to. `accept`, `drop`, `decision`
and `fact` left first (slice a); `close`, `correct`, `align`, `breakdown` and `refine` followed
(slices b and c). The role proposes each with a marker (`role.ACTS`), staged for the person's yes
by the same branch of `engine._run_intent` these rows reached. Breakdown and refine wrote on the
match alone, an exception this file argued for; they are staged like the rest now, at the price it
named for that: one extra message. What is left reads, or proposes the queue — which is staged —
and every row anchors at the start of the message, so the guards that kept a scan honest went with
the rows that scanned.
"""

from __future__ import annotations

import re

#: An optional VOCATIVE before the verb. People address a named agent — "Nina, faz a triagem" — and
#: anchoring hard at the start made every one of those a miss, which is the most obvious way anyone
#: would actually phrase it. Deliberately narrow: one short token followed by a comma or a colon, so
#: "o que a triagem disse semana passada" (no comma) stays a question.
_VOCATIVE = r"(?:[@<]?[\w.-]{1,20}[>,:]\s*)?"

#: intent → pattern. Anchored at the start so "what did the triage say last week?" stays a question.
_START = r"^\s*" + _VOCATIVE

#: Typographic quotes, stripped off captures in `match_intent`: a trailing » left inside a capture
#: is written onward as the person's words.
_QUOTES = "«»\"“”'‘’"

#: THE GESTURES AS THEY READ, each anchored at the start of the message.
_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("announce", re.compile(
        _START + r"(se apresent|apresent[ae]([- ]se)?|quem (é|e) voc[êe]"
                 r"|introduce yourself|who are you)", re.IGNORECASE)),
    ("triage", re.compile(
        _START + r"(faz(er)?|faça|roda(r)?|rode|revis(a|ar|e)|organiz(a|ar|e)|run|do)\b"
                 r".{0,30}\b(triagem|board|quadro|casa|house|triage)s?\b", re.IGNORECASE)),
    ("needs_action", re.compile(
        _START + r"(olh(a|ar|e)|v[êe]|ver|revis(a|ar|e)|check|look)\b"
                 r".{0,30}\b(needs?[- ]action|needs?[- ]business[- ]review"
                 r"|needs?[- ]tech[- ]intervention|precisa(m)? de a[çc][ãa]o"
                 r"|revis[ãa]o de neg[óo]cios?|interven[çc][ãa]o t[ée]cnica"
                 r"|impedimentos?|parad[ao]s?|bloquead[ao]s?)\b",
        re.IGNORECASE)),
    # RETIRED 2026-10-10 (#565): `accept`, `decision` and `drop` are acts the role proposes —
    # `[[ACORDO: REQ-N]]`, `[[REGISTRO: REQ-N; …]]`, `[[DESCARTE: REQ-N; …]]`
    # (`role.REQUIREMENT_ACTS`). On a live run "pode aceitar o 66" and "sim, concordo com o
    # requisito 66" matched none of these rows, and the model that understood both had no act
    # to hand them to. What the rows guarded — said, not asked, planned or refused; the
    # decision and the reason in the person's own words — is in each marker's instruction,
    # and the branches that stage them are unchanged.
    # RETIRED 2026-10-11 (#565 slices b and c): `close`, `correct`, `align`, `breakdown` and
    # `refine` are acts the role proposes — `[[FECHAR: …]]`, `[[CORRIGIR: …]]`, `[[TITULO: …]]`,
    # `[[ALINHAR: …]]`, `[[QUEBRAR: …]]`, `[[REFINAR: …]]` (`role.ACTS`). On the run, "pode fechar o
    # final 9" matched none of these rows and the role, which understood it, said only the person
    # could close a card. What the rows guarded — said, not asked or planned; the card and the
    # requirement named, never guessed — is in each marker's instruction, and the branches that
    # stage them are the ones these rows reached; breakdown and refine now wait for the yes too.
    # the brownfield first pass
    # Two shapes, because people say both: the verb ("documenta o que existe") and the noun with a
    # helper verb ("faz o levantamento do código"). Anchoring on only one of them missed the other,
    # which is the sort of gap that reads as "it just doesn't work".
    ("baseline", re.compile(
        _START + r"(?:(faz(er)?|faça|roda(r)?|rode|come[çc](a|ar|e)|start)\s+(o|a|um|uma)?\s*)?"
                 r"(document\w*|levant\w*|mapei\w*|mapeamento|engenharia reversa|survey)\b"
                 r".{0,40}\b(produto|c[óo]digo|codigo|que (j[áa] )?existe|sistema|code|product)\b",
        re.IGNORECASE)),
    # RETIRED 2026-10-10 (#565): `fact` is an act the role proposes, `[[FATO: …]]`
    # (`role.REQUIREMENT_ACTS`). What this row guarded — only what the person told the role to
    # note down, never a hypothesis discussed or a rhetorical question — is in that marker's
    # instruction; the branch it reached (`engine._run_intent`) still refuses a question.
    # "monta a fila", "propose the next queue" — ASKED FOR A PROPOSAL, IN THOSE WORDS.
    #
    # THE QUESTIONS LEFT THIS ROW (2026-12-14): "o que entra agora?", "próximos da fila?", "what's
    # next in the queue?" matched it, and a person who asked what was authorised was answered with
    # a queue to approve. A question goes to the role, which reads the queue and answers it
    # (`acts.procedure("queue")`); asked what SHOULD come next, the role proposes it with its
    # marker. The queue word stays REQUIRED: without it a question about yesterday's incident once
    # ended in "Aprovo?", with a pending whose admin "sim" would spend.
    ("queue", re.compile(
        _START + r"(?:suger\w*|sugir\w*|mont[ae]r?|prioriz\w*|prop[õo](?:e|em|nha|r)"
                 r"|suggest|propose|draft|prioriti[sz]e)\b"
                 r".{0,30}\b(fila|todo|to-?do|sequ[êe]ncia|queue|sequence)\b",
        re.IGNORECASE)),
    # "pode começar?" / "vamos tocar isso" / "bora começar" — HOW A CLIENT ASKS FOR THE THING the
    # queue gesture above is named after. Every word in that pattern is operator vocabulary
    # ("próximos", "fila", "TO-DO", "sequência"), and a client saying the ordinary sentence fell
    # through to conversation — where the role reads it as A REQUEST and offers to draft a NEW
    # REQUIREMENT to somebody who just asked to start the work already agreed. Answering "shall I
    # write that down?" to "can we start?" is the surface admitting its vocabulary is not the
    # client's.
    #
    # THE SAME GESTURE, SO THE SAME GATE: this stages a queue proposal, and an approver's yes is
    # what spends money. Nothing here reaches the pipeline on the match alone.
    #
    # END-ANCHORED, unlike its sibling above, and that is the whole defence. "vamos começar" IS the
    # gesture; "vamos começar a discutir o relatório de julho" is a plan for a conversation, and
    # arming the spend gate off it is precisely what the queue pattern's own comment warns about.
    # So the clause must END at the verb, give or take a particle people actually append.
    # THIS IS A SHORTCUT, NOT A GATE — and that changed after it failed on the first real use.
    # "podemos avançar?" carried none of these verbs, so the gesture fell through to conversation.
    # The list below is now an OPTIMISATION (one model call instead of two when it matches); the
    # escape is `role.QUEUE_MARKER`, declared by the model that reads every word of the message.
    # Adding verbs here is still worth it — it is free and it keeps the common phrasings cheap —
    # but a word missing from it costs a round trip now, not the gesture.
    ("queue", re.compile(
        _START + r"(?:pode(?:mos)?|posso|podia|vamos|bora|d[áa]\s+pra|"
                 r"can\s+we|shall\s+we|let'?s|should\s+we)\s+"
                 r"(?:j[áa]\s+)?(?:come[çc]ar|iniciar|tocar|arrancar|avan[çc]ar|seguir|"
                 r"prosseguir|andar|start|begin|proceed|move\s+on|get\s+going)\b"
                 r"(?:\s+(?:isso|iss[ao]\s+a[íi]|o\s+trabalho|as\s+tarefas|this|the\s+work))?"
                 r"(?:\s+(?:ent[ãa]o|j[áa]|agora|logo|hoje|amanh[ãa]|now|then|today))?"
                 r"\s*[?!.…]*\s*$",
        re.IGNORECASE)),
    # End-anchored: "como está A CORREÇÃO DAQUELE PROBLEMA?" is a question about one thing and
    # deserves an answer about that thing, not the whole board's status line.
    ("status", re.compile(
        _START + r"(status|situa[çc][ãa]o|como (est(á|a)|estamos|vai))\s*[?!.\s]*$",
        re.IGNORECASE)),
)


#: EVERY ROW ANCHORS AT THE START OF THE MESSAGE (#565): the gestures that named a card or a
#: requirement were scanned anywhere in it, behind a clause anchor, a bridge, a negation lookbehind
#: and a question test — all four left with them.
_INTENTS: tuple[tuple[str, re.Pattern[str]], ...] = _PATTERNS


# ── THE TWO LISTS A PERSON ASKS ABOUT, in question form ──────────────────────────────────────────
#: A sentence that asks: it ends with "?", or it opens as a question or as "show me".
_OPENS_A_QUESTION = re.compile(
    r"^\W*(?:e |and |mas |but |ent[ãa]o |so )?" + _VOCATIVE +
    r"(?:what|what's|which|who|is|are|any|anything|how many|show|list|tell|give|o que|qual|quais|"
    r"quem|quantos|quantas|h[áa]|existe|existem|tem|temos|est[áa]|algum|alguma|mostra\w*|lista\w*|"
    r"diz\w*|me d[áa])\b", re.IGNORECASE)
_SENTENCES = re.compile(r"(?<=[.!?])\s+|\n+")

#: Needs Tech Intervention, the board's column: by its name, or by what it holds. Read first:
#: "needs tech intervention" has the word "needs" the other list uses too.
_TECH = re.compile(
    r"needs?[- ](?:an?\s+)?tech(?:nical)?[- ]intervention|interven[çc][ãa]o t[ée]cnica|"
    r"(?:stuck|stopped|parked|halted)\s+(?:in|on|at)\s+(?:the\s+)?(?:factory|pipeline)|"
    r"(?:parad[oa]s?|travad[oa]s?|presos?)\s+(?:na|em|d[ao])\s+f[áa]brica|"
    r"f[áa]brica\b.{0,20}\b(?:parad[oa]|travad[oa]|presa?)", re.IGNORECASE)
#: Needs Business Review, the product owner's list: by its name, by the name it had, and by what it
#: holds: what is blocked, what waits for the person.
_BUSINESS = re.compile(
    r"needs?[- ](?:an?\s+)?business[- ]review|revis[ãa]o de neg[óo]cios?|"
    r"(?:precisa|precisam|necessita|necessitam)\s+de\s+(?:uma\s+)?revis[ãa]o|"
    r"needs?[- ]action|(?:precisa|precisam)\s+de\s+a[çc][ãa]o|"
    r"\bblocked\b|\bbloquead[oa]s?\b|\bwhat(?:'s| is| are)?\s+(?:is\s+)?holding\b|"
    r"\bwhat\s+needs\s+(?:me|my\b|a decision)|\bwaiting\s+(?:for|on)\s+me\b|"
    r"(?:precisa|precisam|espera|esperam|aguarda|aguardam)\s+(?:de |por )?(?:mim|minha decis[ãa]o)|"
    r"\bimpedimentos?\b", re.IGNORECASE)

BUSINESS_REVIEW, TECH_INTERVENTION = "business_review", "tech_intervention"

#: The names Needs Business Review had before, as a person still writes them.
_OLD_BUSINESS_NAME = re.compile(r"needs?[- ]action|(?:precisa|precisam)\s+de\s+a[çc][ãa]o",
                                re.IGNORECASE)


def uses_the_old_name_of_the_business_list(text: str) -> bool:
    """Whether a message that asks for the Needs Business Review list calls it by a name it had
    before ("needs action"), so the facts can say that it is the same list."""
    return asks_what_needs(text) == BUSINESS_REVIEW and bool(_OLD_BUSINESS_NAME.search(str(text)))


def asks_what_needs(text: str) -> str:
    """WHICH OF THE TWO LISTS A MESSAGE ASKS ABOUT, in the form of a question: `BUSINESS_REVIEW`
    (Needs Business Review, the product owner's list, and what it was called before: "needs
    action", "blocked", "what needs me"), `TECH_INTERVENTION` (the board's Needs Tech Intervention
    column, what is stuck in the factory) or `""` for a message that asks about neither. Only a
    sentence that asks — a "?" or how it opens — so "unblock #12" and "the export is blocked on
    the vendor" ask nothing. The technical list is read first."""
    for sentence in _SENTENCES.split(str(text or "")):
        if not sentence.strip() or not (
                sentence.rstrip(" \t*_\"'”»)").endswith("?") or _OPENS_A_QUESTION.search(sentence)):
            continue
        for kind, pattern in ((TECH_INTERVENTION, _TECH), (BUSINESS_REVIEW, _BUSINESS)):
            if pattern.search(sentence):
                return kind
    return ""


def _asks_rather_than_tells(text: str, end: int) -> bool:
    """Whether the gesture that ended at `end` sits inside a question — read by the floor's own
    gestures (`actions/floor_intents.py`), which still scan a message.

    The CLAUSE decides, not the message: "o que você acha? faz o merge do #12" is a question
    followed by an instruction, and reading the whole message would throw the instruction away.
    """
    terminator = re.search(r"[.!?;\n]", text[end:])
    return bool(terminator) and terminator.group(0) == "?"


def _unquote(value: str) -> str:
    """A capture with the quotation the person copied around it taken off: a capture is free text
    that travels onward, and a stray » must not travel with it."""
    return value.strip().strip(_QUOTES).strip()


#: A card as a message names one: `#33`, `DAR-7`, `acme/web#1` — never a bare number, which counts.
_NAMES_A_CARD = re.compile(r"#\d{1,12}\b|\b[A-Z][A-Z0-9_]*-\d{1,12}\b")


#: AN ORDER ABOUT THE PLATFORM'S OWN THINGS, in a clause of its own: what the retired rows above
#: read (split, align, close, correct, write, withdraw, queue, show), said of a requirement, a card
#: or the queue. Read to keep a message away from a question it does not answer
#: (`followup.about_something_else`), never to act on it: what is ordered is the role's to read. The
#: things are named because a product's own words share the verbs — "não, fecha a janela sozinho" is
#: a fault, and orders nothing.
_OF_THE_PLATFORM = (r"(?:requisitos?|requirements?|req-?\d+|cart(?:ão|ao|ões|oes)|cards?|tickets?|"
                    r"fila|queue|backlog)")
#: Where an order opens: a clause of its own, after what is said politely or agreed before it.
_OPENS_AN_ORDER = (r"(?:^|[,.!?;:\n—–-]|\b(?:e|and|mas|but|por favor|please|pode|podes|can you|"
                   r"agora|now|sim|yes)\b)\s*")
_ORDERS = re.compile(
    _OPENS_AN_ORDER + r"(?:part[ae]|partir|divid[ae]|separ[ae]|quebr[ae]|split|break|"
    r"pass[ae]|mud[ae]|mov[ae]|troc[ae]|alinh[ae]|move|change|align|"
    r"fech[ae]|encerr[ae]|close|cri[ae]|abr[ae]|create|open|file|"
    r"escrev[ae]|redig[ae]|regist[ae]|registr[ae]|anot[ae]|write|draft|record|"
    r"corrig[ae]|correct|retir[ae]|tir[ae]|apag[ae]|descart[ae]|withdraw|drop|remove|"
    r"p[oõ]e|ponha|met[ae]|coloc[ae]|coloque|put|add|"
    r"mostr[ae]|list[ae]|show|list)(?:-(?:me|nos|o|a|os|as))?\s"
    r"[^.!?;\n]{0,60}?\b" + _OF_THE_PLATFORM + r"\b"
    # …AND AN ORDER THAT POINTS AT WHAT SOMEBODY ELSE SAID: "sim, faz o q ela pediu" was the answer
    # to the role's question, and was recorded as a delivery that works. What the person themselves
    # asked is not one: "sim, faz o que pedi" may say how the thing works, and the judge reads it
    r"|" + _OPENS_AN_ORDER + r"(?:faz|faça|façam|segue|do|follow)\s+(?:exatamente\s+|exactly\s+)?"
    r"(?:(?:o|a|os|as|aquilo)\s+q(?:ue)?|como|what(?:ever)?|as)\s+"
    r"(?!(?:eu|I|we|pedi|queria|quero|preciso|esperava)\b)\w", re.IGNORECASE)


def orders_something(text: str, *, answering: bool = False) -> bool:
    """Whether `text` asks the role for one of its own acts: a typed intent (`match_intent`), cards
    to put in the queue (`queueing.asked_to_queue`), or an act on a requirement, a card or the
    queue. `answering` — the message opens with a yes or a no — leaves the typed intents out:
    "sim, podemos avançar" is the yes to what was asked, and no order for the queue."""
    from beeverforge.product.queueing import asked_to_queue

    body = text or ""
    return bool((not answering and match_intent(body)) or asked_to_queue(body)
                or _ORDERS.search(body))


def match_intent(text: str) -> tuple[str, dict] | None:
    """`(intent, captures)` for the first row the message matches, or None."""
    body = text or ""
    for name, pattern in _INTENTS:
        m = pattern.search(body)
        if not m:
            continue
        if name == "needs_action" and asks_what_needs(body):
            # A QUESTION ABOUT THE TWO LISTS IS ANSWERED FROM THE LIST ITSELF (`blockers_told`),
            # not by the sweep that classifies the column's cards one by one
            continue
        if name == "queue" and _NAMES_A_CARD.search(body):
            # A MESSAGE THAT NAMES A CARD IS ABOUT THAT CARD: "put #33 next in the queue" matched
            # this shortcut and was answered with a proposal of what should start, which need not
            # hold #33. It goes to the role, which has an act for a named card (`role.QUEUE_MARKER`)
            continue
        captures = {}
        for key, value in (m.groupdict() or {}).items():
            trimmed = _unquote(value) if value else ""
            if trimmed:
                captures[key] = trimmed
        return name, captures
    return None
