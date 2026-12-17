"""What happened to a card, from its record — complete and for all time (T5, ADR-0055).

SEEN ON A DEPLOYMENT: the board's Done column said "19/19" while far more cards had been delivered
(it showed the last fourteen days and counted what it showed), and the product owner role could
not say for sure what had happened to a card — it read the board, which is a view of a window.

THE CARD'S RECORD IS THE TRUTH (`record.History`): every transition, in order, with who, when,
why and its facts. `story` reads one card's record into the facts a person asks about — started,
stopped (why), merged (which pull request), deployed or not (which run, why it failed), delivered
(when, by whom), closed (by whom, why) — and `told` writes every card of a project's record as the
roles read it. PURE: handed histories, it reads nothing.

A FACT THE RECORD DOES NOT HOLD IS SAID AS NOT RECORDED, with where it would be: a card filed
before the record existed, or moved only on the vendor's own screen, has a shorter story, and the
roles say "not recorded" — never "I can't see it, please check".
"""

from __future__ import annotations

from dataclasses import dataclass, field

#: The record's events, as each fact reads them. THE START IS `picked_up`, written when a job begins
#: (`lifecycle/started.py`); the traces a run leaves stand for it only on a record that holds none —
#: one from before starts were written. Read beside it, a card refused before any lane had "started"
#: at its refusal, and one whose pull request opened minutes into its job at the pull request.
_START = "picked_up"
_A_RUNS_TRACE = frozenset({"pr_opened", "parked", "refused", "question_asked"})
_STOPPED = frozenset({"skipped", "stopped", "discarded", "refused"})
_CLOSED = frozenset({"closed", "withdrawn", "removed"})

#: How many cards `told` writes, newest moves first — and the line that says how to ask past it.
TOLD_AT_MOST = 400

#: EACH KIND OF FACT A STORY HOLDS, in the order of a card's life — the stable key a reader draws
#: by (`rows`), and the order two facts of one record row are told in.
KINDS = ("filed", "queued", "started", "stopped", "pull_request", "merged", "deploy",
         "delivered", "closed", "reopened")

#: THE WORDS FOR EACH KIND, one catalogue for every reader: `record.md` says them in English
#: (`told`), the panel's rows in the reader's language (`rows`); Portugal reads its own through the
#: product voice's rewrite.
LABELS = {
    "en": {"filed": "filed", "queued": "queued", "started": "started", "stopped": "stopped",
           "pull_request": "pull request", "merged": "merged", "deploy": "deploy",
           "delivered": "delivered", "closed": "closed", "reopened": "reopened",
           "not_recorded": "not recorded"},
    "pt-BR": {"filed": "registrado", "queued": "posto na fila", "started": "começou",
              "stopped": "parou", "pull_request": "pull request", "merged": "mergeado",
              "deploy": "deploy", "delivered": "entregue", "closed": "fechado",
              "reopened": "reaberto", "not_recorded": "não registrado"},
}


def labels(language: str | None = None) -> dict[str, str]:
    """`LABELS` for `language`, as the product voice picks a table."""
    from beeverforge.product.voice import _pick

    return _pick(LABELS, language)


@dataclass(frozen=True)
class Fact:
    """One fact of a card's story: when, by whom, and what it says (a reason, a link)."""

    at: str = ""
    by: str = ""
    said: str = ""
    link: str = ""
    #: The place, in the card's record, of the row it was read from (`rows` orders by it).
    place: int = -1

    def line(self) -> str:
        bits = [self.at[:16].replace("T", " ") if self.at else "", f"by {self.by}" if self.by
                else "", self.said, self.link]
        return " — ".join(b for b in bits if b)


