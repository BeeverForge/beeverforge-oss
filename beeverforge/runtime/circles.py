"""Circles of waits: cards that wait for each other, so none of them can ever be delivered first.

SEEN ON A DEPLOYMENT: breakdowns filed three cards that each waited for the next, and a person had
to find the circle and undo it by hand. The filing logged it and filed the cards "in their own
order", and the pickup did not hold a card of a circle for the circle's own waits, so all three
started at once, each beside the card it needed.

ONE READING OF A CIRCLE, for everybody who must not make one and everybody who must not start one:
the breakdown before it files (`ProductModule.file_issues`), an edit of what a card waits for
(`module._a_wait_that_cannot_be`), the pickup, every start door (`ready.before_the_lane`), the order
of the queue and the board. NO WAIT IS DROPPED TO MAKE A CIRCLE PASS: which wait is wrong is a
person's decision, so the cards are held and the circle is said, card by card.

The graph is `{card: the cards it waits for}`, with whatever key its maker compares cards by. Pure,
but for `of_a_card`, which reads the cards it is asked to follow through the reader it is handed.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Hashable, Iterable, Mapping, Sequence

from beeverforge.contracts.refs import ref_label, split_repo_ref

log = logging.getLogger("beeverforge.circles")

#: How many cards a start door follows from the one it was asked about. Past them it has not read
#: the whole chain, and says so.
FOLLOWED = 60


def through[K: Hashable](graph: Mapping[K, Iterable[K]], start: K) -> list[K]:
    """The shortest circle of waits `start` is in — `[start, …, start]` — or `[]`."""
    came: dict[K, K] = {}
    todo = [start]
    for at in todo:
        for then in graph.get(at, ()):
            if then == start:
                path = [at]
                while path[-1] != start:
                    path.append(came[path[-1]])
                return [*reversed(path), start]
            if then not in came:
                came[then] = at
                todo.append(then)
    return []


def ahead_of[K: Hashable](graph: Mapping[K, Iterable[K]], start: K) -> list[K]:
    """The circle `start` is in, or else the nearest one it waits on, down any chain — or `[]`."""
    seen, todo = {start}, [start]
    for at in todo:
        found = through(graph, at)
        if found:
            return found
        for then in graph.get(at, ()):
            if then not in seen:
                seen.add(then)
                todo.append(then)
    return []


def every[K: Hashable](graph: Mapping[K, Iterable[K]]) -> list[list[K]]:
    """Each circle of `graph`, once, in the graph's own order: for every card in one and not yet
    said, the shortest through it."""
    out: list[list[K]] = []
    said: set[K] = set()
    for at in graph:
        found = through(graph, at) if at not in said else []
        if found:
            out.append(found)
            said.update(found)
    return out


# ── the board's graph ───────────────────────────────────────────────────────────────────────────

def repo_of(project) -> str:
    """The repository whose cards `project`'s board names by their number alone, `""` when it names
    none: what `key` compares them by."""
    for axis in ("forge", "tracker"):
        repo = str(getattr(getattr(project, axis, None), "repo", "") or "")
        if repo:
            return repo
    return ""


def key(ref: object, default_repo: str = "") -> str:
    """ONE SPELLING PER CARD: a card of the project's own repository by its number, another's by
    both, and no difference of case (`proj-4` is `PROJ-4`)."""
    repo, bare = split_repo_ref(ref, default_repo)
    own = not repo or repo.casefold() == (default_repo or "").casefold()
    return (bare if own else f"{repo}#{bare}").upper()


def of_the_board(tickets, *, default_repo: str = "") -> dict[str, list[str]]:
    """What every open card of `tickets` (`triage.Ticket`) waits for, by `key`. A card closed holds
    nothing. A wait on the title of a part (`contracts/waiting.py`) is a wait on the one open card
    of the same requirement that carries it: written as its number, it would close the same circle.
    A card that cannot be read waits for nothing here, and is said in the log by name."""
    from beeverforge.adapters.tracker.parse import parse_ticket_body
    from beeverforge.product.unfiled_waits import parts_awaited
    from beeverforge.runtime.waits import waits_of

    graph: dict[str, list[str]] = {}
    for t in tickets or ():
        if t.state == "closed":
            continue
        try:
            card = parse_ticket_body(id=ref_label(t.number), title=t.title or "",
                                     body=t.body or "", repo="")
            graph[key(t.number, default_repo)] = [key(w, default_repo) for w in waits_of(card)]
        except Exception as exc:  # noqa: BLE001 — one malformed card never hides the others
            log.warning("BEEVERFORGE_CIRCLES_CARD_UNREAD %s could not be read for what it waits "
                        "for (%s): no circle is looked for through it", ref_label(t.number),
                        str(exc)[:120])
            graph[key(t.number, default_repo)] = []
    for part in parts_awaited(tickets):
        if len(part.matches) == 1:
            for waiting in part.waiting:
                graph[key(waiting, default_repo)].append(key(part.matches[0], default_repo))
    return graph


def with_the_splits(graph: Mapping[str, Iterable[str]], tickets, *,
                    default_repo: str = "") -> dict[str, list[str]]:
    """`graph` (`of_the_board`) and, in it, every card that was split and closed waiting for its
    open parts. A WAIT ON A CARD THAT WAS SPLIT IS A WAIT ON ITS PARTS (`predecessors`): the factory
    holds the waiter until every part is delivered, so a part that waits for the waiter closes a
    circle. A card still open keeps its own waits.

    FOR THE DOOR WHERE A PERSON CHANGES WHAT ONE CARD WAITS FOR (`module._a_wait_that_cannot_be`),
    and for the path of ONE card told whole to a session (`roles/product_tools._the_path`), AND FOR
    NO READER OF THE BOARD. These nodes were first put into `of_the_board` itself, and every reader
    of the board changed with it, on every project: the closed card was listed among the cards that
    wait behind each of its parts, and the page, the queue and the start reading said circles
    through a card they never show. A closed card is a node only where a wait is about to be
    written, which is where the circle can still be refused."""
    from beeverforge.contracts.refs import split_parent_of

    graph = {card: list(waits) for card, waits in graph.items()}
    carried: dict[str, list[str]] = {}
    for t in tickets or ():
        parent = split_parent_of(t.title or "")
        if parent and t.state != "closed":
            carried.setdefault(key(parent, default_repo), []).append(key(t.number, default_repo))
    for parent, parts in carried.items():
        graph.setdefault(parent, parts)
    return graph


def keys_of(project) -> Callable[[object], str]:
    """`key` for the cards of `project`: its own repository's by their number, spelled as the
    pickup compares them."""
    from beeverforge.runtime.card_repo import _is_default_repo, as_spelled

    def key_of(ref: object) -> str:
        repo, bare = as_spelled(project, ref)
        return (bare if _is_default_repo(project, repo) else f"{repo}#{bare}").upper()

    return key_of


def followed(ref: str, read: Callable[[str], object], *, key_of: Callable[[object], str],
             gone: Callable[[Exception], bool]
             ) -> tuple[dict[str, list[str]], dict[str, str], str]:
    """`(the graph, each card as it was written, why it is not whole)` of everything the card `ref`
    waits for, followed from card to card through `read` (the tracker's `get_ticket`). A card
    closed, or one the tracker does not know (`gone` of what `read` raised), ends the chain."""
    from beeverforge.runtime.waits import waits_of

    graph: dict[str, list[str]] = {}
    shown = {key_of(ref): ref}
    todo, unknown = [key_of(ref)], ""
    for at in todo:
        if len(graph) >= FOLLOWED:
            unknown = f"it waits on a chain of more than {FOLLOWED} cards"
            break
        try:
            card = read(shown[at])
        except Exception as exc:  # noqa: BLE001 — a card that is not there holds nothing
            if not gone(exc):
                unknown = f"{ref_label(shown[at])} could not be read ({str(exc)[:120]})"
            graph[at] = []
            continue
        if str(getattr(card, "state", None) or "open").lower() == "closed":
            graph[at] = []
            continue
        graph[at] = []
        for waited in waits_of(card):
            then = key_of(waited)
            graph[at].append(then)
            if then not in shown:
                shown[then] = waited
                todo.append(then)
    return graph, shown, unknown


def of_a_card(ref: str, read: Callable[[str], object], *,
              key_of: Callable[[object], str],
              gone: Callable[[Exception], bool]) -> tuple[list[str], str]:
    """`(the circle, why not known)` for the card `ref`: the circle it is in or waits on
    (`followed`). A card that could not be read just now, or a chain longer than `FOLLOWED`, is "not
    known", said — never "no circle"."""
    graph, shown, unknown = followed(ref, read, key_of=key_of, gone=gone)
    found = ahead_of(graph, key_of(ref))
    return [ref_label(shown[k]) for k in found], "" if found else unknown


# ── the words ───────────────────────────────────────────────────────────────────────────────────

_SAID = {
    "en": {
        "in": "This card is not started: it is in a circle of waits ({circle}), so none of these "
              "cards can be delivered first.",
        "behind": "This card is not started: it waits on a circle of waits ({circle}), and none of "
                  "those cards can be delivered first.",
        "change": "Nobody drops a wait by themselves: which one is wrong is a person's decision. A "
                  "product admin tells the product owner what one of them really waits for, for "
                  "example “{first} does not wait for {then}”, and the cards start in turn.",
    },
    "pt-BR": {
        "in": "Este cartão não começa: ele está num círculo de esperas ({circle}), então nenhum "
              "destes cartões pode ser entregue primeiro.",
        "behind": "Este cartão não começa: ele espera por um círculo de esperas ({circle}), e "
                  "nenhum daqueles cartões pode ser entregue primeiro.",
        "change": "Nenhuma espera é tirada sozinha: qual delas está errada é decisão de uma "
                  "pessoa. Um administrador do produto diz ao PO por quem um deles espera de "
                  "verdade, por exemplo “o {first} não espera pelo {then}”, e os cartões começam "
                  "cada um na sua vez.",
    },
}


def shown(circle: Sequence[object]) -> str:
    """A circle as a person reads it: `#1 → #2 → #3 → #1`, each card waiting for the next."""
    return " → ".join(ref_label(c) for c in circle)


def said(circle: Sequence[object], *, card: object, language=None) -> str:
    """The sentence about `card`, which is in `circle` or waits on it: the circle itself, and how a
    person ends it."""
    from beeverforge.product.voice import _pick

    words = _pick(_SAID, language)
    labels = [ref_label(c) for c in circle]
    inside = ref_label(card).casefold() in {c.casefold() for c in labels}
    return (f"{words['in' if inside else 'behind'].format(circle=shown(circle))} "
            f"{words['change'].format(first=labels[0], then=labels[1])}")
