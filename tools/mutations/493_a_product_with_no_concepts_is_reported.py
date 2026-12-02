"""#493 — a product with no concepts is reported by the refresh, doctor and the product page.

A product onboarded after its code existed sat with no knowledge bundle or concepts while the
scheduled refresh ran every six hours and said nothing: concepts come only from the onboarding
backfill (`onboard_product_context`), which the refresh does not run. Each row below puts one
silence back, and each is pinned to the single test that holds it, because the other tests of its
file would go red too (or stay green over a different claim):

  - R1, R2: the map refresh and the asked product refresh say nothing of a source with no concepts.
  - D1, D2, D3: doctor's line is never red, `diagnose` drops it, `probes_for` never wires it.
  - D4: doctor's green line says an unreadable bundle manifest only as "an unknown date".
  - D5: doctor's line for a source with no bundle turns red, and the verdict NOT ready.
  - D6: `diagnose` drops the remedy a passing line carries as its note.
  - D7: doctor's line says unreadable declared sources as a product that declares none.
  - R3: a concept count that raises after the push turns a published refresh into "failed".
  - U2: an exception's text reaches the product page.
  - S1: `product_status` stops answering what the role can read.
  - B1: the remedy stops naming the backfill.
  - U1: an unreadable bundle manifest is said as "none", with no why.
  - P1: the product page's System tab drops what the role can read.
"""

TEST = "tests/test_a_product_with_no_concepts_is_reported.py"

NEW = "tests/test_a_product_with_no_concepts_is_reported.py"
ASKED = "tests/test_a_product_refreshes_its_knowledge_now.py"
PAGE = "tests/test_the_system_layer_is_read_through_the_api.py"

ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
DOCTOR = "beeverforge/doctor.py"
CATALOG = "beeverforge/actions/catalog.py"
READABLE = "beeverforge/product/readable.py"
PANEL = "beeverforge/api/panel.html"