@dataclass(frozen=True)
class Story:
    """A card's story. A field that is None is NOT RECORDED; `stopped` and `deploys` list every
    occurrence, oldest first."""

    card: str
    filed: Fact | None = None
    queued: Fact | None = None
    started: Fact | None = None
    stopped: tuple[Fact, ...] = ()
    pull_request: Fact | None = None
    merged: Fact | None = None
    deploys: tuple[Fact, ...] = ()
    delivered: Fact | None = None
    closed: Fact | None = None
    reopened: Fact | None = None
    last: Fact | None = None
    where: str = ""
    missing: tuple[str, ...] = field(default_factory=tuple)
    #: EACH PASS ON THE PULL REQUEST after it was opened, oldest first: who asked for it, what they
    #: asked, and what it changed or put back
    passes: tuple[Fact, ...] = ()

    def facts(self) -> dict:
        def one(f: Fact | None) -> dict | None:
            return None if f is None else {"at": f.at, "by": f.by, "said": f.said, "link": f.link}

        return {"card": self.card, "filed": one(self.filed), "queued": one(self.queued),
                "started": one(self.started), "stopped": [one(f) for f in self.stopped],
                "pull_request": one(self.pull_request), "merged": one(self.merged),
                "deploys": [one(f) for f in self.deploys], "delivered": one(self.delivered),
                "closed": one(self.closed), "reopened": one(self.reopened),
                "last": one(self.last), "where": self.where,
                "passes": [one(f) for f in self.passes]}


def _fact(row, said: str = "", link: str = "", *, place: int = -1) -> Fact:
    return Fact(at=str(getattr(row, "ts", "") or ""), by=str(getattr(row, "by", "") or ""),
                said=" ".join(str(said or "").split())[:400], link=str(link or ""), place=place)


def _repaired(facts) -> str:
    """WHAT THE WORKSPACE'S REPAIR DID, as the change's row recorded it (`handed_back.the_repair`):
    what failed, what it changed, which pull request — "" for a change that needed none."""
    repair = facts.get("setup_repair") if isinstance(facts.get("setup_repair"), dict) else {}
    return str(repair.get("said") or "")


def _the_pass(facts) -> str:
    """WHAT A PASS ON THE PULL REQUEST CHANGED, as its `adjusted` row recorded it
    (`activities.card_adjusted`): the files it changed, and the ones it put back as the base has
    them — "" for a row that recorded neither (one from before the record said it)."""
    changed = [str(p) for p in facts.get("changed") or () if p]
    restored = [str(p) for p in facts.get("restored") or () if p]
    if "changed" not in facts and "restored" not in facts:
        return ""
    said = []
    if restored:
        said.append("it put back " + ", ".join(f"`{p}`" for p in restored) + " as it was")
    rest = [p for p in changed if p not in restored]
    if rest:
        said.append("it changed " + ", ".join(f"`{p}`" for p in rest))
    return "; ".join(said) if said else "it changed no file"


def _why(row) -> str:
    from beeverforge.runtime.endings import ENDED

    facts = getattr(row, "facts", None) or {}
    ended = facts.get(ENDED) if isinstance(facts.get(ENDED), dict) else {}
    return str(ended.get("reason") or getattr(row, "why", "") or facts.get("note") or "")


