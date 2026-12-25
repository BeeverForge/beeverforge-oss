"""WHAT FOLLOWS THE TECH LEAD'S WORK ON A REQUIREMENT, said by the product role (ADR-0061).

THE QUEUE, ON THE YES ALREADY GIVEN, which said whether it is also built (`build`): the cards this
breakdown wrote new go in it (`queueing.put_in_queue`, with its start check), and no other.

WHAT THE PERSON READS WHEN IT IS READY is one message of the product role, handed the facts and its
reading tools alone (`news.py`), with the decision only they can take in it.

WHEN IT FAILS, the Tech Lead's session and whoever asked are told, and preparing it again is
one word."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from beeverforge.roles.door_says import say

log = logging.getLogger("beeverforge.roles")


@dataclass(frozen=True)
class Queued:
    """The cards a breakdown wrote that are in the queue now, the ones that wait, and why not."""

    refs: tuple[str, ...] = ()
    waiting: tuple[str, ...] = ()
    error: str = ""
    #: the requirement stopped standing before the queue (`standing`): nothing was queued, and
    #: `taken` are the cards that were taken out
    gone: str = ""
    taken: tuple[str, ...] = ()


def _fresh(results) -> list[str]:
    """The cards of `results` that were WRITTEN by this work, not found on the board: the ones the
    yes that asked for it has built, and no other."""
    return [str(r.ref).lstrip("#") for r in results or ()
            if getattr(r, "ok", False) and getattr(r, "ref", "")
            and not getattr(r, "existed", False) and not getattr(r, "routed", None)]


def _ledger(project, key: str):
    from beeverforge.roles import places

    return places.shelf(project) / "prepared" / f"{key}.json"


def standing(module, number: int, terms: str = "") -> str:
    """Whether requirement `number` still stands as the work was begun on: "" when it does,
    else "withdrawn", "replaced" or "changed" (its terms are no longer the ones read, `terms`).
    WHAT CANNOT BE READ stands: nothing is undone on a guess."""
    from beeverforge.product.authoring import terms_digest

    try:
        known = module.context(refresh=True)
        one = known.corpus.by_number(int(number)) if known.available else None
        if not known.available:
            return ""
    except Exception:  # noqa: BLE001 — not read is not "gone"
        log.warning("BEEVERFORGE_ROLE_STANDING_UNREAD project=%s req=%s", getattr(
            getattr(module, "project", None), "name", "?"), number, exc_info=True)
        return ""
    if one is None:
        return "withdrawn"
    if one.superseded_by is not None:
        return "replaced"
    if not one.is_promise:
        return "withdrawn"
    return "changed" if terms and terms_digest(one.body) != terms else ""


def terms_of(module, number: int) -> str:
    """The terms of requirement `number` as they are now, as one token, "" when unread."""
    from beeverforge.product.authoring import terms_digest

    try:
        one = module.context().corpus.by_number(int(number))
        return terms_digest(one.body) if one is not None else ""
    except Exception:  # noqa: BLE001 — "" means unread: every check then goes by the status alone
        log.warning("BEEVERFORGE_ROLE_TERMS_UNREAD req=%s", number, exc_info=True)
        return ""


def take_back(project, refs, *, by: str, why: str) -> list[str]:
    """The cards of `refs` that nobody took up, taken off the board (and so out of the queue);
    the ones taken. NEVER RAISES: one that cannot be taken stays, and the log says so."""
    from beeverforge.product import engine
    from beeverforge.product.module import ProductModule

    module, taken = ProductModule(project, via="api"), []
    try:
        for ref in dict.fromkeys(str(r).lstrip("#") for r in refs or ()):
            try:
                found = next((t for t in module._read_board(whole=True)[0]
                              if str(t.number) == ref), None)
                if found is None or found.state != "open" or module._taken_up(
                        ref, str(found.column or "").strip(), language="en") is not None:
                    continue
                if module.withdraw_card(ref, actor=by, reason=why, remove=True).ok:
                    taken.append(ref)
            except Exception:  # noqa: BLE001 — the others are still taken
                log.error("BEEVERFORGE_ROLE_CARD_NOT_TAKEN_BACK project=%s card=%s",
                          getattr(project, "name", "?"), ref, exc_info=True)
    finally:
        engine.release(module)
    return taken


def as_a_fact(project, *, conversation: str, event_id: str, text: str, language) -> str:
    """What happened, as a fact for the product role: it tells it or says nothing (0068)."""
    from beeverforge.roles import news

    return news.write(project, conversation=conversation, event_id=event_id, facts=news.Facts(
        asked=str(text), kind="event", language=str(language or ""))) if str(text).strip() else ""


def no_longer_stands(project, number: int, why: str, *, title: str, taken, language) -> str:
    """One sentence for the person: the requirement stopped standing, nothing of it is built."""
    return say(f"stands.{why}", language, n=int(number), title=title,
               taken=say("stands.taken", language) if taken else "").replace(" “”", "")


def gone_row(project, number: int, why: str, *, title: str, taken, language):
    """The result a breakdown answers with when its requirement stopped standing."""
    from beeverforge.product.authoring import NOT_VALID, WriteResult

    return WriteResult(ok=False, refusal=NOT_VALID, no_longer_stands=True,
                       detail=no_longer_stands(project, number, why, title=title, taken=taken,
                                               language=language))


def written_of(project, key: str) -> list[str]:
    """The cards kept as written by the work `key` (`keep_written`)."""
    import json

    try:
        path = _ledger(project, key)
        return [str(r) for r in json.loads(path.read_text(encoding="utf-8"))] if (
            key and path.is_file()) else []
    except (OSError, ValueError):
        return []


def keep_rows(project, key: str, rows) -> None:
    """WHAT THE WORK CAME TO, whole, kept by its own record: a round run again after the turn was
    over (the queue, the news) finds it and writes nothing, whatever the titles say now. NEVER
    RAISES: the cards stand."""
    import json
    from dataclasses import asdict

    if not key:
        return
    try:
        path = _ledger(project, key).with_suffix(".rows.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps([asdict(r) for r in rows], ensure_ascii=False),
                        encoding="utf-8")
    except (OSError, ValueError, TypeError):
        log.error("BEEVERFORGE_ROLE_ROWS_NOT_KEPT project=%s key=%s",
                  getattr(project, "name", "?"), key, exc_info=True)


def forget_rows(project, key: str) -> None:
    """The record of what the work came to, once it is all done and told: it only stands for the
    stretch where a worker may be lost after the turn."""
    if not key:
        return
    try:
        _ledger(project, key).with_suffix(".rows.json").unlink(missing_ok=True)
    except OSError:
        log.warning("BEEVERFORGE_ROLE_ROWS_NOT_FORGOTTEN project=%s key=%s",
                    getattr(project, "name", "?"), key)


def rows_kept(project, key: str):
    """What the work `key` came to, as it was kept (`keep_rows`); None when it did not end."""
    import json

    from beeverforge.product.authoring import WriteResult

    if not key:
        return None
    try:
        path = _ledger(project, key).with_suffix(".rows.json")
        return [WriteResult(**r) for r in json.loads(path.read_text(encoding="utf-8"))] if (
            path.is_file()) else None
    except (OSError, ValueError, TypeError):
        return None


def keep_written(project, key: str, results, *, terms: str = "") -> None:
    """The cards this work WROTE, kept on the shelf before anything is done with them. A round run
    again after a lost worker finds them there: what it finds on the board is no longer new to it,
    and the queue is owed them all the same. NEVER RAISES: the cards stand."""
    import json

    if not key:
        return
    path = _ledger(project, key)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        had = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []
        path.write_text(json.dumps(list(dict.fromkeys([*had, *_fresh(results)]))),
                        encoding="utf-8")
        if terms:
            path.with_suffix(".terms").write_text(terms, encoding="utf-8")
    except (OSError, ValueError):
        log.error("BEEVERFORGE_ROLE_WRITTEN_NOT_KEPT project=%s key=%s",
                  getattr(project, "name", "?"), key, exc_info=True)


def queue(project, results, *, user: str, language, key: str = "", number: int = 0) -> Queued:
    """The cards this work WROTE (never one that was there before it, and `key` names the work, so
    that a round run again knows the ones its first run wrote), in the queue, in the order they were
    written. A card already there is moved by nothing. NEVER RAISES: the cards are on the board,
    and a queue that could not be asked is said (`Queued.error`)."""
    import json

    from beeverforge.product import queueing

    try:
        path = _ledger(project, key) if key else None
        before = json.loads(path.read_text(encoding="utf-8")) if path and path.is_file() else []
    except (OSError, ValueError):
        before = []
    refs = list(dict.fromkeys([*before, *_fresh(results)]))
    if not refs:
        return Queued()
    if number and (gone := _stands_no_more(project, number, key)):
        # READ AGAIN RIGHT BEFORE THE QUEUE: what was written for a requirement that is gone is
        # never queued, and what is in the queue already comes out
        return Queued(gone=gone, taken=tuple(take_back(
            project, refs, by=user, why="its requirement stopped standing while it was written")))
    try:
        done = queueing.put_in_queue(project, refs, place=queueing.ADD, anchor="", by=user,
                                     language=language)
    except Exception as exc:  # noqa: BLE001 — the cards stand; what could not be queued is said
        log.error("BEEVERFORGE_ROLE_BREAKDOWN_NOT_QUEUED project=%s: %s",
                  getattr(project, "name", "?"), str(exc)[:300], exc_info=True)
        return Queued(error=str(exc)[:200])
    return Queued(refs=tuple(str(c.ref).lstrip("#") for c in done if c.queued),
                  waiting=tuple(str(c.ref).lstrip("#") for c in done if not c.queued))


def _stands_no_more(project, number: int, key: str) -> str:
    from beeverforge.product import engine
    from beeverforge.product.module import ProductModule

    module = ProductModule(project, via="api")
    try:
        terms = ""
        try:
            terms = _ledger(project, key).with_suffix(".terms").read_text(encoding="utf-8")
        except OSError:
            pass
        return standing(module, number, terms)
    finally:
        engine.release(module)


def steps_of(results) -> list:
    """The cards of a breakdown that are work to do: what was written or found, in order."""
    return [r for r in results or () if getattr(r, "ok", False) and getattr(r, "ref", "")
            and not getattr(r, "routed", None)]


def did_not_finish(results) -> bool:
    """Whether a breakdown that wrote nothing failed, and was not refused: a refusal (nothing to
    build, no code yet, not agreed) says why in the words it always had, and a turn that ended
    with no card and no part said of is a failure, which somebody has."""
    return bool(results) and not any(
        getattr(r, "nothing_to_build", False) or getattr(r, "waits_for_code", False)
        or getattr(r, "refusal", "") or getattr(r, "ok", False) or getattr(r, "front", "")
        for r in results)


def reasons_of(results) -> list[str]:
    """Why the Tech Lead wrote no card, as it said: each once, in the order given. A part with a
    question is the question's, not this."""
    seen: list[str] = []
    for r in results or ():
        why = " ".join(str(getattr(r, "because", "") or "").split()).rstrip(".")
        if why and not getattr(r, "ok", False) and not getattr(r, "question", "") \
                and why not in seen:
            seen.append(why)
    return seen


