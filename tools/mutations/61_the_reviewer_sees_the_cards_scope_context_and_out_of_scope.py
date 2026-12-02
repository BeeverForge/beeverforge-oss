"""Cut each of the card's three sections from each reviewer prompt builder, one at a time (#61)."""

TEST = "tests/test_the_reviewer_sees_the_cards_scope_context_and_out_of_scope.py"

_HARNESS = "beeverforge/adapters/reviewer/harness.py"
_CLAUDE = "beeverforge/adapters/reviewer/claude_code.py"
_BASE = "beeverforge/adapters/reviewer/base.py"

_HARNESS_CALL = "        *card_sections(t),\n"
_CLAUDE_CALL = "            *card_sections(t),\n"


def _cut(call: str, field: str, empty: str) -> str:
    return call.replace("card_sections(t)",
                        f'card_sections(t.model_copy(update={{"{field}": {empty}}}))')


MUTATIONS = [
    ("`build_review_prompt` drops the card's Scope", _HARNESS, _HARNESS_CALL,
     _cut(_HARNESS_CALL, "in_scope", "[]")),
    ("`build_review_prompt` drops the card's Context", _HARNESS, _HARNESS_CALL,
     _cut(_HARNESS_CALL, "context", "None")),
    ("`build_review_prompt` drops the card's Out of scope", _HARNESS, _HARNESS_CALL,
     _cut(_HARNESS_CALL, "out_of_scope", "[]")),
    ("`ClaudeCodeReviewer._prompt` drops the card's Scope", _CLAUDE, _CLAUDE_CALL,
     _cut(_CLAUDE_CALL, "in_scope", "[]")),
    ("`ClaudeCodeReviewer._prompt` drops the card's Context", _CLAUDE, _CLAUDE_CALL,
     _cut(_CLAUDE_CALL, "context", "None")),
    ("`ClaudeCodeReviewer._prompt` drops the card's Out of scope", _CLAUDE, _CLAUDE_CALL,
     _cut(_CLAUDE_CALL, "out_of_scope", "[]")),
]