def story(history, *, card: str) -> Story:
    """`card`'s story from its record `history` (`record.History`) — see the module."""
    rows = tuple(getattr(history, "rows", ()) or ())
    found: dict = {"stopped": [], "deploys": [], "passes": []}
    recorded = any(str(getattr(r, "event", "") or "") == _START for r in rows)
    for place, row in enumerate(rows):
        event = str(getattr(row, "event", "") or "")
        facts = getattr(row, "facts", None) or {}
        note = str(facts.get("note") or "")
        if event == "filed" and "filed" not in found:
            found["filed"] = _fact(row, place=place)
        elif event == "promoted":
            found["queued"] = _fact(row, place=place)
        if "started" not in found and (event == _START or (not recorded
                                                           and event in _A_RUNS_TRACE)):
            found["started"] = _fact(row, place=place)
        if event in _STOPPED:
            found["stopped"].append(_fact(row, _why(row) or event, place=place))
        if event == "pr_opened" and facts.get("pr_url"):
            found["pull_request"] = _fact(row, _repaired(facts), link=str(facts["pr_url"]),
                                          place=place)
        if event == "adjusted":
            found["passes"].append(_fact(row, " ".join(x for x in (
                f"pass {facts.get('pass_number')}" if facts.get("pass_number") else "pass",
                f"asked: {_cut(getattr(row, 'why', ''))}" if getattr(row, "why", "") else "",
                _the_pass(facts)) if x), link=str(facts.get("pr_url") or ""), place=place))
        if event == "merged":
            found["merged"] = _fact(row, " ".join(x for x in (note, _repaired(facts)) if x),
                                    link=str(facts.get("pr_url") or ""), place=place)
        # A WATCHED DEPLOY: its park after the merge, or the delivery its green (or a later green
        # run that contains the merge) made — with the run and why it failed when the row says
        if facts.get("deploy") or (event == "parked" and "merged" in found
                                   and str(facts.get("job_state") or "") == "on_hold"):
            deploy = facts.get("deploy") if isinstance(facts.get("deploy"), dict) else {}
            found["deploys"].append(_fact(
                row, " ".join(x for x in (str(deploy.get("status") or ("failed" if event ==
                                                                          "parked" else "")),
                                          str(deploy.get("stage") or ""), note,
                                          _the_deploys_line(deploy)) if x),
                link=str(deploy.get("run_url") or deploy.get("url") or ""), place=place))
        if event == "delivered":
            found["delivered"] = _fact(row, note, place=place)
        if event in _CLOSED:
            found["closed"] = _fact(row, getattr(row, "why", "") or event, place=place)
        if event == "reopened":
            found["reopened"] = _fact(row, place=place)
    last = rows[-1] if rows else None
    move = getattr(history, "latest_move", None)
    missing = tuple(name for name in ("filed", "started", "merged", "delivered")
                    if name not in found)
    return Story(card=str(card), filed=found.get("filed"), queued=found.get("queued"),
                 started=found.get("started"), stopped=tuple(found["stopped"]),
                 pull_request=found.get("pull_request"), merged=found.get("merged"),
                 deploys=tuple(found["deploys"]), delivered=found.get("delivered"),
                 closed=found.get("closed"), reopened=found.get("reopened"),
                 passes=tuple(found["passes"]),
                 last=None if last is None else _fact(last, str(getattr(last, "event", ""))),
                 where=str(getattr(move, "after", "") or ""), missing=missing)


def _the_deploys_line(deploy: dict) -> str:
    """The line of the failed deploy's log that says why, as its row on the card shows it: "" when
    the record kept none."""
    from beeverforge.runtime import failure_evidence

    line = failure_evidence.strongest(str(deploy.get("excerpt") or ""))
    return f"— {line[:200]}" if line else ""


def _cut(text: object) -> str:
    return " ".join(str(text or "").split())[:240]


def rows(told: Story, *, language: str | None = None) -> list[dict]:
    """`told` as rows a reader draws, OLDEST FIRST: `{at, kind, label, by, said, link}`, `kind`
    one of `KINDS`, `label` its words in `language` (`LABELS`), the rest as the fact says them and
    "" for none. A fact the record does not hold has no row (`missing` names it).

    THE ORDER IS THE RECORD'S. The record is written as things happen, so each fact keeps the place
    of the row it was read from, and two facts of one row (a pull request opened is the start too)
    follow the card's life (`KINDS`). A FACT WITH NO TIME keeps that place too: sorted by its time
    it would go to the top, before the card was even filed, which is not when it happened."""
    words = labels(language)
    found = [("filed", told.filed), ("queued", told.queued), ("started", told.started),
             *(("stopped", f) for f in told.stopped), ("pull_request", told.pull_request),
             ("merged", told.merged), *(("deploy", f) for f in told.deploys),
             ("delivered", told.delivered), ("closed", told.closed),
             ("reopened", told.reopened)]
    ordered = sorted(((fact.place, KINDS.index(kind), kind, fact) for kind, fact in found
                      if fact is not None), key=lambda item: (item[0], item[1]))
    return [{"at": fact.at, "kind": kind, "label": words[kind], "by": fact.by,
             "said": fact.said, "link": fact.link} for _place, _order, kind, fact in ordered]


def where_said(told: Story, *, language: str | None = None) -> str:
    """Where the card is now, in words — "not recorded" when its record holds no move."""
    from beeverforge.product.voice import card_where

    return (card_where(told.where, language=language) if told.where
            else labels(language)["not_recorded"])


def missing_said(told: Story, *, language: str | None = None) -> list[str]:
    """The words for what the record does not hold."""
    words = labels(language)
    return [words[name] for name in told.missing]


_NOT_RECORDED = LABELS["en"]["not_recorded"]


