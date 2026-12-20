"""The Opus review reads the code around what a pull request changes, is told what it was not shown,
and asks for no change on what it did not read (#1197), proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/1197_the_review_reads_what_it_judges.py

Each selected file was cut to its first 16,000 bytes, 3% of `beeverforge/orchestrator/machine.py`,
and a finding nobody could verify still asked for changes. The claims:

  1. a long file is read around its changed lines and the names asked for, whatever attributes the
     pull request gives it;
  2. the files share one bounded room, and none gets less than the 16,000 bytes it had (its size is
     held by `1197_the_review_gets_its_evidence.py`);
  3. what is left out is listed, by its lines or whole;
  4. the model has no tools, and is told that what it did not read is no defect and no pass;
  5. a refusal whose every finding is unverified becomes questions, never a pass; any other stays;
  6. the findings are held to their shape and read for a credential before they are published;
  7. the comment is known by the marker it had.
"""

REVIEW = ".github/workflows/opus-semantic-review.yml"


def _test(name: str) -> str:
    """Each row runs the one test that holds its claim: the whole file takes a minute a row."""
    return f"tests/test_the_opus_review_runs_on_every_pull_request.py::{name}"


READ = _test("test_a_long_file_is_read_around_its_change_and_the_names_asked_for")
ROOM = _test("test_the_files_share_one_bounded_room_and_none_gets_less_than_before")
GAPS = _test("test_what_is_not_shown_of_a_file_is_listed_by_its_lines")
WHOLE = _test("test_what_cannot_be_given_at_all_is_listed_too")
NO_TOOL = _test("test_opus_is_given_no_tool_in_either_call")
TOLD = _test("test_the_review_is_told_that_what_it_did_not_read_is_not_a_defect")
ASKS = _test("test_a_refusal_whose_every_finding_is_unverified_asks_questions_and_is_no_pass")
SECRET = _test("test_a_credential_in_what_would_be_published_is_refused")
SHAPE = _test("test_an_answer_whose_findings_do_not_say_if_they_were_verified_is_not_published")
MARKER = _test("test_a_review_is_known_by_the_marker_and_the_status_it_had")

TEST = READ

MUTATIONS = [
    # 1. where a long file is read
    ("#1197'S DEFECT: a long file is read from its top, wherever its change is", REVIEW,
     "              places = changed(path)\n", "              places = []\n"),
    ("the code near a change is 20 lines, and no more when there is room", REVIEW,
     "              yield from ((first - 80, last + 80) for first, last in places)\n", ""),
    ("a name the model asks for is not looked up", REVIEW,
     "              found = [at for at, line in enumerate(lines) if re.search(name, line)]\n",
     "              found = []\n"),
    ("a function whose parameters take lines of their own ends at its first bracket", REVIEW,
     '                      or lines[end].lstrip()[:1] in (b")", b"]", b"}")):\n',
     "                      ):\n"),
    ("a pull request hides its changed lines with its own attributes", REVIEW,
     '                  *git, f"--attr-source={empty_tree}", "diff", "--no-ext-diff"',
     '                  *git, "diff", "--no-ext-diff"'),
    # 2. the room
    ("what a short file leaves is lost to the long ones", REVIEW,
     "              room = left // (len(paths) - done)\n", "              room = 16_000\n",
     _test("test_a_file_that_fits_is_given_whole_and_not_listed")),
    ("the files together take more than the prompt has room for", REVIEW,
     "              left -= sum(len(lines[at]) + 1 for at in seen)\n", "",
     ROOM),
    ("one line too long to fit hides every line after it", REVIEW,
     "                      elif len(lines[at]) < 2_000:\n", "                      else:\n",
     _test("test_a_line_too_long_to_fit_is_listed_and_hides_no_other")),
    # 3. what is left out
    ("lines left out of a file are not listed", REVIEW,
     "                      gaps.append(where)\n", "",
     GAPS),
    ("lines left out of a file are not marked in their place", REVIEW,
     '                      bundle.append(f"[lines {where} of {len(lines)}: NOT SHOWN]\\n")\n',
     "",
     GAPS),
    ("a file the tree does not hold is left out in silence", REVIEW,
     '                  not_shown.append(f"{path!r}: unavailable, no such file at the head")\n', "",
     WHOLE),
    ("a file over 1 MB is left out in silence", REVIEW,
     '                  not_shown.append(f"{path!r}: the whole of it, it exceeds 1 MB")\n', "",
     WHOLE),
    ("a binary file is left out in silence", REVIEW,
     '                  not_shown.append(f"{path!r}: the whole of it, it is a binary file")\n', "",
     WHOLE),
    ("the review is not given the list of what it was not shown", REVIEW,
     "            cat context/not-shown.txt context/selected-source.txt\n",
     "            cat context/selected-source.txt\n",
     GAPS),
    # 4. no tools, and the rule
    ("the model that reads strangers' text may open files", REVIEW,
     '--restricted --model "$model" --tools "" ', '--restricted --model "$model" --tools "Read" ',
     NO_TOOL),
    ("the review is not told that unread code is no defect", REVIEW,
     "          Code you have not read is not a defect. Never write",
     "          Never write",
     TOLD),
    ("the review is not told to ask for changes only for what it verified", REVIEW,
     " Ask for changes only for a verified finding.\n", "\n",
     TOLD),
    ("the review may pass a requirement it could not read", REVIEW,
     "          inconclusive, never pass.\n", "          pass.\n",
     TOLD),
    # 5. the verdict
    ("a refusal on what nobody verified still asks for changes", REVIEW,
     "              | length > 0 and all(.[]; .verified | not)'",
     "              | false'",
     ASKS),
    ("WHAT NOBODY READ LETS THE MERGE THROUGH", REVIEW,
     "            verdict=inconclusive\n            report=\"$(jq -c '.structured_output |\n",
     "            verdict=pass\n            report=\"$(jq -c '.structured_output |\n",
     ASKS),
    ("one unverified finding beside a verified one turns the refusal into questions", REVIEW,
     "              | length > 0 and all(.[]; .verified | not)'",
     "              | length > 0 and any(.[]; .verified | not)'",
     ASKS),
    ("a refusal that lists no finding turns into questions", REVIEW,
     "              | length > 0 and all(.[]; .verified | not)'",
     "              | all(.[]; .verified | not)'",
     ASKS),
    ("the questions are not written in the report", REVIEW,
     '              + (.findings | map("- " + (.finding | gsub("\\\\s+"; " "))) | join("\\n")) '
     '+ "\\n\\n" + .report\'',
     "              + .report'",
     ASKS),
    # 6. what is published
    ("a credential in a finding is published", REVIEW,
     '          answer = json.dumps(response.get("structured_output"), ensure_ascii=False)\n',
     '          answer = (response.get("structured_output") or {}).get("report", "")\n',
     SECRET),
    ("a finding that does not say whether it was verified counts as unverified", REVIEW,
     ' and (.verified | type == "boolean")))\n', "))\n",
     SHAPE),
    # 7. who waits for it
    ("the review's comment changes its marker, and nobody finds it", REVIEW,
     '  REVIEW_MARKER: "<!-- beeverforge-opus-semantic-review -->"\n',
     '  REVIEW_MARKER: "<!-- opus-semantic-review -->"\n',
     MARKER),
]
