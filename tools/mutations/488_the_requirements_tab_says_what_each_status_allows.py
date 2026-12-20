"""The Requirements tab says what each status allows, what was filed, and an honest count (#488),
proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/488_the_requirements_tab_says_what_each_status_allows.py

The claims, each a row:

  1. each action appears only for a status it applies to — none of Accept, Drop or Break down…
     for superseded, dropped or a status the page does not know;
  2. the page draws a legend of what each status means and allows;
  3. the requirements read sends what was filed for each requirement as counts, never the
     breakdown's sentences, and a board that cannot be read costs the cards column only — it is
     never an empty board, and its own sentence is the log line; the row draws one counts line
     from it, and counts cards only where there is one;
  3b. each front not filed keeps its whole title and its short cause, the read sends them and the
     row shows them in a closed disclosure, as text — a front whose cause was not kept is still
     counted, and says so;
  4. superseding an accepted requirement keeps that it was agreed, and the head says it beside the
     promise count, as an agreement waiting on the live revision — never added to the promises,
     in the sentence or in the data, and never for a chain that ends at a promise or a dead text;
     the conversation's "como estamos?" says the same sentence.

The chain's cycle guard has no row: breaking it loops forever rather than going red, and a cycle
whose end it returned would be a superseded text the live check already refuses.
"""

TEST = "tests/test_the_requirements_tab_says_what_each_status_allows.py"
PAGE = "beeverforge/api/panel.html"
CATALOG = "beeverforge/actions/catalog.py"
FILED = "beeverforge/product/filed.py"
UNFILED = "beeverforge/product/unfiled.py"
AUTHORING = "beeverforge/product/authoring.py"
CORPUS = "beeverforge/product/corpus.py"
VOICE = "beeverforge/product/voice.py"
ENGINE = "beeverforge/product/engine.py"

