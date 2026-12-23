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

from collections.abc import Sequence

from beeverforge.adapters.forge.base import CommitHand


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