def _said(label: str, fact: Fact | None) -> str:
    return f"{label}: {fact.line() if fact is not None else _NOT_RECORDED}"


def told(histories: dict, *, project: str) -> str:
    """Every card of `project`'s record as the roles read it — one block per card, newest move
    first, at most `TOLD_AT_MOST`; what the record does not hold is said as not recorded."""
    def newest(item) -> str:
        rows = getattr(item[1], "rows", ()) or ()
        return str(getattr(rows[-1], "ts", "") or "") if rows else ""

    cards = sorted(histories.items(), key=newest, reverse=True)
    words = LABELS["en"]
    lines = [f"# What happened to every card of {project}, from its record", "",
             "The card's lifecycle record is the truth of what happened, complete and for all "
             "time: answer \"was #N delivered?\", \"why did #N stop?\", \"which pull request?\" "
             "from here, with the dates and links below — never from the board, which shows a "
             "window. A fact marked \"not recorded\" is not in the record (the card was moved "
             "before the record existed, or on the tracker's own screen): say it is not "
             "recorded and that the card's history on the tracker is where it would be — never "
             "\"I can't see it, please check\".", ""]
    for card, history in cards[:TOLD_AT_MOST]:
        told_card = story(history, card=card)
        lines += [f"## #{str(card).lstrip('#')} — now {told_card.where or _NOT_RECORDED}",
                  "- " + _said(words["filed"], told_card.filed),
                  "- " + _said(words["queued"], told_card.queued),
                  "- " + _said(words["started"], told_card.started)]
        lines += [f"- {words['stopped']}: {f.line()}" for f in told_card.stopped]
        lines += ["- " + _said(words["pull_request"], told_card.pull_request)]
        lines += [f"- pass: {f.line()}" for f in told_card.passes]
        lines += ["- " + _said(words["merged"], told_card.merged)]
        lines += [f"- {words['deploy']}: {f.line()}" for f in told_card.deploys]
        why = deploy_why(history)
        if why:
            lines.append(f"- why the deploy did not go green: {why}")
        lines += ["- " + _said(words["delivered"], told_card.delivered)]
        if told_card.closed is not None:
            lines.append("- " + _said(words["closed"], told_card.closed))
        if told_card.reopened is not None:
            lines.append("- " + _said(words["reopened"], told_card.reopened))
        lines.append("")
    if len(cards) > TOLD_AT_MOST:
        lines.append(f"{len(cards) - TOLD_AT_MOST} older card(s) are in the record and not "
                     f"listed here; their story is read by number (`product_card_story`).")
    return "\n".join(lines) + "\n"


def deploy_why(history, *, language: str | None = None) -> str:
    """WHY THE CARD'S DEPLOY DID NOT GO GREEN, as the factory read it: the stage, the line of the
    log and what a person has to do (`failure_evidence`). "" when the record holds none. What the
    roles are handed BEFORE they write, so none says it cannot see the cause."""
    from beeverforge.lifecycle import reading
    from beeverforge.runtime import failure_evidence

    return failure_evidence.of_deploy(reading.deploy_evidence(history)).said(language=language)


def delivered(histories: dict) -> list[tuple[str, str]]:
    """`(card, when)` of every card the record holds as DELIVERED now — its latest move a
    delivery, or a close as delivered, never reopened since — newest first."""
    out: list[tuple[str, str]] = []
    for card, history in histories.items():
        move = getattr(history, "latest_move", None)
        if move is None:
            continue
        if str(getattr(move, "event", "") or "") == "delivered" \
                or str(getattr(move, "after", "") or "") == "delivered":
            out.append((str(card), str(getattr(move, "ts", "") or "")))
    return sorted(out, key=lambda item: item[1], reverse=True)


#: How many lines the account of one card holds at most: the newest, the rest counted.
ACCOUNT_AT_MOST = 40

#: What each event of a card's record says in the account (`account`); one not here is not in it.
_ACCOUNT = {"filed": "filed", "promoted": "put in the queue",
            "picked_up": "the factory started it",
            "pr_opened": "pull request opened", "parked": "stopped", "resumed": "resumed",
            "accepted": "accepted by the person who tried it", "merged": "merged",
            "staged": "staged", "released": "put in production", "delivered": "delivered",
            "discarded": "stopped and put back in the backlog", "skipped": "given up",
            "stopped": "stopped", "refused": "refused", "closed": "closed",
            "withdrawn": "withdrawn", "removed": "removed", "reopened": "reopened",
            "question_asked": "a question was asked", "question_answered": "the question was "
                                                                            "answered"}