def reasons_fact(results) -> str:
    """The fact handed to the product role when the Tech Lead wrote no card, and why."""
    return ("The Tech Lead looked at what they handed over and wrote no card. Its reasons: "
            + "; ".join(reasons_of(results)) + ". Nothing is needed from the person for this.")


def left_of(results) -> int:
    """How many parts were left out with no question to put: they stay listed on the requirement."""
    return sum(1 for r in results or () if not getattr(r, "ok", False)
               and getattr(r, "front", "") and not getattr(r, "question", ""))


def questions_of(results) -> list[tuple[str, str]]:
    """What only the person can decide, `(the question, the answer the Tech Lead would pick)`,
    each once, in the order they were found."""
    seen: dict[str, str] = {}
    for r in results or ():
        question = " ".join(str(getattr(r, "question", "") or "").split())
        if question and not getattr(r, "ok", False):
            seen.setdefault(question, " ".join(str(getattr(r, "proposed", "") or "").split()))
    return list(seen.items())


def in_the_queue(project, results) -> list[str]:
    """The cards of `results` that are in the queue now, where they were: a card corrected there
    goes on in its place. NEVER RAISES: a board that cannot be read says none."""
    from beeverforge.product import engine, queueing
    from beeverforge.product.module import ProductModule

    module = ProductModule(project, via="api")
    try:
        return [str(r.ref).lstrip("#") for r in steps_of(results)
                if queueing._is_queued(module, str(r.ref).lstrip("#"))]
    except Exception:  # noqa: BLE001 — not read says none
        log.warning("BEEVERFORGE_ROLE_QUEUE_UNREAD project=%s", getattr(project, "name", "?"),
                    exc_info=True)
        return []
    finally:
        engine.release(module)


