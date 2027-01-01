"""Whether every commit since the one first read is the factory's (#1303, F2).

A PASS A RESTART CUTS MAY HAVE PUSHED, AND A PERSON MAY HAVE PUSHED WHILE THE JOB STOOD STOPPED:
the walk that resumes finds its pull request open and on its own cannot tell one push from the
other. This is the one place that tries, so that a pass a restart cuts is taken for a correction
like any other only where it is known that nobody else wrote to the branch meanwhile.

THE ORDER ASKED, THE OWNER'S WORD (2026-12-20): first what the factory recorded itself of its own
pushes — commits a job already knows it pushed itself (`JobWorkflow._pushed_heads`), asked of
nobody. Then the forge's own matched account for whoever made a commit that is not already known:
an account cannot be put a name to that is not one's own. The forge is asked DIRECTLY which
identity it is (`base.whoami_of`) where it can say — Azure Repos' own pusher record, never a name
written in config — and the one commit already known to be the factory's (the one first read)
only where it cannot. Only then the commit's raw author and committer fields
(`forge.base.CommitHand`), which ANYBODY WITH PUSH ACCESS SETS BY HAND with `git config
user.name`/`user.email` before they commit — they cost nothing and prove nothing, and are read
only because nothing else is left to ask.

WHAT CANNOT BE TOLD IS A PERSON'S. `None` and `False` answer the one question this asks ("may a
pass a restart cut be taken for a correction?") the same way; kept apart so a caller that wants to
say why may, without this module composing any sentence a person reads.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence

from beeverforge.adapters.forge.base import CommitHand
from beeverforge.contracts.bot import BotIdentity


def _matches(name: str, email: str, ref_name: str, ref_email: str) -> bool:
    """Whether a raw git identity (`name`, `email`) could be the one `ref_name`/`ref_email`
    belongs to — an email beats a name, and a bare name with no email at all is read only when
    the reference has none either (an empty email is not "the same email")."""
    if email or ref_email:
        return bool(email and ref_email and email.lower() == ref_email.lower())
    return bool(name and ref_name and name == ref_name)


def all_the_factorys(commits: Sequence[CommitHand], *, first_read: str,
                     known: Sequence[str] = (), ours: str = "") -> bool | None:
    """True when every commit of `commits` (oldest first, as `forge.base.commits_of` reads a pull
    request) that comes after `first_read` is the factory's; False when one of them is read and is
    not; None when `first_read` cannot be found among them — a rebase, a squash, or a listing this
    could not read at all, where nothing here says which commits there are left to compare.

    `known` is what the factory already recorded pushing itself (tier one): a commit whose sha is
    there is never asked of the forge or of git.

    `ours` is the identity the forge itself says this credential pushes as (`base.whoami_of`),
    asked directly rather than inferred — given, it is tier two's ground truth in place of the
    first-read commit's own matched account, for a forge whose matched account IS the identity
    that authenticated a push (Azure Repos) rather than one tied to a commit's own fields
    (GitHub); "" reads as "ask the first-read commit instead", exactly as before this existed."""
    if not first_read:
        return None
    shas = [c.sha for c in commits]
    try:
        at = shas.index(first_read)
    except ValueError:
        return None
    after = commits[at + 1:]
    if not after:
        return True   # nothing happened since the review: trivially the factory's alone
    ground = commits[at]
    # #1303 SIXTH READING, G3 — WHOSE "OURS" IS: whichever session pushed with the factory's own
    # credential IS the factory, whatever ran it or on whose behalf — this asks nothing about a
    # person, a Tech Lead's own hand, or a worker's identity, only about the credential the push
    # was made with. `ours` (asked directly, `base.whoami_of`) and the first-read commit's own
    # matched account both name THAT credential; neither names a human.
    ground_login = ours or ground.committer_login or ground.author_login
    for c in after:
        if c.sha in known:
            continue
        matched = c.committer_login or c.author_login
        if matched and ground_login:
            # TIER TWO: the forge's own matched account, compared with the one the first read's
            # own commit carries — asked before the raw fields below, and only when both name one:
            # an account cannot be put a name to that is not one's own.
            if matched != ground_login:
                return False
            continue
        # TIER THREE: git's raw fields, matched against the one commit already known to be the
        # factory's — both its author and its committer, the way the factory's own commits are
        # made (`a_persons_mend.py`).
        if (_matches(c.author_name, c.author_email, ground.committer_name, ground.committer_email)
                and _matches(c.committer_name, c.committer_email, ground.committer_name,
                            ground.committer_email)):
            continue
        return False
    return True


def _a_programs(commit: CommitHand) -> bool:
    """Whether a program's account made `commit`, as the forges name one: `the-app[bot]`."""
    return any(said.endswith("[bot]") for said in (commit.author_name, commit.author_login))


