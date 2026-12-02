"""#743: the failing log a CI repair is briefed from carries its `##[error]` lines.

The reverses are both forges back on the plain tail, each part of the excerpt (the error match,
the 40 lines of context, the end, the bound, the step heading, the plain-tail fallback, the head
marker) and the worker log's record. Without them a job that fails on its first step briefs the
repair with post-job cleanup only, as the ~251,000-character log that wasted two passes did.
"""

TEST = "tests/test_a_repair_log_excerpt_carries_the_error.py"
BASE = "beeverforge/adapters/forge/base.py"
GH = "beeverforge/adapters/forge/github.py"
ADO = "beeverforge/adapters/forge/azure_devops.py"


def _one(name: str) -> str:
    return f"{TEST}::{name}"


MUTATIONS = [
    # ── the forges ──────────────────────────────────────────────────────────────────────────────
    ("GitHub briefs the repair with the plain tail again", GH,
     '        return error_anchored_excerpt(_redact("\\n".join(chunks)), max_chars)\n',
     "        from beeverforge.adapters.forge.base import truncated_tail\n"
     '        return truncated_tail(_redact("\\n".join(chunks)), max_chars)\n',
     _one("test_github_a_long_failing_log_keeps_its_error_line")),

    ("…and Azure DevOps", ADO,
     '        return error_anchored_excerpt(_redact("\\n".join(chunks)), max_chars,\n'
     '                                      heading=lambda line: line.startswith("### "))\n',
     "        from beeverforge.adapters.forge.base import truncated_tail\n"
     '        return truncated_tail(_redact("\\n".join(chunks)), max_chars)\n',
     _one("test_ado_each_failing_step_keeps_its_error_and_its_heading")),

    ("Azure DevOps passes no heading: a window no longer names its failing step", ADO,
     '        return error_anchored_excerpt(_redact("\\n".join(chunks)), max_chars,\n'
     '                                      heading=lambda line: line.startswith("### "))\n',
     '        return error_anchored_excerpt(_redact("\\n".join(chunks)), max_chars)\n',
     _one("test_ado_each_failing_step_keeps_its_error_and_its_heading")),

    # ── the helper ──────────────────────────────────────────────────────────────────────────────
    ("no line is read as an error: every log gets the plain tail", BASE,
     "    errors = [i for i, line in enumerate(lines) if ERROR_TOKEN in line]",
     "    errors = [i for i, line in enumerate(lines) if False]",
     _one("test_github_the_recorded_sample_keeps_its_error")),

    ("no context is kept before an error", BASE,
     "CONTEXT_BEFORE = 40", "CONTEXT_BEFORE = 0",
     _one("test_context_before_is_forty_lines")),

    ("one context line that does not fit stops the other errors' lines at the same distance",
     BASE,
     "            fitted = [self.add(i) for i in ring]  # every line of the ring is tried\n"
     "            if not all(fitted):\n",
     "            if not all(self.add(i) for i in ring):\n",
     _one("test_a_long_context_line_does_not_stop_shorter_ones_at_the_same_distance")),

    ("the end of the log no longer fills the rest of the budget", BASE,
     "        if rest and room > 0:", "        if False:",
     _one("test_the_tail_fills_the_rest_of_the_budget")),

    ("the header is not counted against max_chars: the excerpt outgrows its bound", BASE,
     "        if self.reserve + self.cost + delta > self.max_chars:",
     "        if self.cost + delta > self.max_chars:",
     _one("test_many_errors_stay_within_max_chars")),

    ("the heading predicate is ignored", BASE,
     "    if heading is not None:\n        excerpt.keep_headings(heading)",
     "    if False:\n        excerpt.keep_headings(heading)",
     _one("test_a_heading_outside_the_window_is_kept")),

    ("a log with no error line is cut at its head instead of its tail", BASE,
     "    if not errors or len(text) <= max_chars:\n        return truncated_tail(text, max_chars)",
     "    if not errors or len(text) <= max_chars:\n        return text[:max_chars]",
     _one("test_github_a_log_with_no_error_line_gets_the_tail")),

    ("the worker log no longer says the brief was error-anchored", BASE,
     '    log.info("the failing log handed to repair is an error-anchored excerpt',
     '    log.debug("the failing log handed to repair is an error-anchored excerpt',
     _one("test_an_error_anchored_excerpt_is_logged")),

    ("the excerpt's header loses LOG_CUT_MARKER: the rule reads it as a whole log", BASE,
     '    return (f"{LOG_CUT_MARKER} {total} characters in total; shown are',
     '    return (f"[... {total} characters in total; shown are',
     _one("test_the_excerpt_opens_with_the_cut_marker")),

    ("the header says 'then its end' when no end is shown", BASE,
     '        return _excerpt_header(total, left_out, end=False) + "\\n" + "\\n".join(body)',
     '        return _excerpt_header(total, left_out) + "\\n" + "\\n".join(body)',
     _one("test_the_header_says_its_end_only_when_the_end_is_shown")),

    ("the end is given its share before the error's context", BASE,
     "    excerpt.keep_context()\n    left_out",
     "    left_out",
     _one("test_under_a_tight_budget_the_end_goes_before_the_errors_nearest_context")),
]