def account(history, *, card: str) -> str:
    """WHAT HAPPENED ON ONE CARD, IN ORDER, FROM ITS RECORD, as the product owner retells it: one
    line for each event — the workspace's repair beside the pull request it is part of, each pass on
    it with who asked and what it changed or put back, the review's word, the merge, the deploy, the
    delivery. DETERMINISTIC: a fact the record does not hold is not said, and one it could not say
    (a pass from before the record kept what it changed) is said as not recorded. "" for a card
    with no record."""
    rows_ = tuple(getattr(history, "rows", ()) or ())
    lines = []
    merged: dict[str, int] = {}
    for row in rows_:
        event = str(getattr(row, "event", "") or "")
        facts = getattr(row, "facts", None) or {}
        what = _ACCOUNT.get(event)
        if event == "merged":
            # THE SAME MERGE IS TOLD ONCE (the record holds it twice: the settle and the note)
            if _the_same_merge(row, merged) is not None:
                continue
            for mark in _merge_marks(row):
                merged[mark] = len(lines)
        if event == "adjusted":
            what = " ".join(x for x in (
                f"pass {facts.get('pass_number')} on the pull request"
                if facts.get("pass_number") else "a pass on the pull request",
                f"asked: {_cut(getattr(row, 'why', ''))}." if getattr(row, "why", "") else "",
                (_the_pass(facts) or "what it changed was not recorded") + ".") if x)
        if what is None and not facts.get("deploy"):
            continue
        extra = []
        if event == "pr_opened":
            extra += [_repaired(facts), f"The review's word then: "
                      f"{verdict_said(facts['review'], 'en')}." if facts.get("review") else ""]
        why = _why(row) if event in _STOPPED | {"parked"} else ""
        deploy = facts.get("deploy") if isinstance(facts.get("deploy"), dict) else {}
        if deploy:
            what = what or "deploy " + " ".join(
                x for x in (str(deploy.get("status") or ""), str(deploy.get("stage") or "")) if x)
            what = " ".join(x for x in (what, _the_deploys_line(deploy)) if x)
        link = str(facts.get("pr_url") or deploy.get("run_url") or deploy.get("url") or "")
        when = str(getattr(row, "ts", "") or "")[:16].replace("T", " ")
        by = str(getattr(row, "by", "") or "")
        lines.append("- " + " — ".join(x for x in (
            when, f"by {by}" if by and event != "adjusted" else "", what, why,
            " ".join(x for x in extra if x), link) if x)
            + (f" (asked by {by})" if event == "adjusted" and by else ""))
    if not lines:
        return ""
    cut = len(lines) - ACCOUNT_AT_MOST
    head = [f"{cut} earlier event(s) of the record are not listed here."] if cut > 0 else []
    return "\n".join([f"# What happened on #{str(card).lstrip('#')}, from its record, in order", "",
                      "Retell THIS, in the person's language, and nothing that is not here: it is "
                      "the card's record, complete. A setup repair is part of the pull request; a "
                      "pass that put a file back undid what the repair or an earlier pass "
                      "changed.", "", *head, *lines[-ACCOUNT_AT_MOST:]])


# ── THE ACCOUNT'S KEY LINES, said by the platform under the reply ──────────────────────────────

