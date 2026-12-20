"""#1176 — a person confined to some projects sees only those projects in every list."""

TEST = "tests/test_a_confined_person_sees_their_projects_in_every_list.py"
T = TEST + "::"
APP = "beeverforge/api/app.py"
MODELS = "beeverforge/api/read_models.py"

MUTATIONS = [
    ("a confined list answer omits confined_to", APP,
     '        return {"items": items, "confined_to": sorted(actor.projects)}',
     '        return {"items": items}',
     T + "test_every_list_answers_a_confined_caller_with_only_their_projects_and_confined_to"),

    ("a confined list keeps an item that names no project", APP,
     "    return bool(name) and actor.may_touch(name)",
     "    return not name or actor.may_touch(name)",
     T + "test_the_counts_on_the_temporal_list_match_what_is_shown"),

    ("the journal list stops filtering at its source", APP,
     "    for p in ProjectRegistry().list():\n"
     "        if not _visible(actor, p.name):\n"
     "            continue\n"
     "        d = project_log_dir(p)",
     "    for p in ProjectRegistry().list():\n"
     "        d = project_log_dir(p)",
     T + "test_every_list_answers_a_confined_caller_with_only_their_projects_and_confined_to"),

    ("the engine job list stops cutting the projects", APP,
     '    return [row for row in rows if _visible(actor, row.get("project"))]',
     "    return list(rows)",
     T + "test_the_counts_on_the_temporal_list_match_what_is_shown"),

    ("the temporal list stops carrying confined_to", APP,
     "    return ({\"confined_to\": sorted(actor.projects)}\n"
     "            if actor is not None and actor.projects is not None else {})",
     "    return {}",
     T + "test_the_counts_on_the_temporal_list_match_what_is_shown"),

    ("the gate stops refusing a confined list when the registry cannot be read", APP,
     "        try:\n"
     "            ProjectRegistry().list()\n"
     "        except Exception as exc:  # noqa: BLE001 - an unreadable registry refuses, never unfilters",
     "        try:\n"
     "            pass\n"
     "        except Exception as exc:  # noqa: BLE001 - an unreadable registry refuses, never unfilters",
     T + "test_an_unreadable_registry_refuses_a_confined_caller_s_list_with_503"),

    ("an unconfined list answer is wrapped in an object too", MODELS,
     '            if data.get("confined_to") is None:\n'
     '                return data.get("items", [])',
     '            if data.get("confined_to") is None:\n'
     "                return data",
     T + "test_the_unconfined_answer_is_the_body_the_route_sends_without_its_model"),
]
