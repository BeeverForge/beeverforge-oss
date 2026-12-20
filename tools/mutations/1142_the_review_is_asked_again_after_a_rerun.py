"""A release whose CI fails once by chance asks the review again and waits for that answer (#1142),
proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/1142_the_review_is_asked_again_after_a_rerun.py

The review answers CI's first attempt and no other. On 2026-12-12 a release started its failed
check again, the check passed, and the release stopped on the refusal given while it was red. The
claims:

  1. after a rerun turns the checks green the review is asked again, once, for that pull request;
  2. only an answer given after that is read, a pass as much as a refusal, and a refusal stops;
  3. a refusal is not read while a check may still fail, and one on checks that never failed stops;
  4. a second failure still stops, and asks nothing.
"""

TEST = "tests/test_main_is_released_every_night.py"
SCRIPT = "scripts/nightly_release.py"
REVIEW = ".github/workflows/opus-semantic-review.yml"


def _test(name: str) -> str:
    """Each row runs the one test that holds its claim: the whole file takes a minute a row."""
    return f"{TEST}::{name}"


AGAIN = _test("test_a_review_that_refused_the_attempt_a_rerun_mended_is_asked_again")
REFUSED = _test("test_a_refusal_given_after_the_review_was_asked_again_stops_the_release")
SILENT = _test("test_a_review_that_is_never_answered_again_merges_nothing")
TWICE = _test("test_a_check_that_fails_again_under_a_refusal_stops_the_release_and_asks_nothing")
PLAIN = _test("test_it_is_not_merged_when_the_review_refuses_it")
BY_HAND = _test("test_the_review_can_be_asked_for_by_hand_as_the_release_asks_for_it")

ASKS = '        if reran and not before and seen.state in ("green", "refused"):\n'
SETS_ASIDE = '            before = frozenset(status["id"] for status in answers)\n'

MUTATIONS = [
    # 1. asked again
    ("#1142'S DEFECT: the release stops on the answer given while a check was red", SCRIPT,
     ASKS, "        if False:\n", AGAIN),
    ("the review is asked again for no pull request", SCRIPT,
     '                 "-f", f"pr={number}"])\n', "                 ])\n", AGAIN),
    ("the review can no longer be asked for by its pull request's number", REVIEW,
     "      pr:\n        description: Number of the open pull request to review\n",
     "      number:\n        description: Number of the open pull request to review\n", BY_HAND),
    # 2. the answer that counts
    ("the answer given while a check was red is still read", SCRIPT,
     SETS_ASIDE, "            before = frozenset({-1})\n", AGAIN),
    ("A RELEASE MERGES ON A PASS GIVEN BEFORE THE REVIEW WAS ASKED AGAIN", SCRIPT,
     SETS_ASIDE, "            before = frozenset({-1})\n", SILENT),
    ("a pass given while a check was red is enough, and the review is not asked again", SCRIPT,
     ASKS, '        if reran and not before and seen.state == "refused":\n', REFUSED),
    ("A REFUSAL GIVEN AFTER THE REVIEW WAS ASKED AGAIN IS ASKED AWAY", SCRIPT,
     ASKS, '        if reran and seen.state in ("green", "refused"):\n', REFUSED),
    # 3. when a refusal is read
    ("a refusal stops the release while a check may still fail", SCRIPT,
     "            if unreviewed.names != (REVIEW,):\n", "            if False:\n", AGAIN),
    ("a refusal on checks that never failed is asked again", SCRIPT,
     ASKS, '        if not before and seen.state in ("green", "refused"):\n', PLAIN),
    # 4. the second failure
    ("a check that failed again under a refusal has the review asked again", SCRIPT,
     "            if unreviewed.names != (REVIEW,):\n", "            if not reran:\n", TWICE),
]