#: THE SENTENCES THE PLATFORM SAYS OF A CARD'S MOVES, one catalogue for the language a person
#: asks in. File names and commands are the record's own and are not translated.
_KEY = {
    "en": {
        "head": "What the record says happened on #{card}:",
        "repair": "The workspace could not be prepared: {command} failed (exit {code}); the "
                  "repair changed {files}.",
        "repair.none": "no file git could name",
        "pass": "Pass {n}, asked by {by}: {what}.",
        "pass.unnumbered": "A pass, asked by {by}: {what}.",
        "put_back": "it put back {files} as it was",
        "changed": "it changed {files}",
        "no_file": "it changed no file",
        "not_recorded": "what it changed was not recorded",
        "review": "The review's word: {word}.",
        "merged": "Merged.",
        "merged.by": "Merged by {by}, by hand.",
        "deploy": "Deploy: {state}.",
        "deploy.at": " at {stage}",
        "deploy.status.success": "succeeded",
        "deploy.status.failure": "failed",
        "deploy.status.timeout": "was not seen to finish",
        "deploy.status.pending": "is still running",
        "deploy.status.": "has no result recorded",
        "deploy.why": "Why the deploy failed: {line}. {do}",
    },
    "pt-BR": {
        "head": "O que o registro diz que aconteceu no #{card}:",
        "repair": "O workspace não pôde ser preparado: {command} falhou (saída {code}); o reparo "
                  "alterou {files}.",
        "repair.none": "nenhum arquivo que o git soubesse nomear",
        "pass": "Passada {n}, pedida por {by}: {what}.",
        "pass.unnumbered": "Uma passada, pedida por {by}: {what}.",
        "put_back": "ela devolveu {files} como estava",
        "changed": "ela alterou {files}",
        "no_file": "ela não alterou nenhum arquivo",
        "not_recorded": "o que ela alterou não foi registrado",
        "review": "O parecer da revisão: {word}.",
        "merged": "A mudança foi integrada.",
        "merged.by": "A mudança foi integrada por {by}, à mão.",
        "deploy": "Deploy: {state}.",
        "deploy.at": " em {stage}",
        "deploy.status.success": "deu certo",
        "deploy.status.failure": "falhou",
        "deploy.status.timeout": "não foi visto terminar",
        "deploy.status.pending": "ainda está rodando",
        "deploy.status.": "não tem resultado registrado",
        "deploy.why": "Por que o deploy falhou: {line}. {do}",
    },
}


#: THE REVIEW'S WORD AS A PERSON READS IT, by the verdict's own stance (`review.verdict`): the
#: record holds the stance's name, which is the platform's and never a sentence of anybody's.
_VERDICT_WORDS = {
    "en": {"approved": "approved", "flagged": "approved, with points for a person to check",
           "rejected": "rejected", "unread": "not read", "not_verified": "could not be verified",
           "": "not recorded"},
    "pt-BR": {"approved": "aprovado", "flagged": "aprovado, com pontos para uma pessoa conferir",
              "rejected": "reprovado", "unread": "não lido", "not_verified": "não foi possível "
              "verificar", "": "não registrado"},
}


def _merge_marks(row) -> set[str]:
    """What says two `merged` rows are one event: the same commit, or the same minute."""
    facts = getattr(row, "facts", None) or {}
    return {m for m in (str(facts.get("sha") or ""), str(getattr(row, "ts", "") or "")[:16]) if m}


def _the_same_merge(row, seen: dict[str, int]):
    """The place of the line already said for the merge `row` repeats, or None."""
    return next((seen[m] for m in _merge_marks(row) if m in seen), None)


def merged_by_name(facts) -> str:
    """WHO MERGED, as a person reads them: the display name of the account a merge by hand
    recorded (`identity.people.as_people`), the login as it is when nobody named it, "" when no
    person merged it. THE ONE COMPOSITION of the name, for the Tech Lead's line and the product
    owner's."""
    from beeverforge.identity.people import as_people

    names = as_people([str((facts or {}).get("merged_by") or "")])
    return names[0] if names else ""


def who_merged(history) -> str:
    """The person who merged the card's pull request by hand, from its record — the latest merge
    row that names one — or "" when none does or the record holds no merge."""
    for row in reversed(tuple(getattr(history, "rows", ()) or ())):
        if str(getattr(row, "event", "") or "") == "merged":
            who = merged_by_name(getattr(row, "facts", None))
            if who:
                return who
    return ""


def verdict_said(word, language: str | None = None) -> str:
    """The review's word in the person's language: a stance of the platform said from the voice's
    catalogue, never the stance's own spelling. A word the catalogue does not know is said as not
    recorded rather than as an internal value."""
    from beeverforge.product.voice import _pick

    said = _pick(_VERDICT_WORDS, language)
    return said.get(str(word or "").strip().lower(), said[""])