MUTATIONS = [
    ("R1: the map refresh says nothing of a source whose bundle holds no concept", ACTIVITIES,
     '    if counted:\n        return word\n',
     '    if True:\n        return word\n',
     f"{NEW}::test_a_refresh_of_a_product_with_no_concepts_says_so_and_names_the_backfill"),

    ("R2: the asked product refresh says nothing of the declared sources with no concepts",
     ACTIVITIES,
     '    if not missing:\n        return ""\n'
     '    sentence = readable.no_concepts_said(project.name, missing)\n',
     '    if True:\n        return ""\n'
     '    sentence = readable.no_concepts_said(project.name, missing)\n',
     f"{ASKED}::test_an_asked_refresh_names_the_sources_with_no_concepts"),

    ("D1: doctor's knowledge_bundle line never notes a source with no bundle", DOCTOR,
     '    if missing:\n        verb = "has" if len(missing) == 1 else "have"\n',
     '    if False:\n        verb = "has" if len(missing) == 1 else "have"\n',
     f"{NEW}::test_the_doctor_line_notes_a_source_with_no_bundle_and_names_the_backfill"),

    ("D4: doctor's green line drops why a bundle manifest could not be read", DOCTOR,
     '    if source["why"]:\n        said += ',
     '    if False:\n        said += ',
     f"{NEW}::test_the_doctor_line_says_an_unreadable_bundle_manifest_as_such"),

    ("D2: `diagnose` drops the knowledge_bundle line", DOCTOR,
     "    line = probes.knowledge_bundle\n    if line is None:\n        return []\n",
     "    line = probes.knowledge_bundle\n    if True:\n        return []\n",
     f"{NEW}::test_diagnose_reports_the_knowledge_bundle_line"),

    ("D3: `probes_for` never wires the knowledge_bundle line for a product", DOCTOR,
     "    if not _a_product(project):\n        return None\n"
     "    return lambda: knowledge_bundle_line(project)\n",
     "    return None\n",
     f"{NEW}::test_probes_for_wires_the_knowledge_bundle_line_only_for_a_product"),

    ("R3: a concept count that raises after the push turns a published refresh into failed",
     ACTIVITIES,
     '    try:\n        counted = okf.read_concepts(dest)\n'
     '    except Exception:  # the round\'s word stands; only the note about concepts is lost\n',
     '    try:\n        counted = okf.read_concepts(dest)\n'
     '    except ZeroDivisionError:\n',
     f"{NEW}::test_a_count_of_concepts_that_raised_leaves_a_published_refresh_published"),

    ("D5: doctor's line for a source with no bundle is red, and the verdict NOT ready", DOCTOR,
     '        return (True, f"{\', \'.join(missing)} {verb} no knowledge bundle',
     '        return (False, f"{\', \'.join(missing)} {verb} no knowledge bundle',
     f"{NEW}::test_a_product_with_no_bundle_stays_ready_with_the_backfill_as_a_note"),

    ("D6: `diagnose` drops the remedy a passing knowledge_bundle line carries as its note", DOCTOR,
     '        return Finding("knowledge_bundle", True, message, note=remedy)\n',
     '        return Finding("knowledge_bundle", True, message)\n',
     f"{NEW}::test_diagnose_reports_the_knowledge_bundle_line"),

    ("D7: doctor says unreadable declared sources as a product that declares none", DOCTOR,
     '    if why:\n        return True, f"{why}, so the bundles',
     '    if False:\n        return True, f"{why}, so the bundles',
     f"{NEW}::test_the_doctor_line_says_unreadable_sources_as_such_never_as_none_declared"),

    ("U2: an exception's text reaches the product page", READABLE,
     '    return f"{item} {UNREAD}"\n',
     '    return f"{item} {UNREAD}: {said}"\n',
     f"{NEW}::test_a_read_that_raised_gives_the_page_a_fixed_sentence_and_the_log_its_cause"),

    ("S1: `product_status` stops answering what the role can read", CATALOG,
     "                readable=can_read,\n",
     "",
     f"{NEW}::test_product_status_answers_what_the_role_can_read"),

    ("B1: the remedy stops naming the onboarding backfill", READABLE,
     'concepts come only from the onboarding backfill (`onboard_product_context`), which "',
     'concepts come only from the onboarding backfill, which "',
     f"{NEW}::test_the_remedy_names_the_backfill_and_how_to_run_it"),

    ("U1: an unreadable bundle manifest is said as none, its why dropped", READABLE,
     '        out["why"] = _unread("its manifest", f"{home} manifest", exc)\n',
     '        out["why"] = ""\n',
     f"{NEW}::test_an_unreadable_bundle_manifest_is_said_with_why_never_none"),

    ("P1: the System tab drops what the role can read above a map not published", PANEL,
     '    el.innerHTML=readable+`<div class="empty" style="padding:18px">',
     '    el.innerHTML=`<div class="empty" style="padding:18px">',
     f"{PAGE}::test_the_system_tab_says_what_the_role_can_read_with_dates_or_none"),

    ("R4: the refresh warns of no concepts on a project with no product", ACTIVITIES,
     '    if product is None or not getattr(product, "enabled", True):\n',
     '    if False:\n',
     f"{NEW}::test_a_refresh_of_a_project_with_no_product_says_nothing_of_concepts"),

    ("P2: the System tab drops the reason when the item also has a date", PANEL,
     'x.why?esc(x.why)+(x.at?" · "+esc(x.at):""):x.at?esc(x.at):"none"',
     'x.why&&!x.at?esc(x.why):x.at?esc(x.at):"none"',
     f"{PAGE}::test_the_system_tab_says_why_a_dated_item_could_not_be_read"),

    ("N1a: a source whose read failed is counted as having no concepts", READABLE,
     '            if not s["why"] and (not s["bundle"] or not s["concepts"])]',
     '            if (not s["bundle"] or not s["concepts"])]',
     f"{NEW}::test_a_source_whose_concepts_could_not_be_read_is_not_counted_as_having_none"),

    ("N1b: doctor says an unread source as 0 concepts", DOCTOR,
     '    if source["why"] and not source["concepts"]:\n',
     '    if False:\n',
     f"{NEW}::test_doctor_says_a_source_it_could_not_read_as_unread_and_names_no_backfill"),
]
