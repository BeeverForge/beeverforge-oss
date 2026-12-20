"""#1175 — a credential confined to named projects: its acts and reads stay within them."""

TEST = "tests/test_a_credential_is_confined_to_projects.py"
T = TEST + "::"
APP = "beeverforge/api/app.py"
BASE = "beeverforge/actions/base.py"
LAYER = "beeverforge/actions/__init__.py"
OIDC = "beeverforge/identity/oidc.py"
CATALOG = "beeverforge/actions/catalog.py"

MUTATIONS = [
    ("a subject's project groups no longer confine it", APP,
     '    return confinement_of(getattr(subject, "groups", ()) or ())',
     "    return None",
     T + "test_projects_of_reads_the_project_groups_a_subject_asserts"),

    ("an actor may touch every project", BASE,
     '        return self.projects is None or str(project or "") in self.projects',
     "        return True",
     T + "test_an_actor_may_touch_only_the_projects_it_is_confined_to"),

    ("the OIDC map keeps only the last platform group of a provider group", OIDC,
     "    return {left: tuple(dict.fromkeys(values)) for left, values in out.items()}",
     "    return {left: (values[-1],) for left, values in out.items()}",
     T + "test_the_oidc_map_reads_an_existing_one_to_one_map_as_before_and_a_one_to_many_row_now"),

    ("a provider group that names itself a project is passed through", OIDC,
     "            if name.startswith(PROJECT_GROUP_PREFIX):",
     "            if False and name.startswith(PROJECT_GROUP_PREFIX):",
     T + "test_a_provider_group_that_names_itself_a_project_is_dropped_and_logged"),

    ("people_invite drops the projects it was given", CATALOG,
     '    groups += tuple(f"{PROJECT_GROUP_PREFIX}{name}" for name in confined_to)',
     "    groups += ()",
     T + "test_people_invite_takes_projects_and_confines_the_invitee"),

    ("perform stops checking a confined caller's project", LAYER,
     "        if by.projects is not None:",
     "        if False and by.projects is not None:",
     T + "test_an_act_inside_the_confinement_runs_and_outside_is_refused_as_unregistered"),

    ("the gate lets a path project outside the confinement through", APP,
     "    if project not in projects:",
     "    if False and project not in projects:",
     T + "test_a_path_project_outside_the_confinement_is_the_unregistered_404"),

    ("the gate stops reading the project from the query", APP,
     '        queried = [str(value or "").strip() for key, value in parse_qsl(query)\n'
     '                   if key == "project"]',
     "        queried = []",
     T + "test_a_query_project_outside_the_confinement_is_refused_as_unregistered"),

    ("a whole-deployment figure is answered to a confined caller", APP,
     '    if cls in (ROUTE_WHOLE_DEPLOYMENT_FIGURE, ROUTE_STREAM_OR_SOCKET):\n'
     "        return _confined_refusal(template, subject, 403, _WHOLE_DEPLOYMENT)",
     "    if cls in (ROUTE_WHOLE_DEPLOYMENT_FIGURE, ROUTE_STREAM_OR_SOCKET):\n"
     "        return None",
     T + "test_a_figure_a_stream_and_a_socket_answer_confined_and_log_without_the_project"),

    ("a preview host outside the confinement is served", APP,
     "            if projects is not None and record.project not in projects:",
     "            if False and projects is not None and record.project not in projects:",
     T + "test_a_preview_host_outside_the_confinement_answers_as_an_unknown_preview"),

    ("an unreadable registry escapes the gate as a 500", APP,
     "    except Exception as exc:  # noqa: BLE001 - an unreadable registry refuses, never unconfines",
     "    except KeyError as exc:  # noqa: BLE001 - an unreadable registry refuses, never unconfines",
     T + "test_a_registry_that_cannot_be_read_refuses_a_confined_project_path_with_503"),

    ("the route table loses the socket's class", APP,
     '    _classes(ROUTE_STREAM_OR_SOCKET, ("WS", "/api/stream"), ("WS", "/api/product/stream"),\n',
     '    _classes(ROUTE_STREAM_OR_SOCKET, ("WS", "/api/product/stream"),\n',
     T + "test_the_route_table_classes_every_gated_route_and_the_ones_with_other_params_by_hand"),
]