def facts_of(project, *, title: str, results, queued: Queued, build: bool, language: str,
             about: str = "", goes_on: bool = False, handed: bool = False, its=()) -> object:
    """What the product role is handed to tell the person the work is ready (`news.Facts`). `its`:
    the cards it is about, there before: where they stand is told when it wrote none."""
    from beeverforge.roles import news

    steps = steps_of(results)
    return news.Facts(
        asked=about or title, cards=[str(getattr(r, "front", "") or getattr(r, "ref", ""))
                                     for r in steps],
        needs=_started_fact(queued, build, len(steps), goes_on,
                            where_they_stand(project, [getattr(r, "ref", "") for r in steps]
                                             or its)) + (
            "" if not left_of(results) else
            # A HAND-OVER LISTS NOTHING: what the Tech Lead left out, it said why
            f". It wrote no card for part of it and said why: {'; '.join(reasons_of(results))}. "
            f"Say that, and that nothing is needed from them" if handed else
            f". {left_of(results)} part(s) of it could not be written now and stay listed on the "
            f"requirement: say that, and that preparing the work again is one word"),
        language=language or "",
        kind="prepared", questions=[f"{q} — the answer to pick: {p}" if p else q
                                    for q, p in questions_of(results)])


def _started_fact(queued: Queued, build: bool, steps: int, goes_on: bool = False,
                  now: str = "") -> str:
    """What was queued and where the cards stand, for the role: never that anything starts. NOR
    THAT A CARD IS OUT OF THE QUEUE because this wrote none: one that was in it is in it still."""
    if not steps:
        said = ("nothing was written for this yet, and nothing went into the queue or out of it"
                + ("" if now else ": whether a card of it is in it already was not read"))
    elif queued.error:
        said = "they are on the board and were NOT put in the queue: the queue could not be asked"
    elif queued.refs:
        said = (f"{len(queued.refs)} of the {steps} were put in the queue; {len(queued.waiting)} "
                "wait for something and the person is not asked for it here"
                if queued.waiting else "they were put in the queue, as the person said")
    elif goes_on:
        said = "a card of it is in the queue already, and goes on there in its place"
    else:
        said = ("what was written goes in the queue when they say so" if not build else
                "nothing was put in the queue: what was written is not ready for it yet")
    return f"{said}. {now}".strip()


