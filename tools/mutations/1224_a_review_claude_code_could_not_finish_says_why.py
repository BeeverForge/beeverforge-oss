"""A review Claude Code could not finish says why, in one line of the log with no credential in
it (#1224), proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/1224_a_review_claude_code_could_not_finish_says_why.py

From 2026-12-14 at 23:54 UTC every review ended with "Claude Code could not finish the review"
and nothing else, and the night's release stopped on that "Review unavailable". The claims:

  1. each of the three ways the step stops says what Claude Code said;
  2. what it said is its error's `result`, never a finished answer's text, and stderr;
  3. no credential reaches the log, by its value or by its shape;
  4. it is one line, with no control character, cut at 300 characters.
"""

TEST = "tests/test_the_opus_review_runs_on_every_pull_request.py"
REVIEW = ".github/workflows/opus-semantic-review.yml"

MUTATIONS = [
    # 1. each way the step stops says why
    ("#1224'S DEFECT: the call that could not finish says nothing of why", REVIEW,
     'echo "::error::Claude Code could not finish the review: $(said "$output"). Check',
     'echo "::error::Claude Code could not finish the review. Check'),
    ("an answer that is not Opus's stops the step in silence", REVIEW,
     '              echo "::error::Claude Code answered, but not with a finished answer by $label: '
     '$(said "$output"). Check the subscription and $label access."\n',
     ""),
    ("an answer with no verdict stops the step in silence", REVIEW,
     '            echo "::error::Opus answered, but not with a verdict and a report the review '
     'can publish: $(said "$RUNNER_TEMP/opus-review.json"). Run the review again '
     '(gh workflow run opus-semantic-review.yml -f pr=$PR_NUMBER)."\n',
     ""),
    # 2. what it said
    ("the error's result is not read", REVIEW,
     '                  parts.append(parsed["result"])\n', '                  pass\n'),
    ("a finished answer's text is written too", REVIEW,
     '              if parsed.get("is_error") is True and isinstance(parsed.get("result"), str):\n',
     '              if isinstance(parsed.get("result"), str):\n'),
    ("why it ended is not read", REVIEW,
     '              for key in ("terminal_reason", "api_error_status", "subtype"):\n',
     '              for key in ():\n'),
    ("the models it answered with are not read", REVIEW,
     '                  parts.append("models " + (", ".join(parsed["modelUsage"]) or "none"))\n',
     '                  pass\n'),
    ("an answer that is not JSON is not read", REVIEW,
     '          elif answer.strip():\n              parts.append(answer)\n', ""),
    ("stderr is not read", REVIEW,
     '          if error.strip():\n              parts.append(error)\n', ""),
    # 3. no credential
    ("the step's own credential is written", REVIEW,
     '              text = text.replace(token, "[credential withheld]")\n',
     '              pass\n'),
    ("a key of another shape is written", REVIEW,
     '          text = re.sub(r"sk-ant-[A-Za-z0-9_-]+", "[credential withheld]", text, '
     'flags=re.IGNORECASE)\n',
     ""),
    # 4. one bounded line
    ("a line break or a control character in what it said is written", REVIEW,
     '          text = " ".join(re.sub(r"[\\x00-\\x1f\\x7f]", " ", text).split())\n',
     ""),
    ("what it said is not cut", REVIEW,
     '          print(text[:300] or "it said nothing")\n',
     '          print(text or "it said nothing")\n'),
]
