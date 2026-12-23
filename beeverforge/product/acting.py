"""AN ORDER PERFORMED AT ONCE, through the executors a click runs, with no staging left behind.

The executors (`product/confirm.py`) answer to a staged entry; an act done at once is staged under a
key of its own, answered, and gone, so it never touches what waits for anybody (record 0067)."""

from __future__ import annotations

import time

from beeverforge.product import confirm, staging

TRIES, PAUSE = 3, 1.0


def perform(project, entry: dict, *, key: str, user: str, via: str, module, language,
            busy: str) -> tuple[str, object]:
    """`(outcome, sentence)` of `entry` performed now in `user`'s name. A write the product's
    semaphore refused is tried again a bounded number of times, never asked of anybody."""
    outcome, sentence = "", ""
    for attempt in range(TRIES):
        staging.remember(key, entry, lang=language, project=project)
        token = staging.proposal_token(key, staging.pending_for(key, project=project))
        outcome, sentence = confirm.answer_staged(
            project, token=token, approved=True, user=user, module=module, via=via, typed=True)
        again = staging.pending_for(key, project=project)
        if again is None:
            break
        staging.consume(key, again, project=project, by=user, approved=False)
        if not (confirm.put_back(sentence) and staging._proposal_summary(again) ==
                staging._proposal_summary(entry)):
            break
        if attempt + 1 < TRIES:
            time.sleep(PAUSE)
        else:
            outcome, sentence = "failed", busy
    return outcome, sentence