def where_they_stand(project, refs) -> str:
    """Where the cards are now, read from the board, the jobs and the project; "" when unread."""
    from beeverforge.product import engine, queueing
    from beeverforge.product.module import ProductModule

    wanted = [str(r).lstrip("#") for r in refs or () if str(r).strip()]
    module = ProductModule(project, via="api") if wanted else None
    try:
        rows, error = module._read_board(fresh=True, whole=True) if module else ([], "none")
        if error:
            return ""
        queued = queueing.places_told(project)
        by_ref, running = {str(t.number): t for t in rows}, _running(project)
        lines = []
        for ref in wanted:
            card = by_ref.get(ref)
            lines.append(
                f"#{ref} is not on the board" if card is None else
                f"#{ref} is closed" if str(card.state or "") == "closed" else
                f"#{ref} is being built ({running[ref]})" if ref in running else
                f"#{ref} is in the queue, {queued[ref]}" if ref in queued else
                f"#{ref} is in {card.column or 'the backlog'}, not in the queue")
        return ("Where they stand now, read from the board and the project this moment: "
                + "; ".join(lines) + ". " + _pickup_fact(project))
    except Exception:  # noqa: BLE001 — not read says nothing, never a guess
        log.warning("BEEVERFORGE_ROLE_STATE_UNREAD project=%s", getattr(project, "name", "?"),
                    exc_info=True)
        return ""
    finally:
        if module is not None:
            engine.release(module)


def _running(project) -> dict[str, str]:
    from beeverforge.techlead.conversation import gather_jobs

    return {str(j.get("issue")): f"a job runs on it, {j.get('state') or 'running'}"
            for j in gather_jobs(project) if j.get("status") == "running"
            and not (j.get("action") or {})}


