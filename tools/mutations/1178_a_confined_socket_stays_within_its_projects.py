"""#1178 — a confined caller's sockets open for their projects and refuse another project."""

TEST = "tests/test_a_confined_socket_stays_within_its_projects.py"
T = TEST + "::"
APP = "beeverforge/api/app.py"
CHAT = "beeverforge/api/product_chat.py"

MUTATIONS = [
    ("the route table stops classing the sockets as naming a project in a frame", APP,
     '    _classes(ROUTE_NAMES_PROJECT_IN_FRAME, ("WS", "/api/stream"), '
     '("WS", "/api/product/stream"))\n',
     '    _classes(ROUTE_FILTERED_STREAM, ("WS", "/api/stream"), '
     '("WS", "/api/product/stream"))\n',
     T + "test_the_route_table_classes_both_sockets_as_naming_a_project_in_a_frame"),

    ("the gate lets a named project outside the confinement through", APP,
     '    if project not in projects:\n'
     '        return _confined_refusal(template, subject, 404,\n'
     '                                 actions.no_project_sentence(project))\n',
     '    if False and project not in projects:\n'
     '        return _confined_refusal(template, subject, 404,\n'
     '                                 actions.no_project_sentence(project))\n',
     T + "test_the_floor_socket_opens_inside_the_confinement_and_refuses_outside_as_unregistered"),

    ("a socket's handshake is judged as a whole-deployment read", APP,
     '    if cls in (ROUTE_FILTERED_FIGURE, ROUTE_NAMES_PROJECT_IN_FRAME):\n',
     '    if cls in (ROUTE_FILTERED_FIGURE,):\n',
     T + "test_the_product_socket_handshake_is_admitted_and_marks_the_opening_frame"),

    ("a floor re-subscription outside the confinement switches the socket", APP,
     '                if watch.projects is not None and wanted:\n',
     '                if False and watch.projects is not None and wanted:\n',
     T + "test_a_floor_resubscription_outside_is_refused_as_unregistered_and_stays_put"),

    ("a floor re-subscription refusal says nothing", APP,
     '                                           "why": str(stop.body.get("detail", ""))}))\n',
     '                                           "why": ""}))\n',
     T + "test_a_floor_resubscription_outside_is_refused_as_unregistered_and_stays_put"),

    ("a product socket's first frame outside the confinement is subscribed", CHAT,
     '        outside = confined is not None and name not in confined\n',
     '        outside = False\n',
     T + "test_the_product_socket_refuses_outside_exactly_as_an_unknown_project"),

    ("a product frame for an unreadable registry is not said as the registry", CHAT,
     '        except Exception as exc:  # noqa: BLE001 — an unreadable registry refuses, never '
     'subscribes\n',
     '        except KeyError as exc:  # noqa: BLE001 — an unreadable registry refuses, never '
     'subscribes\n',
     T + "test_a_product_frame_is_refused_when_the_registry_cannot_be_read"),

    ("a product socket stops following the project it subscribed to", CHAT,
     '        follow = getattr(watch, "follow", None)\n'
     '        if callable(follow):\n'
     '            follow(project.name)\n',
     '        follow = getattr(watch, "follow", None)\n'
     '        if False and callable(follow):\n'
     '            follow(project.name)\n',
     T + "test_a_narrowed_confinement_closes_a_product_socket_on_the_removed_project"),

    ("a removed project's socket close is not called not_allowed", APP,
     '_ENDED_WHY = {401: "signed_out", 403: "not_allowed", 404: "not_allowed"}\n',
     '_ENDED_WHY = {401: "signed_out", 403: "not_allowed"}\n',
     T + "test_a_narrowed_confinement_closes_a_floor_socket_on_the_removed_project"),

    ("the product socket's opening frame stops saying it is confined", CHAT,
     '        if confined is not None:\n'
     '            hello["confined_to"] = sorted(confined)\n',
     '        if False and confined is not None:\n'
     '            hello["confined_to"] = sorted(confined)\n',
     T + "test_the_product_socket_handshake_is_admitted_and_marks_the_opening_frame"),
]