def newest_from_outside(commits: Sequence[CommitHand], *, head: str, read: str,
                        known: Sequence[str], bot: BotIdentity,
                        ours: str = "") -> CommitHand | bool | None:
    """The newest commit of a pull request (`commits`, oldest first, among them its `head`) that is
    not the factory's and came after the commit `read` by the review that stands. False when there
    is none; None when it cannot be told. The head is asked by name: Azure Repos gives the commits
    of one push no order.

    `known` is what the factory left on the branch since that review, in order, with "" for each
    time it moved the branch and the forge could not name the commit. As many commits as there are
    of those may be the factory's own, so that many unexplained ones name nobody, while what was
    read, or something the factory left, is still there: such a move is a merge the forge made on
    top, which takes nothing out.

    MEASURED AGAINST WHO THE FACTORY IS (`ours`, else `bot`), NEVER AGAINST THE COMMIT READ: a
    review somebody asked for after a person's push read that person's commit.

    `read` MAY BE GONE: a branch the factory put on a new base goes on from the commit it left
    there. Gone with nothing of the factory's in its place, somebody amended, rebased or squashed
    what was read, and only the head says who; a head that is the factory's own does not."""
    shas = [c.sha for c in commits]
    at = max((shas.index(s) for s in ([read] if read in shas else known) if s in shas), default=-1)
    after = commits[at + 1:] if at >= 0 else [c for c in commits if c.sha == head]
    factory = CommitHand(sha=read, author_name=bot.name, author_email=bot.email,
                         committer_name=bot.name, committer_email=bot.email)
    theirs = []
    for c in after:
        if c.sha in known:
            continue
        if not ours and not (c.author_name or c.author_email):
            return None     # a forge that names only the account that pushed, and not ours
        if all_the_factorys([factory, c], first_read=read, ours=ours) is False:
            theirs.append(c)
    if len(theirs) > (list(known).count("") if at >= 0 else 0):
        # A MOVE THE FORGE COULD NOT NAME is the merge it made on top, and the newest of these:
        # a commit no program's account made is the one somebody pushed beneath it, and is told
        people = [c for c in theirs if not _a_programs(c)] if "" in known else []
        theirs = people or theirs
        return next((c for c in theirs if c.sha == head), theirs[-1])
    return None if theirs or at < 0 else False


#: The most of a name, an email or an account that is repeated on a card.
_HAND_MAX_CHARS = 80
#: The signs a name, an address or an account is written with, beside letters, their marks and
#: digits. WHAT IS KEPT IS LISTED, NEVER WHAT IS TAKEN OUT: each tracker has signs of its own for a
#: mention, a reference, a link, markup or an entity (`&commat;`), and one nobody thought of goes
#: like the rest.
_KEPT = frozenset("'\u2019.,+_-[]")
#: What those signs still write with nothing beside them: the dot of an address (`www.`), the hyphen
#: of a card's key (`GH-12`, `ABC-12`), and the emphasis of `_x_`, `-x-` and `+x+`, which takes one
#: that is not between two letters or digits.
_REFERS = re.compile(r"(?<=\bwww)\.|(?<=[^\W_])-(?=\d)|(?<![^\W_])[_+-]|[_+-](?![^\W_])",
                     re.IGNORECASE)


def _as_plain_words(said: str) -> str:
    """What somebody set in their own git configuration, on one line, bounded, and with no mention,
    no markup, no address and no key of a card: it is posted with the factory's account. Brackets
    stay (`the-app[bot]`): with no `(` after them they link to nothing."""
    kept = "".join(c if c in _KEPT or unicodedata.category(c)[0] in "LMN" else " "
                   for c in said.replace("@", " at "))
    words = " ".join(_REFERS.sub(" ", kept).split())
    return words if len(words) <= _HAND_MAX_CHARS else words[:_HAND_MAX_CHARS - 1].rstrip() + "…"


def made_by(commit: CommitHand, bot: BotIdentity) -> str:
    """Who made `commit`, for a person to read: its author, or its committer where the author is
    not said (Azure Repos names who pushed) or is the factory, whose commit somebody amended or
    rebased. ANYBODY WHO CAN PUSH CHOSE THESE WORDS: they are repeated plain (`_as_plain_words`),
    an email too, as `jane at example.com`: no address, whatever its shape, is posted as one."""
    hands = [(commit.author_name, commit.author_email, commit.author_login),
             (commit.committer_name, commit.committer_email, commit.committer_login)]
    said = [h for h in hands if any(h)]
    name, email, login = next(
        (h for h in said if not _matches(h[0], h[1], bot.name, bot.email)),
        said[0] if said else ("", "", ""))
    name, email = _as_plain_words(name), _as_plain_words(email)
    return f"{name} ({email})" if name and email else name or email or _as_plain_words(
        login) or "unknown"