MUTATIONS = [
    # 1. the actions follow the status
    # RE-PINNED for #1335: the table is the server's (`product/corpus.py`), the page reads it
    ("a superseded requirement offers Accept and Drop again", CORPUS,
     '               "nothing — read the text that replaced it", ()),',
     '               "nothing — read the text that replaced it", (ACT_ACCEPT, ACT_DROP)),',
     f"{TEST}::test_a_superseded_requirement_shows_no_accept_or_drop"),
    ("a status the page does not know offers Accept and Drop", PAGE,
     "    const allowed=(rules[st]&&rules[st].acts)||[];",
     '    const allowed=(rules[st]&&rules[st].acts)||["product_accept","product_drop"];',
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
    # RE-PINNED 2026-12-02 (review of #861): the read takes `unfiled.left_out`, a front's title
    # and short cause, where it took the count of `open_fronts`' sentences
    # re-pinned 2026-12-14: what the checks found is kept beside it
    ("the read carries the breakdown's sentences again", UNFILED,
     '                    "why": getattr(r, "because", ""), "found": getattr(r, "found", "")})\n',
     '                    "why": getattr(r, "detail", ""), "found": getattr(r, "found", "")})\n',
     f"{TEST}::test_the_read_says_why_each_front_was_not_filed_and_never_in_the_sentence"),
    # RE-PINNED (#1180): the filed read moved from the action layer into product/filed.py
    ("a board that cannot be read costs the whole list", FILED,
     "    except Exception:  # noqa: BLE001 — the list stands without the cards, said",
     "    except ArithmeticError:  # noqa: BLE001 — the list stands without the cards, said",
     f"{TEST}::test_a_board_that_cannot_be_read_costs_the_cards_column_only"),
    ("a board that cannot be read is an empty one where fronts were left out", FILED,
     "        entry = out.setdefault(number, nothing_filed(None if tickets is None else []))",
     "        entry = out.setdefault(number, nothing_filed([]))",
     f"{TEST}::test_a_board_that_cannot_be_read_is_not_an_empty_one_where_fronts_were_left_out"),
    ("a board that answers it cannot be read is read as an empty one", FILED,
     "        if error and not read:", "        if False:",
     f"{TEST}::test_a_board_that_answers_in_a_sentence_is_logged_by_it_with_no_traceback"),
    ("the log does not say the board's own sentence", FILED,
     '                "the list: %s", getattr(project, "name", "?"), error)',
     '                "the list: %s", getattr(project, "name", "?"), "")',
     f"{TEST}::test_a_board_that_answers_in_a_sentence_is_logged_by_it_with_no_traceback"),
    ("a requirement with no card counts its fronts not filed as cards", PAGE,
     "  if(!f.cards.length)return leftWords;\n", "",
     f"{TEST}::test_a_requirement_with_no_card_says_only_what_was_not_filed"),

    # 3b. why a front was not filed
    ("a front left out keeps neither its title nor its cause", UNFILED,
     '        "why": json.dumps([entry for _, entry in parts], ensure_ascii=False)})\n',
     '        "why": json.dumps([{} for _ in parts], ensure_ascii=False)})\n',
     f"{TEST}::test_a_front_not_filed_keeps_its_title_and_its_short_cause"),
    ("a front whose cause was not kept is left out of the count", UNFILED,
     "            entry = _entry(why[i] if i < len(why) else None)\n",
     "            if i >= len(why):\n                continue\n            entry = _entry(why[i])\n",
     f"{TEST}::test_a_front_whose_cause_was_never_kept_is_still_counted"),
    ("the read says how many fronts were left out and not why", FILED,
     "    return (filed_for(tickets, stages, left_out, outcomes),",
     "    return (filed_for(tickets, stages, {n: [{} for _ in f] for n, f in left_out.items()},\n"
     "                      outcomes),",
     f"{TEST}::test_the_read_says_why_each_front_was_not_filed_and_never_in_the_sentence"),
    ("the row does not show why", PAGE,
     "      +reqNotFiledWhy(r);\n", "      ;\n",
     f"{TEST}::test_the_row_shows_why_each_front_was_not_filed_in_a_disclosure"),
    ("the disclosure is drawn open, over the counts line", PAGE,
     '<details class="sub pv-why">', '<details class="sub pv-why" open>',
     f"{TEST}::test_the_row_shows_why_each_front_was_not_filed_in_a_disclosure"),
    ("a front with no cause kept says nothing", PAGE,
     'esc(why):"no short reason was recorded"}', 'esc(why):""}',
     f"{TEST}::test_the_row_shows_why_each_front_was_not_filed_in_a_disclosure"),
    ("a cause reaches the row as markup", PAGE,
     '${why?esc(why):"no short reason was recorded"}',
     '${why?why:"no short reason was recorded"}',
     f"{TEST}::test_a_cause_reaches_the_row_as_text_never_as_markup"),
    ("a front's title reaches the row as markup", PAGE,
     "<b>${esc(front)}</b>", "<b>${front}</b>",
     f"{TEST}::test_a_cause_reaches_the_row_as_text_never_as_markup"),
    ("the row shows a cause the read did not send", PAGE,
     "  const out=r&&r.filed&&Array.isArray(r.filed.left_out)?r.filed.left_out:[];",
     "  const out=r&&r.filed&&Array.isArray(r.filed.left_out)?r.filed.left_out:[{}];",
     f"{TEST}::test_a_row_with_no_front_left_out_has_no_disclosure"),

    # 4. an agreement superseded by a revision is said beside the count, never in it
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
     f"{TEST}::test_an_agreement_superseded_by_a_renumbered_draft_is_said_beside_the_count"),
    # REWRITTEN 2026-12-02 (review of #861, the maintainer's scope on #488): the carried
    # agreement was ADDED to the promise count; it is said beside it, and these rows put it back in
    ("the head counts an agreement waiting on its revision as a promise", VOICE,
     "        promises=promises, carried=_carried_said(carried, language))",
     "        promises=promises + carried, carried=_carried_said(carried, language))",
     f"{TEST}::test_a_carried_agreement_is_never_added_to_the_promises"),
    ("the head does not say the agreement waiting on its revision", VOICE,
     "    if carried <= 0:\n        return \"\"", "    if True:\n        return \"\"",
     f"{TEST}::test_an_agreement_superseded_by_a_renumbered_draft_is_said_beside_the_count"),
    ("several agreements are said as one", VOICE,
     "    said = _CORPUS_CARRIED_ONE if carried == 1 else _CORPUS_CARRIED_MANY",
     "    said = _CORPUS_CARRIED_ONE",
     f"{TEST}::test_a_carried_agreement_is_never_added_to_the_promises"),
    ("the data counts the agreement waiting on its revision as a promise", CATALOG,
     "accepted=len(promises), carried=carried,",
     "accepted=len(promises) + carried, carried=carried,",
     f"{TEST}::test_an_agreement_superseded_by_a_renumbered_draft_is_said_beside_the_count"),
    ("the data leaves the agreement waiting on its revision out", CATALOG,
     "accepted=len(promises), carried=carried,", "accepted=len(promises), carried=0,",
     f"{TEST}::test_an_agreement_superseded_by_a_renumbered_draft_is_said_beside_the_count"),
    ("the conversation's \"como estamos?\" leaves the carried agreements out", ENGINE,
     '        carried=len(getattr(corpus, "carried_agreements", lambda: ())()) if corpus else 0,',
     "        carried=0,",
     f"{TEST}::test_the_conversation_says_the_carried_agreement_too"),
]
