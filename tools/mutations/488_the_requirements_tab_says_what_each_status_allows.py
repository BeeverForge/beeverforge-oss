"""The Requirements tab says what each status allows, what was filed, and an honest count (#488),
proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/488_the_requirements_tab_says_what_each_status_allows.py

The claims, each a row:

  1. each action appears only for a status it applies to — none of Accept, Drop or Break down…
     for superseded, dropped or a status the page does not know;
  2. the page draws a legend of what each status means and allows;
  3. the requirements read sends what was filed for each requirement as counts, never the
     breakdown's sentences, and a board that cannot be read costs the cards column only; the row
     draws one counts line from it;
  4. superseding an accepted requirement keeps that it was agreed, and the head counts it as
     carried by the live revision awaiting its yes — never a chain that ends at a promise or a
     dead text; the conversation's "como estamos?" says the same count.

The chain's cycle guard has no row: breaking it loops forever rather than going red, and a cycle
whose end it returned would be a superseded text the live check already refuses.
"""

TEST = "tests/test_the_requirements_tab_says_what_each_status_allows.py"
PAGE = "beeverforge/api/panel.html"
CATALOG = "beeverforge/actions/catalog.py"
FILED = "beeverforge/product/filed.py"
AUTHORING = "beeverforge/product/authoring.py"
CORPUS = "beeverforge/product/corpus.py"
VOICE = "beeverforge/product/voice.py"
ENGINE = "beeverforge/product/engine.py"

MUTATIONS = [
    # 1. the actions follow the status
    ("a superseded requirement offers Accept and Drop again", PAGE,
     'allows:"nothing — read the text that replaced it",acts:[]}',
     'allows:"nothing — read the text that replaced it",acts:["accept","drop"]}',
     f"{TEST}::test_a_superseded_requirement_shows_no_accept_or_drop"),
    ("a status the page does not know offers Accept and Drop", PAGE,
     "    const allowed=(rules[st]&&rules[st].acts)||[];",
     '    const allowed=(rules[st]&&rules[st].acts)||["accept","drop"];',
     f"{TEST}::test_an_unknown_status_shows_only_ask"),

    # 2. the legend
    ("the legend is not drawn", PAGE,
     '  }).join("")+legend+findings;', '  }).join("")+findings;',
     f"{TEST}::test_the_page_says_what_each_status_means_and_allows"),

    # 3. what was filed, as counts
    ("the row leaves the fronts not filed out of its counts", PAGE,
     "  if(left)parts.push(leftWords);\n", "",
     f"{TEST}::test_the_row_shows_filed_counts_not_the_sentences"),
    ("a queued card is not said as queued", PAGE,
     'todo:"queued"', 'todo:"todo"',
     f"{TEST}::test_the_row_shows_filed_counts_not_the_sentences"),
    ("a card's stage is its column's own name", FILED,
     '"stage": stages.get(t.column, "")', '"stage": t.column',
     f"{TEST}::test_cards_are_grouped_by_the_requirement_they_cite"),
    ("the read sends no cards", CATALOG,
     '             "filed": filed.get(r.number, nothing_filed)}',
     '             "filed": nothing_filed}',
     f"{TEST}::test_the_requirements_read_carries_filed_counts_and_no_report_text"),
    ("the read carries the breakdown's sentences again", CATALOG,
     "    counts = {n: len(fronts) for n, fronts in left_out.items()}",
     "    counts = left_out",
     f"{TEST}::test_the_requirements_read_carries_filed_counts_and_no_report_text"),
    ("a board that cannot be read costs the whole list", CATALOG,
     "    except Exception:  # the list stands without the cards, and the log says why",
     "    except ArithmeticError:",
     f"{TEST}::test_a_board_that_cannot_be_read_costs_the_cards_column_only"),

    # 4. an agreement superseded by a revision still counts
    ("superseding an accepted requirement erases that it was agreed", AUTHORING,
     '        return f"- **Status:** superseded-by {by:04d} (was accepted)"',
     '        return f"- **Status:** superseded-by {by:04d}"',
     f"{TEST}::test_superseding_an_accepted_requirement_keeps_that_it_was_agreed"),
    ("the corpus never reads the agreement back", CORPUS,
     "        was_accepted=_was_accepted(status, text),",
     "        was_accepted=False,",
     f"{TEST}::test_superseding_an_accepted_requirement_keeps_that_it_was_agreed"),
    ("a chain that ends at a dead text carries the agreement", CORPUS,
     "            if end is not None and end.is_live and not end.is_promise:",
     "            if end is not None and not end.is_promise:",
     f"{TEST}::test_a_carried_agreement_ends_at_the_live_draft"),
    ("a chain that ends at a promise counts it twice", CORPUS,
     "            if end is not None and end.is_live and not end.is_promise:",
     "            if end is not None and end.is_live:",
     f"{TEST}::test_a_carried_agreement_ends_at_the_live_draft"),
    ("the head is not told what the revisions carry", CATALOG,
     "                             carried=carried),", "                             carried=0),",
     f"{TEST}::test_an_agreement_superseded_by_a_renumbered_draft_still_counts"),
    ("the head's count leaves the carried agreements out", VOICE,
     "        promises=promises + carried) + _carried_said(carried, language)",
     "        promises=promises) + _carried_said(carried, language)",
     f"{TEST}::test_an_agreement_superseded_by_a_renumbered_draft_still_counts"),
    ("the head does not say the agreement is carried by a revision", VOICE,
     "    if carried <= 0:\n        return \"\"", "    if True:\n        return \"\"",
     f"{TEST}::test_an_agreement_superseded_by_a_renumbered_draft_still_counts"),
    ("the conversation's \"como estamos?\" leaves the carried agreements out", ENGINE,
     '        carried=len(getattr(corpus, "carried_agreements", lambda: ())()) if corpus else 0,',
     "        carried=0,",
     f"{TEST}::test_the_conversation_counts_the_carried_agreement_too"),
]