def deploy_line(deploy: dict, language: str | None = None) -> str:
    """The platform's line about a deploy, in the person's language: the run's outcome as a word
    of the catalogue (never the pipeline's own `failure`), and where it stopped, once."""
    from beeverforge.product.voice import _pick
    from beeverforge.runtime import failure_evidence

    words = _pick(_KEY, language)
    status = str(deploy.get("status") or "").strip().lower()
    word = words.get(f"deploy.status.{status}") or words["deploy.status."]
    stage = failure_evidence.of_deploy(deploy).what
    return words["deploy"].format(state=word + (words["deploy.at"].format(stage=stage)
                                                if stage else ""))


def merge_line(line: str, language: str | None = None) -> bool:
    """Whether `line` (one of `key_lines`, with or without its bullet) is the platform's line of a
    merge: what its reply must not say a second time."""
    from beeverforge.product.voice import _pick

    words = _pick(_KEY, language)
    text = str(line or "").removeprefix("- ")
    return text == words["merged"] or text.startswith(words["merged.by"].split("{by}")[0])


def key_lines(history, *, card: str, language: str | None = None) -> list[str]:
    """THE KEY LINES OF WHAT HAPPENED ON A CARD, in the person's language, from its record alone:
    the workspace's repair (the command, that it failed, the files it changed), each pass (who
    asked, the files it changed or put back), the review's word, the merge and the deploy. `[]` for
    a card with none of it. PURE, and short: one line each, the first of a repair said once."""
    from beeverforge.product.voice import _pick
    from beeverforge.runtime import failure_evidence

    said = _pick(_KEY, language)
    lines: list[str] = []

    def files(paths) -> str:
        return ", ".join(f"`{p}`" for p in paths)

    merged: dict[str, int] = {}
    for row in tuple(getattr(history, "rows", ()) or ()):
        event = str(getattr(row, "event", "") or "")
        facts = getattr(row, "facts", None) or {}
        by = str(getattr(row, "by", "") or "")
        repair = facts.get("setup_repair") if isinstance(facts.get("setup_repair"), dict) else {}
        if repair:
            line = said["repair"].format(
                command=f"`{repair.get('command', '')}`", code=repair.get("exit_code", ""),
                files=files(repair.get("changed") or ()) or said["repair.none"])
            if line not in lines:
                lines.append(line)
        if event == "adjusted":
            changed = [str(p) for p in facts.get("changed") or () if p]
            restored = [str(p) for p in facts.get("restored") or () if p]
            if "changed" not in facts and "restored" not in facts:
                what = said["not_recorded"]
            else:
                rest = [p for p in changed if p not in restored]
                what = "; ".join(x for x in (
                    said["put_back"].format(files=files(restored)) if restored else "",
                    said["changed"].format(files=files(rest)) if rest else "") if x) \
                    or said["no_file"]
            number = facts.get("pass_number")
            lines.append(said["pass" if number else "pass.unnumbered"].format(
                n=number, by=by or "?", what=what))
        elif event == "pr_opened" and facts.get("review"):
            lines.append(said["review"].format(word=verdict_said(facts["review"], language)))
        elif event == "merged":
            who = merged_by_name(facts)
            line = said["merged.by"].format(by=who) if who else said["merged"]
            # ONE EVENT IS SAID ONCE: the record holds the merge twice (the door's settle and the
            # note), the same commit or the same minute; the one that names who merged wins
            same = _the_same_merge(row, merged)
            if same is not None:
                if who:
                    lines[same] = line
            else:
                for mark in _merge_marks(row):
                    merged[mark] = len(lines)
                lines.append(line)
        deploy = facts.get("deploy") if isinstance(facts.get("deploy"), dict) else {}
        if deploy:
            lines.append(deploy_line(deploy, language))
            # WHY IT FAILED, when the record holds what the factory read: the line and what a
            # person has to do. WHERE it stopped is the deploy line's, said once: this one gives
            # the reason
            evidence = failure_evidence.of_deploy(deploy)
            if evidence.line:
                lines.append(said["deploy.why"].format(
                    line=evidence.line.rstrip("."),
                    do=failure_evidence.what_to_do(evidence.whose, language=language)).strip())
    return [said["head"].format(card=str(card).lstrip("#")), *(f"- {x}" for x in lines)] \
        if lines else []
