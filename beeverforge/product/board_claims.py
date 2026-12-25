"""What the platform and the role are told about the board, where a card's state is said.

The role is told that what a conversation said of a card's place or state was so WHEN it was said,
and that the board read for this message is what is so now (`PAST_RULE`, beside the board in its
prompt). And the platform states a merge itself, once, so a reply's own sentence about it is taken
out (`without_the_merge`).
"""

from __future__ import annotations

import re

#: What the role is told beside the board: the conversation is the past, the board is now.
PAST_RULE = (
    "WHAT A CARD IS NOW — its column, its place in the queue, whether it started, and what awaits "
    "approval — is what this reading says. What this conversation, or another one, said of a "
    "card's place or state was so WHEN it was said: never repeat it as now, read it here.")

#: A SENTENCE THAT SAYS A CHANGE IS MERGED, and the words that make it a statement of the board's
#: own and not a claim about something else (a negation, a question, another card).
_MERGE_SAID = re.compile(r"\b(?:merged|merge[sd]?|integrad[oa]s?|mergead[oa]s?|mesclad[oa]s?|"
                         r"incorporad[oa]s?)\b", re.IGNORECASE)
_NOT_YET = re.compile(r"\b(?:not|never|isn't|wasn't|hasn't|n[ãa]o|nunca)\b",
                      re.IGNORECASE)


def without_the_merge(text: str) -> str:
    """`text` without the sentences that say a change is merged: THE PLATFORM STATES THE MERGE
    (once, with the column and who), so the reply's own sentence about it would say it twice.
    Chosen over dropping the platform's line when the reply "already says it": the reply never
    names the column or the person, so that line must stay, and a test of whether the reply
    'says the same' is a guess; here the platform's line is the one statement, whatever the model
    wrote. A sentence that asks, denies or says the merge has not happened is kept, and so is one
    that names another card."""
    kept: list[str] = []
    for line in str(text or "").split("\n"):
        sentences = re.split(r"(?<=[.!])\s+", line)
        keep = [s for s in sentences
                if not (_MERGE_SAID.search(s) and "?" not in s and not _NOT_YET.search(s)
                        and len(set(re.findall(r"#\d+", s))) <= 1)]
        kept.append(" ".join(keep))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()


__all__ = ["PAST_RULE", "without_the_merge"]
