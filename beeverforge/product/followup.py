"""The product role following through (ADR-0021) — the half she did not have.

Her memory was genuinely good where it was designed to be: requirements and domain facts live in a
git repository, versioned, attributed, reviewable. What she had no record of was what she ASKED.

A question put to a person in the channel was fire-and-forget. If nobody answered, it was simply
gone — and the requirement it was blocking waited for ever with nobody aware, which is the exact
shape of the failure a product owner exists to prevent. She also never learned whether a
requirement she wrote became work, or whether that work shipped, so she could never say the two
sentences the job is actually made of: **this is stuck on you**, and **this is done**.

TWO LOOPS, AND BOTH CLOSE BY OBSERVATION — no new integration, no reading anybody's replies:

    question   she asks about a specific ticket   closes when that finding is gone from the board
    delivery   a requirement became filed work    closes when all of that work is closed

The question loop is the one worth explaining. It would be tempting to close it when somebody
replies in Slack, which needs conversation history, a token scope, and a rule for what counts as an
answer. But "did they answer?" is not the question a product owner cares about — **"did the thing
get fixed?"** is. A ticket that gained its acceptance criteria is answered whether or not anybody
typed a word back, and a polite reply that changed nothing is not an answer at all.

AND SHE NAMES THE PERSON. `people.mention` has existed, tested, since the product role shipped, and
was called by nothing — so every question she asked was addressed to the room. "Somebody should
clarify #412" is a message everybody reads and nobody owns.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from beeverforge.contracts.refs import canonical_ref, ref_label
from beeverforge.memory.ledger import ACCEPTANCE, DELIVERY, QUESTION, Loop, open_loop

if TYPE_CHECKING:
    from beeverforge.product.corpus import Requirement

OWNER = "product"


def answered(waiting: list[Loop], live_keys: set[str]) -> dict[tuple[str, str, str], str]:
    """Which open questions the board has resolved — `{(kind, subject, about): outcome}`.

    `live_keys` is every `ticket:code` triage still reports. A question whose finding is gone was
    answered by the world, which is the only kind of answer that counts here.

    KEYED PER QUESTION, not per ticket: a ticket stalled for two weeks with no criteria holds TWO
    open questions, and the first version of this closed both the moment either resolved — the
    surviving problem died silently and was never chased again. Both reviewers found that hole
    independently, from opposite ends."""
    return {
        (QUESTION, loop.subject, loop.about): "resolved"
        for loop in waiting
        if loop.kind == QUESTION and f"{loop.subject}:{loop.about}" not in live_keys
    }


def delivered_to(conversation: str, requester: str) -> dict[str, str]:
    """Where a delivery is announced, as its loop's `context` holds it — `{}` when nobody's
    conversation is known, and the room hears it (#267 slice 3).

    THE CONVERSATION IS KEPT AS IT IS — it is where the announcement goes, and a digest cannot be
    sent to. The PERSON IS A DIGEST (`speaker.sealed`): the agenda compares it to say "you" to the
    requester alone, and nothing reads it back as a name. Who may see the loop at all is the
    conversation's to say (`agenda.audience`), exactly as who may read the conversation is."""
    from beeverforge.product.speaker import sealed

    out: dict[str, str] = {}
    if str(conversation or "").strip():
        out["conversation"] = str(conversation).strip()
    if sealed(requester):
        out["requester"] = sealed(requester)
    return out


def delivered(waiting: list[Loop], closed_issues: set[str]) -> dict[tuple[str, str, str], str]:
    """Requirements whose work is now ALL closed.

    All, not some: telling somebody their requirement is done while half of it is still open is the
    single fastest way to make every future "it's done" worthless."""
    out: dict[tuple[str, str, str], str] = {}
    for loop in waiting:
        if loop.kind != DELIVERY:
            continue
        # THE PROVIDER'S REFS, COMPARED AS THEY WERE WRITTEN (C-05). `int(n)` sat here, which
        # raises on a Jira ref and would take the whole sweep down — and the set it is
        # compared against is built from `Ticket.number`, a string. A subset test between a
        # set of ints and a set of strings is never true, so no delivery would EVER be
        # announced: silence, which is the one failure this loop exists to prevent.
        issues = {canonical_ref(n) for n in (loop.context.get("issues") or "").split(",")
                  if n.strip()}
        # WHAT REMAINS, NOT WHAT WAS PROMISED (ADR-0055 D10). A card withdrawn or removed from a
        # requirement will never be delivered, so "all of its work" is the work still to do — a
        # delivery that waited on a cancelled card waited for ever. When nothing remains, the
        # card's door closed the loop as cancelled already; it is not "delivered" here.
        issues -= cancelled_cards(loop)
        if issues and issues <= closed_issues:
            out[(DELIVERY, loop.subject, loop.about)] = "delivered"
    return out


def cancelled_cards(loop: Loop) -> set[str]:
    """The cards of a delivery that were cancelled while the rest of it still waits."""
    from beeverforge.memory.ledger import CANCELLED_CARDS

    return {canonical_ref(n) for n in str((loop.context or {}).get(CANCELLED_CARDS) or "")
            .split(",") if n.strip()}


#: Why she is asking at all. Said ONCE per batch, never per question: three questions each
#: carrying the same closing paragraph is what the product owner saw in the channel on 2026-07-28:
#: the justification stops being a reason and becomes wallpaper, and the messages read as a bot
#: looping rather than a colleague asking.

_ACCEPTANCE_Q = {
    "pt-BR": ("\n\nDeu para conferir? Se resolveu, é só me dizer que sim — se não resolveu, me "
              "conte o que ainda está errado que eu registro. Sem pressa: só não quero dar como "
              "resolvido o que ainda te atrapalha."),
    "en": ("\n\nDid you get a chance to check? If it works, just tell me so — if it does not, "
           "tell me what is still wrong and I will write it down. No rush: I only do not want to "
           "call something done while it is still getting in your way."),
}
_DELIVERED_DEFECT = {
    "pt-BR": "{sig}O problema que foi reportado aqui está corrigido — a correção já entrou no "
             "produto.",
    "en": "{sig}The problem reported here is fixed — the fix is in the product.",
}
_DELIVERED_REQ = {
    "pt-BR": "{sig}O que foi pedido no requisito {subject}{about} está pronto — todo o trabalho "
             "que saiu dele foi concluído.",
    "en": "{sig}What was asked for in requirement {subject}{about} is ready — all the work that "
          "came out of it is finished.",
}
#: A REQUIREMENT SINCE REMOVED (#490) is named as it was filed — its path — never by its number,
#: which may be another text's now: what the person reads is what the acceptance judge is told
#: (`module._delivered_as`).
_DELIVERED_FILED = {
    "pt-BR": "{sig}O que foi pedido no requisito registrado como {path}, já removido, está pronto "
             "— todo o trabalho que saiu dele foi concluído.",
    "en": "{sig}What was asked for in the requirement filed as {path}, since removed, is ready — "
          "all the work that came out of it is finished.",
}
#: A CARD SOMEBODY ASKED FOR (#481) — named as every other event names a card (`voice._card`),
#: because no requirement stands behind it to name instead.
_DELIVERED_TICKET = {
    "pt-BR": "{sig}O que foi pedido aqui está pronto — {card} já entrou no produto.",
    "en": "{sig}What was asked for here is ready — {card} is in the product.",
}
#: A CARD WHOSE CHANGE WAS ONLY DOCUMENTS (2026-12-13): filed, never "in the product" nor live —
#: nobody can try a document, they read it.
_DELIVERED_FILED_TICKET = {
    "pt-BR": "{sig}O que foi pedido aqui está pronto — {card} está arquivado na documentação.",
    "en": "{sig}What was asked for here is ready — {card} is filed in the documentation.",
}


_RELEASE_ABOUT = {"pt-BR": " do requisito {requirement}",
                  "en": " in requirement {requirement}"}
_RELEASE_WITH_ADDRESS = {
    "pt-BR": ("{sig}O que foi pedido{about} está pronto e já está no **ambiente de testes** — "
              "nada disso está valendo para os seus usuários ainda."
              "\n\nPara experimentar: {where}\n\n"
              "Dá uma conferida quando puder e me diga se funcionou. "
              "**Se funcionou, é o seu \"sim\" que coloca no ar** — se não funcionou, me conte "
              "o que ficou errado que eu devolvo para o time e nada sobe."),
    "en": ("{sig}What was asked for{about} is ready and is on the **test environment** — none of "
           "it is live for your users yet."
           "\n\nTo try it: {where}\n\n"
           "Have a look when you can and tell me whether it worked. "
           "**If it worked, it is your \"yes\" that puts it live** — if it did not, tell me what "
           "went wrong and I will send it back to the team and nothing goes out."),
}
_RELEASE_NO_ADDRESS = {
    "pt-BR": ("{sig}O que foi pedido{about} está pronto e já está no **ambiente de testes** — "
              "nada disso está valendo para os seus usuários ainda.\n\n"
              "Só que eu **não tenho o endereço** desse ambiente para te passar: o projeto não "
              "declarou onde é. Se você já sabe onde olhar, confere lá e me diga se funcionou. "
              "**Se funcionou, é o seu \"sim\" que coloca no ar** — se não funcionou, me conte o "
              "que ficou errado que eu devolvo para o time e nada sobe.\n\n"
              "Se não sabe onde olhar, peça ao time para colocar o endereço no "
              "`.beeverforge/project.yaml` que da próxima vez ele vem junto."),
    "en": ("{sig}What was asked for{about} is ready and is on the **test environment** — none of "
           "it is live for your users yet.\n\n"
           "Except I **do not have the address** of that environment to give you: the project has "
           "not declared where it is. If you already know where to look, check there and tell me "
           "whether it worked. **If it worked, it is your \"yes\" that puts it live** — if it did "
           "not, tell me what went wrong and I will send it back to the team and nothing goes "
           "out.\n\nIf you do not know where to look, ask the team to put the address in "
           "`.beeverforge/project.yaml` and next time it will come with the message."),
}


def _say(catalogue: dict[str, str], language: str | None) -> str:
    """One home for the fallback, shared with `voice._pick`: the language, then the deployment's
    default, then English — never a `KeyError` in a chat listener."""
    from beeverforge.product.voice import _pick

    return _pick(catalogue, language)


def acceptance_of(loop: Loop, *, ts: str) -> Loop:
    """The loop the delivery announcement opens. `subject` stays the requirement (or defect
    handle) so the two are traceable to each other; `about` carries the channel it was asked in.

    THIS IS THE LOOP THE ROLE IS NAMED AFTER. Everything before it — the board closing, the PR
    merging — is the factory agreeing with itself. Only this one asks the person who wanted the
    thing whether they got it, and it is the difference between a product owner and a status feed.
    """
    ctx = loop.context or {}
    gone = cancelled_cards(loop)
    cards = ",".join(n.strip() for n in str(ctx.get("issues") or "").split(",")
                     if n.strip() and canonical_ref(n) not in gone)
    return open_loop(ACCEPTANCE, loop.subject, owner=OWNER, ts=ts,
                     about=ctx.get("channel", ""),
                     context={"defect": ctx.get("defect", ""),
                              "asked_by": ctx.get("person", ""),
                              # THE CARDS IT DELIVERED (#448 slice 5) — never one cancelled out of
                              # it: a "did not work" files a defect linked to them, and the agenda's
                              # item names the first (`agenda._answered_at`). Both read it here,
                              # and it was never copied.
                              **({"issues": cards} if cards else {}),
                              # a card somebody asked for stays one when it is asked about (#481)
                              **({"ticket": "1", "title": ctx.get("title", "")}
                                 if ctx.get("ticket") else {}),
                              # THE REQUIREMENT AS IT WAS FILED (#490): asked about by what it
                              # was, never by a number a later file may carry
                              **filed_marks(*filed_from(loop))})


#: Where a requirement's delivery promise was filed from (#490): the requirement's path, as its
#: cards' `## Source` cites it, and the commit they were filed at. Written by the module's promise
#: (`ProductModule._track_requirement`), carried onto the acceptance (`acceptance_of`).
REQUIREMENT_PATH, REQUIREMENT_COMMIT = "requirement_path", "requirement_commit"


def filed_marks(path: str, commit: str) -> dict[str, str]:
    """The loop context recording where a requirement's promise was filed from — only what is
    known, so a promise with neither reads as one opened before #490."""
    marks = {REQUIREMENT_PATH: str(path or ""), REQUIREMENT_COMMIT: str(commit or "")}
    return {key: value for key, value in marks.items() if value}


def filed_from(loop: Loop) -> tuple[str, str]:
    """`(path, commit)` of the requirement `loop` was filed from — `""` for what it never recorded,
    as every loop opened before #490 did."""
    marks = (loop.context or {}) if loop else {}
    return str(marks.get(REQUIREMENT_PATH) or ""), str(marks.get(REQUIREMENT_COMMIT) or "")


def a_requirements_loop(loop: Loop | None) -> bool:
    """Whether `loop` is a requirement's — THE ONE RULE (#490), read by the resolver below, the
    "did not work" defect (`engine._violated_promise`) and the numbers the ledger retires
    (`retired.numbers_in_ledger`), so the three cannot drift apart.

    A requirement's loop is the product's DELIVERY or ACCEPTANCE whose subject is the number, and
    neither a defect's (`defect`) nor a card's (`ticket`). Every other loop with a digit subject
    holds a card's or an issue's number — a QUESTION about card 812, a CARD_QUESTION, a REMEDY or
    a FINDING — and reading one as a requirement's would retire 812 and mint REQ-0813 next."""
    if loop is None or getattr(loop, "kind", "") not in (DELIVERY, ACCEPTANCE):
        return False
    marks = loop.context or {}
    return (getattr(loop, "owner", "") == OWNER and str(loop.subject or "").isdigit()
            and not marks.get("defect") and not marks.get("ticket"))


def requirement_of(loop: Loop, corpus) -> Requirement | None:
    """The corpus requirement `loop` was filed from, or None — THE ONE RESOLVER for a loop (#490).

    A loop's subject is the requirement's number, and a number is reused when a requirement is
    removed and another written under it: a card merged under the old REQ-0001 then kept asking
    whether "requirement 1" worked, about a new REQ-0001 with nothing to do with it. So a loop that
    recorded the path it was filed from resolves only to the requirement still at that path
    (compared by file name: the corpus reads bare names, a card cites the directory too); a
    different file under the number is not it. A loop with no recorded path resolves by its number,
    as before. A loop that is no requirement's (`a_requirements_loop`) resolves to none."""
    from beeverforge.product.corpus import file_name

    if corpus is None or not a_requirements_loop(loop):
        return None
    found = corpus.by_number(int(loop.subject))
    path, _commit = filed_from(loop)
    if found is None or (path and file_name(path) != file_name(found.path)):
        return None
    return found


def gone_from(loop: Loop, corpus) -> bool:
    """Whether the requirement `loop` was filed from is no longer the one under its number — it
    recorded a path, and `requirement_of` does not resolve it. A loop with no recorded path is never
    gone: nothing says which text it meant."""
    return bool(filed_from(loop)[0]) and requirement_of(loop, corpus) is None


def _named_as_filed(loop: Loop, corpus, language: str | None, filed: dict[str, str],
                    numbered: dict[str, str], **fields: str) -> str:
    """`numbered`'s sentence about the requirement `loop` was filed from — or `filed`'s, by the path
    it was filed from, when that requirement is gone from `corpus` (`filed_and_gone`, #490)."""
    gone = filed_and_gone(loop, corpus)
    if gone:
        return _say(filed, language).format(path=gone, **fields)
    return _say(numbered, language).format(subject=loop.subject, number=loop.subject,
                                           **{"about": "", **fields})


def filed_and_gone(loop: Loop, corpus) -> str:
    """The path `loop` was filed from when that requirement is gone from `corpus` (`gone_from`) —
    what a person is told it was, since its number may be another text's — or "": still there,
    never recorded, or no corpus to say."""
    return filed_from(loop)[0] if corpus is not None and gone_from(loop, corpus) else ""


#: A REQUIREMENT NAMED BY ITS NUMBER — "requisito 21", "requirement 21", "REQ-0021" (K2): the person
#: naming the delivery they answer about.
_REQUIREMENT_NAMED = re.compile(
    r"\b(?:requisito|requirement|req)\s*[-#nº°.]*\s*0*(\d{1,6})\b", re.IGNORECASE)


def requirements_named(text: str) -> set[str]:
    """The requirement numbers `text` names ("requisito 8", "REQ-0008"), as a loop's subject."""
    return {str(int(n)) for n in _REQUIREMENT_NAMED.findall(text or "")}


def acceptance_question(loop: Loop, *, agent_name: str = "",
                        language: str | None = None) -> str:
    """Appended to the delivery announcement. One question, answerable in one word, with the exit
    stated — a person who cannot check right now must not feel chased."""
    return _say(_ACCEPTANCE_Q, language)


def release_of(issue: str, *, channel: str, ts: str, requirement: str = "",
               where: str = "", conversation: str = "", requester: str = "",
               run: str = "") -> Loop:
    """The loop that opens when a job parks waiting to go to production.

    An ACCEPTANCE loop, deliberately, rather than a kind of its own: it asks the same question
    ("did this work for you?"), it is read by the same judge, and it closes the same way — on the
    person's own words and never on silence. What makes it a RELEASE is the context, which is also
    the only thing that can make an answer spend money, so it is one narrow field rather than a
    parallel machine somebody has to keep in step.

    `subject` is the issue, because that is what the approval names when it is delivered.

    THE REQUESTER'S OWN COPY (#448 slice 4). With `conversation`, the same question asked of the
    person who asked for the card, where they asked (`events.staged_for_you`): it lives in that
    conversation (`agenda.audience`), so their answer there is read (`module._acceptances_here`)
    and the room's turns never see it, and its reminder goes there too. `about` is that
    conversation, so the two copies are two rows of the ledger and never one — the room's is keyed
    on the room. `requester` is ALREADY A DIGEST (`speaker.sealed`), as the card's delivery holds
    it: the round never has the person's id, and sealing a digest again would name nobody.

    `run` is the run of the parked job the question is about (#448 slice 4), on both copies: what
    the room is told once when the requester says it is right is keyed on it
    (`events.tried_and_right`). Absent on a question asked before it was recorded.
    """
    where_asked = str(conversation or "").strip()
    return open_loop(ACCEPTANCE, f"release-{issue}", owner=OWNER, ts=ts,
                     about=where_asked or channel,
                     context={"release_issue": str(issue), "requirement": requirement,
                              "where": where, "channel": channel,
                              **({"conversation": where_asked} if where_asked else {}),
                              **({"requester": str(requester)}
                                 if where_asked and str(requester or "").strip() else {}),
                              **({"run": str(run)} if str(run or "").strip() else {})})


def requirement_behind(issue: str, waiting: list[Loop]) -> str:
    """The requirement whose delivery this issue belongs to, or "" — read off the OPEN loops.

    Free: the delivery loop already carries `requirement → issues`, and it is already in memory
    when this is asked. The alternative was another board read to fetch a title, on a path that
    runs every hour, against a quota shared with the poller and every job.

    "" when nothing claims it, and that is said rather than guessed: an issue filed by hand, or one
    whose delivery loop already closed, belongs to no requirement this can name — and naming the
    wrong one to a client is worse than naming none.

    NOR DOES A CARD SOMEBODY ASKED FOR, OR A DEFECT (#481): their loops' subjects are handles
    (`cartao-12`, `defeito-88`), and the release question read one as "do requisito defeito-88".

    COMPARED IN THE ONE SPELLING (#485), as every other reader of the loop compares
    (`events._deliveries_of`): this was the one that matched the ref as typed, so `#12` asked
    about the card the loop holds as `12` found no requirement behind it.
    """
    want = canonical_ref(issue)
    for loop in waiting:
        marks = loop.context or {}
        if loop.kind != DELIVERY or marks.get("ticket") or marks.get("defect"):
            continue
        issues = {canonical_ref(i) for i in str(marks.get("issues") or "").split(",")
                  if i.strip()}
        if want in issues:
            return loop.subject
    return ""


def is_release(loop: Loop) -> str:
    """The issue this loop would release, or "" — the ONE reading of that context field.

    A second hand-written `.get("release_issue")` beside a branch that spends money is how the two
    drift; this file has already paid for a set maintained beside the fact it describes."""
    return str((loop.context or {}).get("release_issue") or "") if loop else ""


def release_question(*, requirement: str = "", where: str = "", agent_name: str = "",
                     language: str | None = None) -> str:
    """What the client reads when something is ready for them to try.

    NO PIPELINE VOCABULARY. "staging", "deploy", "aprovação de produção" and "release" are all
    operator words, and the whole point of this bridge is that the person who knows whether the
    change is right should not have to learn them. What they are told is: it is ready to try, here
    is where, and their answer is what puts it in front of everyone.

    AND IT SAYS WHAT THE YES DOES. A confirmation whose consequence is unstated is not one — this
    particular yes puts software in front of the client's own users, which is the largest thing
    anybody is asked to approve on this surface.
    """
    sig = f"{agent_name}: " if agent_name else ""
    about = _say(_RELEASE_ABOUT, language).format(requirement=requirement) if requirement else ""
    # AN EMPTY ADDRESS CHANGES THE SENTENCE, it does not just remove a line (#122). Without this
    # the message still said "dá uma conferida quando puder" with nowhere to confer — the reader
    # looks for a link, finds none, and concludes the platform is broken rather than that their
    # own project never declared where to look. Saying so is what gets it declared.
    table = _RELEASE_WITH_ADDRESS if where else _RELEASE_NO_ADDRESS
    return _say(table, language).format(sig=sig, about=about, where=where)


#: WHERE A DELIVERED DOCUMENT IS READ (K8): a document card's delivery is accepted for its
#: CONTENT, by its requester, in business words — so the announcement names the document and where
#: to read it.
_DELIVERED_DOCUMENTS = {
    "pt-BR": " O documento entregue está em {where}: leia lá e me diga se diz o que você precisa.",
    "en": " The document delivered is at {where}: read it there and tell me whether it says what "
          "you need.",
}


def documents_where(paths: list[str], links: list[str]) -> str:
    """Each document by its path and, when there is one, the page where a person reads it."""
    return "; ".join(f"`{p.strip()}`" + (f" ({links[i].strip()})"
                                         if i < len(links) and links[i].strip() else "")
                     for i, p in enumerate(paths))


def documents_line(loop: Loop, *, language: str | None = None) -> str:
    """The sentence that names the documents a delivery delivered and where to read them (K8) —
    "" for a delivery of code. Read from the loop (`loops.with_its_documents`)."""
    paths = [p for p in str((loop.context or {}).get("documents") or "").split(",") if p.strip()]
    if not paths:
        return ""
    links = str((loop.context or {}).get("documents_at") or "").split(",")
    return _say(_DELIVERED_DOCUMENTS, language).format(where=documents_where(paths, links))


def delivered_text(loop: Loop, *, agent_name: str = "", language: str | None = None,
                   corpus=None, title: str = "") -> str:
    """The sentence she could never say. Unprompted, because somebody asked for this weeks ago and
    has no reason to be watching a board to find out it happened.

    A DEFECT delivery is a different sentence. Its loop subject is `defeito-88` — an internal
    handle around a board issue number the client never sees — and the requirement template would
    have produced "o que foi pedido no requisito defeito-88 está pronto": a phrase about a number
    nobody recognises, for something nobody *asked* for (somebody complained). The person who
    reported a problem gets the sentence that closes THAT loop: the problem is fixed.

    A CARD SOMEBODY ASKED FOR is a third (#481): its subject is `cartao-12`, and the requirement
    sentence would name a requirement that does not exist. It names the card.

    A REQUIREMENT SINCE REMOVED is a fourth (#490): with the `corpus`, a loop whose requirement is
    gone from the path it was filed from names that path, never "requirement N" — another text may
    carry its number now.

    `title` is the requirement's own, set beside its number when the project's role is a session and
    could not say the news itself (`roles/news.py`): "requirement 13" alone does not say WHAT was
    asked for. A classic project passes none, and its sentence is not a byte different."""
    sig = f"{agent_name}: " if agent_name else ""
    if (loop.context or {}).get("ticket"):
        from beeverforge.product.voice import _card

        table = (_DELIVERED_FILED_TICKET if loop.context.get("documents_only")
                 else _DELIVERED_TICKET)
        return _say(table, language).format(
            sig=sig, card=_card(loop.context.get("issues", ""), loop.context.get("title", ""),
                                language)) + documents_line(loop, language=language)
    if (loop.context or {}).get("defect"):
        return _say(_DELIVERED_DEFECT, language).format(sig=sig)
    about = f" (“{title.strip()}”)" if title.strip() else ""
    return (_named_as_filed(loop, corpus, language, _DELIVERED_FILED, _DELIVERED_REQ, sig=sig,
                            about=about)
            + documents_line(loop, language=language))


# ── reopening an acceptance settled by mistake (K2) ────────────────────────────────────────────

#: What reopening came to, said to whoever asked — the operator's command in English, the
#: person in their language.
_REOPENED = {
    "reopened": {
        "en": ("Reopened the acceptance of {what}: it had been closed as \"{was}\"; the "
               "question is asked again where it was asked."),
        "pt-BR": ("Reabri o aceite de {what}: tinha sido fechado como \"{was}\"; a pergunta é "
                  "feita de novo onde foi feita."),
    },
    "reopened_unasked": {
        "en": ("Reopened the acceptance of {what}: it had been closed as \"{was}\". The question "
               "could not be asked again just now; it stays open and will be chased."),
        "pt-BR": ("Reabri o aceite de {what}: tinha sido fechado como \"{was}\". Não consegui "
                  "perguntar de novo agora; ele continua aberto e será cobrado."),
    },
    "open": {
        "en": "Nothing to do: the acceptance of {what} is open, waiting for an answer.",
        "pt-BR": "Nada a fazer: o aceite de {what} está aberto, esperando resposta.",
    },
    "none": {
        "en": "There is no acceptance of {what} to reopen.",
        "pt-BR": "Não há aceite de {what} para reabrir.",
    },
    "release": {
        "en": ("The acceptance of {what} was a release: its verdict went through the card's door "
               "and is not reopened here."),
        "pt-BR": ("O aceite de {what} era de uma liberação: o veredito passou pela porta do cartão "
                  "e não é reaberto aqui."),
    },
    "unread": {
        "en": "The acceptances could not be read just now — nothing was reopened; try again.",
        "pt-BR": "Não consegui ler os aceites agora — nada foi reaberto; tente de novo.",
    },
    "unwritten": {
        "en": ("The acceptance of {what} could not be written just now — nothing was reopened "
               "and nothing was asked; try again."),
        "pt-BR": ("Não consegui gravar o aceite de {what} agora — nada foi reaberto e nada foi "
                  "perguntado; tente de novo."),
    },
    "not_yours": {
        "en": ("Only the person that question was asked of, or a product admin, reopens the "
               "acceptance of {what}: nothing was reopened."),
        "pt-BR": ("Só quem recebeu essa pergunta, ou um admin do produto, reabre o aceite de "
                  "{what}: nada foi reaberto."),
    },
}
_OUTCOME_WORDS = {
    "en": {"worked": "it worked", "did-not-work": "it did not work"},
    "pt-BR": {"worked": "funcionou", "did-not-work": "não funcionou"},
}
_REQUIREMENT_WORD = {"en": "requirement {n}", "pt-BR": "requisito {n}"}

#: The states `reopen_acceptance` answers with.
REOPENED, STILL_OPEN, NOTHING_TO_REOPEN, A_RELEASE, UNREAD, NOT_WRITTEN, NOT_YOURS = (
    "reopened", "open", "none", "release", "unread", "unwritten", "not_yours")


@dataclass(frozen=True)
class Reopened:
    """What reopening an acceptance came to: `state` (one of the five above), the subject, the
    sentence that says so, and — when it was reopened — the new loop and what it had said."""

    state: str
    subject: str
    said: str
    loop: Loop | None = None
    was: str = ""
    #: whether the question was asked again where it was asked (False: reopened, not asked)
    asked: bool = True


def acceptance_subject(named: str) -> str:
    """The loop subject a person or an operator names: "8", "REQ-0008", "requisito 8" → "8"; a
    release (`release-12`) or a handle (`defeito-3`) as it is."""
    raw = str(named or "").strip()
    found = requirements_named(raw)
    if len(found) == 1:
        return found.pop()
    return str(int(raw)) if raw.isdigit() else raw.lstrip("#")


def reopen_said(state: str, subject: str, *, language: str | None = "en", **fields: str) -> str:
    """The sentence `reopen_acceptance` answers with, for `state` (one of the five above)."""
    what = (_say(_REQUIREMENT_WORD, language).format(n=subject) if subject.isdigit()
            else ref_label(subject))
    return _say(_REOPENED[state], language).format(what=what, **fields)


def outcome_said(outcome: str, *, language: str | None = "en") -> str:
    """A closed acceptance's outcome, as a person reads it ("it worked")."""
    return _say(_OUTCOME_WORDS, language).get(str(outcome or ""), str(outcome or ""))


def reopen_acceptance(project, subject: str, *, by: str, why: str = "", conversation: str = "",
                      ask: bool = True, language: str | None = "en",
                      speaker: str | None = None, look: bool = False) -> Reopened:
    """REOPEN THE ACCEPTANCE OF `subject` THAT WAS SETTLED BY MISTAKE (K2) — a "yes" to another
    question read as "it worked". See `module.reopen_acceptance`, which does it: a new acceptance
    loop with the closed one's context and the close it undoes, asked again where it was asked;
    idempotent; a release refused. NEVER RAISES."""
    from beeverforge.product.module import reopen_acceptance as reopen

    return reopen(project, subject, by=by, why=why, conversation=conversation, ask=ask,
                  language=language, speaker=speaker, look=look)
