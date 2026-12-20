"""What a red pytest gate said about each test that failed, for the pass that repairs it (#1124).

THE LAST 40 LINES ARE THE WRONG 40. With several failing tests they hold pytest's short summary, and
the assertion that says why each one failed is above them: the agent was told that tests failed and
not how, and spent its pass finding out or guessing. So the part pytest prints about the failures is
kept whole, up to a size, and what does not fit is cut where it costs least: in the middle of the
longest tracebacks, never a test's name.
"""

from __future__ import annotations

import re

#: The most characters one gate's failures take of a repair brief and of the journal: a quarter of
#: the brief's own default budget (ADR-0056), and about 10,000 tokens.
MOST_CHARS = 40_000
#: The least of one traceback that is worth having: where it was called, and the line it broke on.
_LEAST_OF_ONE = 400

#: `=== FAILURES ===`, `=== ERRORS ===` (a fixture, a module that does not load).
_ABOUT_FAILURES = re.compile(r"^=+ (?:FAILURES|ERRORS) =+$")
_SHORT_SUMMARY = re.compile(r"^=+ short test summary info =+$")
#: What pytest and its coverage plugin print between the last failure and the short summary.
#: pytest-cov 6 writes its report under `---------- coverage: ... ----------`, not equals.
_ABOUT_SOMETHING_ELSE = re.compile(
    r"^=+ (?:warnings summary.*|PASSES|XPASSES|XFAILURES|slowest .*|tests coverage) =+$"
    r"|^-{3,} coverage: .* -{3,}$")
_A_TEST = re.compile(r"^_{3,} .+ _{3,}$")


def failures_said(output: str) -> str:
    """The sections of a pytest run's output that are about its failures: every failed test's own
    part, the short summary and the last line, at most `MOST_CHARS`. "" for an output that has none
    (another runner, a run killed before it reported), whose last lines stay what there is.

    THE SECTIONS ARE FOUND FROM THE OUTSIDE IN: a failing test that ran pytest itself printed the
    same headings inside its own part, and reading those as the end would drop what follows."""
    lines = output.splitlines()
    first = next((i for i, line in enumerate(lines) if _ABOUT_FAILURES.match(line)), None)
    if first is None:
        return ""
    ends = max((i for i, line in enumerate(lines) if _SHORT_SUMMARY.match(line)),
               default=len(lines))
    last_test = max((i for i in range(first, ends) if _A_TEST.match(lines[i])), default=first)
    other = next((i for i in range(last_test, ends) if _ABOUT_SOMETHING_ELSE.match(lines[i])), ends)
    return _fitted(lines[first:other], "\n".join(lines[ends:]))


def summary_said(output: str) -> str:
    """From the last short summary on: where a run names its failed tests, and nothing a failing
    test printed. "" when there is none."""
    lines = output.splitlines()
    starts = [i for i, line in enumerate(lines) if _SHORT_SUMMARY.match(line)]
    return "\n".join(lines[starts[-1]:]) if starts else ""


def _fitted(told: list[str], summary: str) -> str:
    whole = "\n".join(told) + (f"\n{summary}" if summary else "")
    if len(whole) <= MOST_CHARS:
        return whole
    parts: list[list[str]] = [[]]
    for line in told:
        if _A_TEST.match(line) or _ABOUT_FAILURES.match(line):
            parts.append([])
        parts[-1].append(line)
    texts = ["\n".join(p) for p in parts if p]
    if len(summary) > MOST_CHARS // 4:
        summary = _without_its_middle(summary, MOST_CHARS // 4)
    said = (f"[cut to {MOST_CHARS} characters: every failed test is named below, and the middle of "
            f"the longest tracebacks is left out, where it says so]")
    room = MOST_CHARS - len(summary) - len(said) - 2 - len(texts)
    if sum(map(len, texts)) <= room:  # the bounded summary left room for every body whole
        return "\n".join([said, *texts, summary])
    most = _the_most_of_one(texts, room)
    if most >= _LEAST_OF_ONE:
        fitted = [_without_its_middle(t, most) for t in texts]
        if all(len(one) <= most for one in fitted):
            return "\n".join([said, *fitted, summary])
        # a test's name longer than the share it was given cannot be cut to it: the names are
        # fitted by count instead, as they are when there are too many of them
    # so many failed that a piece of each says nothing: each by its name, and some of the first
    names = [t.partition("\n")[0] for t in texts]
    if sum(map(len, names)) > room:
        return _the_names_that_fit(names, summary)
    whole_ones = (room - sum(map(len, names))) // _LEAST_OF_ONE
    texts = [_without_its_middle(t, len(name) + _LEAST_OF_ONE) if i < whole_ones else name
             for i, (t, name) in enumerate(zip(texts, names, strict=True))]
    return "\n".join([said, *texts, summary])


def _the_names_that_fit(names: list[str], summary: str) -> str:
    """So many failed that their names alone do not fill the room: the first of them, however many
    fit, then how many are left out, then the summary with its last line. The cut is never made by
    slicing the end of the text, which is where the summary is."""
    failed = sum(bool(_A_TEST.match(name)) for name in names)
    said = (f"[cut to {MOST_CHARS} characters: {failed} tests failed, and as many of them as "
            f"there is room for are named below, in order]")
    room = MOST_CHARS - len(said) - len(summary) - len(_and_more(failed)) - 3
    shown = used = 0
    for name in names:
        if used + len(name) + 1 > room:
            break
        shown, used = shown + 1, used + len(name) + 1
    named = sum(bool(_A_TEST.match(name)) for name in names[:shown])
    return "\n".join([said, *names[:shown], _and_more(failed - named), summary])


def _and_more(left_out: int) -> str:
    return f"[… and {left_out} more failed tests are not named here …]"


def _the_most_of_one(texts: list[str], room: int) -> int:
    """The length to cut each text to so that they fit `room` together: the short ones stay whole,
    and what they leave goes to the long ones."""
    left = sorted(map(len, texts))
    while left and left[0] * len(left) <= room:
        room -= left.pop(0)
    return room // len(left) if left else room


def _without_its_middle(text: str, most: int) -> str:
    """`text` in at most `most` characters: its first line and what follows, then its end, where a
    traceback has the assertion."""
    if len(text) <= most:
        return text
    cut = f"\n[… {len(text) - most} characters and more left out here …]\n"
    keep = max(0, most - len(cut))
    head = max(len(text.partition("\n")[0]), keep // 3)
    return text[:head] + cut + (text[-(keep - head):] if keep > head else "")
