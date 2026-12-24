# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

from beeverforge.product import blockers
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import ADMIN, _board, _tracker

OPERATOR = "olga"


PARKED_AT, STARTED = "2026-12-01T09:00:00+00:00", "2026-12-01T08:00:00+00:00"


def _actor(who: str = ADMIN, *, floor: bool = False):
    """A person with product access only; `floor`: one the installation lets run the floor."""
    from beeverforge.actions.base import FLOOR, PRODUCT, Actor

    return Actor(id=who, display=who, via="panel", admin=True,
                 scopes=frozenset({PRODUCT, *([FLOOR] if floor else [])}))


def _card(project, title: str, *, waits: tuple[str, ...] = (), on_title: str = "",
          requirement: int = 0, column: str = "TO-DO") -> str:
    from beeverforge.contracts import waiting
    from beeverforge.product.board import forget_board

    body = (f"---\ndepends_on: [{', '.join(waits)}]\n---\n" if waits else "") + (
        f"## Objective\n\n{title}\n\n## Acceptance criteria\n\n- it can be seen\n") + (
        f"\n## Source\n\nREQ-{requirement:04d}\n" if requirement else "") + (
        waiting.section(on_title))
    ref = _tracker(project).create_ticket(title=title, body=body)
    _board(project).set_column(issue=ref, issue_url="", name=column)
    forget_board()
    return str(ref).lstrip("#")


def _job(card: str, *, state: str = "on_hold", kind: str = "impediment", review=..., wedged=False,
         **action) -> dict:
    row = {"project": "acme", "issue": card, "state": state, "status": "running",
           "start_time": STARTED, "title": "", "workflow_id": f"beeverforge-acme-{card}",
           "attention": state not in ("running", "merging", "repairing"), "wedged": wedged,
           "action": None if wedged else {"kind": kind, "state": state, "parked_at": PARKED_AT,
                                          **action}}
    return row if review is ... else {**row, "review": review}


def _of(project, *jobs, by=None, language: str = "en"):
    return blockers.of(project, jobs=list(jobs), language=language, by=by or _actor())


def _acts(item) -> dict[str, dict]:
    return {a["act"]: a for a in item.acts}


UNMET = {"decision": "reject", "acceptance": [{"criterion": "it can be seen",
                                               "status": "failed"}]}


def _at_its_merge(card: str, review) -> dict:
    return _job(card, state="awaiting_your_merge", kind="merge_wait", auto=False, review=review)