def _pickup_fact(project) -> str:
    """Whether the factory takes cards from the queue now, said as it is."""
    from beeverforge.roles import pickup_held

    held = pickup_held.of(project)
    return ("No hold on pickup was found; what stands in the queue has not begun yet." if held is
            None else f"PICKUP IS HELD: {held.cause}. Nothing in the queue is being built: never "
            "say that anything starts by itself.")


def failed_sentence(project, *, title: str, language, who_has_it: bool,
                    handed: bool = False) -> str:
    """What the person is told when the work did not finish: what stays, that the tech lead looks at
    why when it does, and the one word that starts it again. NEVER THAT SOMEBODY ELSE HAS IT: their
    word is what starts it."""
    who = " " + say("prepared.told", language) if who_has_it else ""
    return say("handed.failed" if handed else "prepared.failed", language, title=title, who=who)


def tell_the_tech_lead(project, *, what: str, conversation: str, language, who: str) -> bool:
    """The Tech Lead's session, told that work did not finish; whether it was. WHERE NO SESSION
    LOOKS, THE LOG HOLDS IT AND NOBODY IS SENT ANYTHING (#1275): the product role has no road to the
    people who run the factory, and the person hears what starts the work again. RAISED AS THE
    FACTORY'S OWN (`notice.FACTORY`), so what the session leaves of it goes back to who asked and
    never to the operators' inbox (`notice.to_people`)."""
    from beeverforge.ops import notice

    log.error("BEEVERFORGE_ROLE_WORK_DID_NOT_FINISH project=%s conversation=%s: %s",
              getattr(project, "name", "?"), conversation or "-", what)
    if not notice.a_session_looks(project):
        return False
    try:
        kept = notice.notify(project, seen=what, conversation=conversation, by=notice.FACTORY,
                             language=language, who=who, kind="technical")
        # one that could not be kept for the session is not said to be with it
        return any(one["id"] == kept.id for one in notice.for_the_tech_lead(project))
    except Exception:  # noqa: BLE001 — the log holds it, and the person hears it failed
        log.error("BEEVERFORGE_ROLE_WORK_NOT_REPORTED project=%s", getattr(project, "name", "?"),
                  exc_info=True)
        return False


def never_began(project, row: dict) -> None:
    """The work of a row (`outbox`) that could not be started twice: the tech lead looks at why, and
    THE PERSON WHO ASKED HEARS IT, for only their word starts it again. NEVER RAISES."""
    from beeverforge.product.door import announce
    from beeverforge.runtime.temporal.standing import from_a_thread

    where, language = row.get("conversation", ""), row.get("language") or None
    told = tell_the_tech_lead(
        project, what=f"what the product role asked of the Tech Lead ({row['kind']}) never "
                      f"started: the second try failed",
        conversation=where, language=language, who=row.get("actor", ""))
    if not where:
        return
    number = int(row.get("number") or 0)
    text = failed_sentence(project, title=f"REQ-{number:04d}", language=language, who_has_it=told,
                           handed=not number)
    try:
        from_a_thread(lambda: announce(
            project, id=f"never-began-{getattr(project, 'name', '')}-{row['id']}",
            conversation=where, room=row.get("room", ""), text=text))
    except Exception:  # noqa: BLE001 — the log holds that it never began
        log.error("BEEVERFORGE_ROLE_WORK_NOT_TOLD project=%s id=%s",
                  getattr(project, "name", "?"), row.get("id"), exc_info=True)


def written_of_requirement(project, row: dict) -> list[str]:
    """The cards the work of a breakdown row wrote, as its ledgers keep them."""
    from beeverforge.roles import places

    number = row.get("number")
    if not number:
        return []
    folder = places.shelf(project) / "prepared"
    refs: list[str] = []
    for path in sorted(folder.glob(f"{int(number)}-*.json")) if folder.is_dir() else ():
        if path.suffixes[-2:-1] in ([".rows"], [".terms"]):
            continue
        if path.stat().st_mtime < float(row.get("since") or 0):
            continue        # …an earlier work's: what was wanted then is not what is left now
        refs += written_of(project, path.stem)
    return refs
