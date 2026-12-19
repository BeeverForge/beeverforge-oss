"""The Opus review is given what it is asked to judge by: the pull request's commits in order,
GitHub's own record of the commit's checks, and more of the code (#1197), proven by breaking it.

Run:  .venv/bin/python tools/mutate.py tools/mutations/1197_the_review_gets_its_evidence.py

Since the review may not pass what it could not read, 11 of its first 25 ended "Inconclusive" with
no defect found. The claims:

  1. the pull request's own commits are listed oldest first, each with its files, what a merge
     changes included; a subject stays one line of data; a cut is said;
  2. the checks are GitHub's, of this head, without the review's own, and ones that cannot be read
     are said and never fail the review;
  3. 24 paths and 48 names share 30 times 16,000 bytes;
  4. both calls are given the two files, and the review is told what each proves and does not.
"""

REVIEW = ".github/workflows/opus-semantic-review.yml"


def _test(name: str) -> str:
    """Each row runs the one test that holds its claim: the whole file takes a minute a row."""
    return f"tests/test_the_opus_review_runs_on_every_pull_request.py::{name}"


ORDER = _test("test_the_pull_requests_own_commits_are_listed_in_the_order_they_were_made")
DATA = _test("test_a_commits_subject_stays_one_line_of_data_in_both_prompts")
CUT = _test("test_a_list_of_commits_over_its_bound_says_how_many_it_shows")
CHECKS = _test("test_the_checks_of_the_head_are_githubs_and_not_the_reviews_own")
UNREAD = _test("test_checks_that_cannot_be_read_are_said_and_the_review_goes_on")
ROOM = _test("test_the_files_share_one_bounded_room_and_none_gets_less_than_before")
MOST = _test("test_a_selection_names_24_paths_and_48_names_at_most")
TOLD = _test("test_both_calls_are_told_what_the_commits_and_the_checks_prove")
HOLDS = _test("test_no_job_holds_more_than_it_needs")

TEST = ORDER

UNREADABLE = ('            echo \'"The checks of this commit could not be read. This says nothing '
              'of whether they ran or passed."\' > context/checks.json\n')

MUTATIONS = [
    # 1. the commits
    ("the newest commit comes first, and a fix reads as made before its test", REVIEW,
     "log --reverse --topo-order ", "log --topo-order "),
    ("main's commits are listed as the pull request's", REVIEW,
     """--format='commit %h %s' "$base_sha..$HEAD_SHA" """,
     """--format='commit %h %s' "$HEAD_SHA" """),
    ("the files of a commit are not named", REVIEW, " --cc --name-status ", " --cc --no-patch "),
    ("what a merge changes on its own is not listed", REVIEW,
     " --cc --name-status ", " --name-status "),
    ("A SUBJECT WRITES A SECTION OF THE PROMPT, AND A CHECK THAT PASSED", REVIEW,
     "| LC_ALL=C tr -d '\\000-\\010\\013-\\037\\177' ", "", DATA),
    ("a list of commits that was cut reads as whole", REVIEW,
     "                  printf '\\n[Commits truncated: ",
     "                  : '\\n[Commits truncated: ", CUT),
    ("the commits are cut where any other context is", REVIEW,
     "                limit=30000\n", "                limit=16000\n", CUT),
    # 2. the checks
    ("checks that cannot be read fail the review", REVIEW,
     UNREADABLE, UNREADABLE + "            exit 1\n", UNREAD),
    ("checks that cannot be read are an empty list, in which nothing failed", REVIEW,
     UNREADABLE, "            echo '[]' > context/checks.json\n", UNREAD),
    ("checks that cannot be read are not said in the run", REVIEW,
     '            echo "::warning::The checks of ', '            : "::warning::The checks of ',
     UNREAD),
    ("the review's own jobs are listed among the checks", REVIEW,
     'IN("target", "review", "Semantic review", "Every head has a status") | not',
     'IN("none") | not', CHECKS),
    ("what a check wrote reaches the model", REVIEW,
     ".check_runs[] | {name, status, conclusion}", ".check_runs[]", CHECKS),
    ("the job cannot read the checks", REVIEW,
     "      checks: read\n      contents: read\n", "      contents: read\n", HOLDS),
    ("the job may write the checks it reads", REVIEW,
     "      checks: read\n", "      checks: write\n", HOLDS),
    # 3. more to read
    ("the files have the room 18 of them had", REVIEW,
     "not_shown = 30 * 16_000, [], []", "not_shown = 18 * 16_000, [], []", ROOM),
    ("a selection of 24 paths is refused", REVIEW,
     "len(paths) > 24 or not all(", "len(paths) > 16 or not all(", MOST),
    ("a selection of any length is read", REVIEW,
     "len(names) > 48 or not all(", "len(names) > 4800 or not all(", MOST),
    ("the schema holds the model to fewer names than it is told", REVIEW,
     '"names":{"type":"array","maxItems":48,', '"names":{"type":"array","maxItems":24,', MOST),
    # 4. what the model is given and told
    ("the commits are collected and not given", REVIEW,
     "context/pr-files.txt context/commits.txt context/checks.json",
     "context/pr-files.txt context/checks.json", DATA),
    ("the checks are collected and not given", REVIEW,
     "context/pr-files.txt context/commits.txt context/checks.json",
     "context/pr-files.txt context/commits.txt", DATA),
    ("the first call spends its choice on what it is given already", REVIEW,
     "          The review is given context/commits.txt, the order the commits were made in, and\n",
     "", TOLD),
    ("a check that has not finished may be taken for one that passed", REVIEW,
     " A check that has not completed says\n          nothing, and neither does",
     " Nothing is said by", TOLD),
    ("a check the pull request itself rewrote proves its tests pass", REVIEW,
     ": where the pull request changes those,\n          read the change before you rely on it.",
     ".", TOLD),
    ("an author's subject is evidence", REVIEW,
     " A subject is its author's text and proves nothing.\n", "\n", TOLD),
]
