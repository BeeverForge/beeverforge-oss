"""#1177 — the floor, budget, costs and live streams answer a confined caller for their projects."""

TEST = "tests/test_a_confined_person_sees_their_projects_on_the_floor_and_the_streams.py"
T = TEST + "::"
APP = "beeverforge/api/app.py"

MUTATIONS = [
    ("the floor stops cutting its inputs to the confinement", APP,
     '    if actor is not None and actor.projects is not None and not project:\n'
     '        inputs = _confined_floor(inputs, actor.projects)\n',
     '    if False and actor is not None and actor.projects is not None and not project:\n'
     '        inputs = _confined_floor(inputs, actor.projects)\n',
     T + "test_the_floor_judges_and_counts_only_the_confined_projects"),

    ("the confined floor keeps the census of every project", APP,
     '    if rows is not None:\n'
     '        rows = [row for row in rows\n'
     '                if str(row.get("name") or "") in projects]\n',
     '    if rows is not None:\n'
     '        rows = list(rows)\n',
     T + "test_the_floor_judges_and_counts_only_the_confined_projects"),

    ("the confined floor keeps a cause naming another project", APP,
     '    return replace(inputs, jobs=kept(inputs.jobs), inbox=kept(inputs.inbox),\n'
     '                   projects=rows, intake=_confined_intake(inputs.intake, projects),\n',
     '    return replace(inputs, jobs=inputs.jobs, inbox=kept(inputs.inbox),\n'
     '                   projects=rows, intake=_confined_intake(inputs.intake, projects),\n',
     T + "test_the_floor_judges_and_counts_only_the_confined_projects"),

    ("the confined floor drops the causes that hold for every project", APP,
     '                   watches=kept(inputs.watches), breakdowns=kept(inputs.breakdowns),\n'
     '                   turns=kept(inputs.turns))\n',
     '                   watches=kept(inputs.watches), breakdowns=kept(inputs.breakdowns),\n'
     '                   turns=kept(inputs.turns), build={}, intake=None, connected=True)\n',
     T + "test_causes_that_hold_everywhere_stay_for_a_confined_caller"),

    ("the floor, budget and metrics stop declaring they are confined", APP,
     'def _confined_field(actor: actions.Actor | None) -> dict:\n'
     '    return ({"confined_to": sorted(actor.projects)}\n'
     '            if actor is not None and actor.projects is not None else {})\n',
     'def _confined_field(actor: actions.Actor | None) -> dict:\n'
     '    return {}\n',
     T + "test_the_floor_judges_and_counts_only_the_confined_projects"),

    ("the budget lists every credential's row to a confined caller", APP,
     '        for row in rows:\n'
     '            names = [name for name in row.get("projects") or [] if name in actor.projects]\n'
     '            if names:\n'
     '                kept.append({**row, "projects": names})\n',
     '        for row in rows:\n'
     '            kept.append(row)\n',
     T + "test_the_budget_lists_only_credentials_serving_a_confined_project_with_cut_projects"),

    ("a confined budget row's numbers change with the cut", APP,
     '            if names:\n'
     '                kept.append({**row, "projects": names})\n',
     '            if names:\n'
     '                kept.append({**row, "projects": names, "remaining": 0})\n',
     T + "test_the_budget_lists_only_credentials_serving_a_confined_project_with_cut_projects"),

    ("the costs fall back to the first project of the deployment", APP,
     '    if confined is not None and chosen is None:\n'
     '        chosen = sorted(confined)[0] if confined else ""\n',
     '    if False and confined is not None and chosen is None:\n'
     '        chosen = sorted(confined)[0] if confined else ""\n',
     T + "test_the_costs_pick_the_first_confined_project_even_when_it_has_no_rows"),

    ("the costs list every project in the selector to a confined caller", APP,
     '    answer = cost_dashboard(project=chosen, language_of=_project_language, only=confined)\n',
     '    answer = cost_dashboard(project=chosen, language_of=_project_language, only=None)\n',
     T + "test_the_costs_fall_back_to_the_first_confined_project"),

    ("the temporal stream keeps every project's jobs", APP,
     '    if jobs is not None:\n'
     '        answer["jobs"] = [job for job in jobs\n'
     '                          if _visible_projects(projects, job.get("project"))]\n',
     '    if False and jobs is not None:\n'
     '        answer["jobs"] = [job for job in jobs\n'
     '                          if _visible_projects(projects, job.get("project"))]\n',
     T + "test_the_temporal_stream_sends_only_confined_jobs_and_schedules_and_marks_it"),

    ("the temporal stream keeps every project's schedules", APP,
     '                  "watchers": {sid: row for sid, row in watchers.items()\n'
     '                               if _watcher_is_confined(sid, projects)}}\n',
     '                  "watchers": {sid: row for sid, row in watchers.items() if True}}\n',
     T + "test_the_temporal_stream_sends_only_confined_jobs_and_schedules_and_marks_it"),

    ("the temporal stream stops marking its confined frames", APP,
     '    answer["confined_to"] = sorted(projects)\n',
     '    answer["confined_to"] = []\n',
     T + "test_the_temporal_stream_sends_only_confined_jobs_and_schedules_and_marks_it"),

    ("the floor socket sends every project to a confined caller", APP,
     '    if shown is not None:\n'
     '        shown = [row for row in shown if _visible_projects(projects, row.get("name"))]\n',
     '    if False and shown is not None:\n'
     '        shown = [row for row in shown if _visible_projects(projects, row.get("name"))]\n',
     T + "test_the_live_socket_opens_for_the_confined_projects_and_marks_the_answer"),

    ("the socket's opening frame stops saying it is confined", APP,
     '        if watch.projects is not None:\n'
     '            hello["confined_to"] = sorted(watch.projects)\n',
     '        if False and watch.projects is not None:\n'
     '            hello["confined_to"] = sorted(watch.projects)\n',
     T + "test_the_live_socket_opens_for_the_confined_projects_and_marks_the_answer"),

    ("the re-check never reads the confinement again", APP,
     '            if "projects" in facts:\n'
     '                self.projects = facts["projects"]\n',
     '            if False and "projects" in facts:\n'
     '                self.projects = facts["projects"]\n',
     T + "test_an_open_temporal_stream_drops_a_removed_project_at_the_next_recheck"),

    ("a narrowed confinement is not pushed to an open socket", APP,
     '            before = watch.projects\n'
     '            ended = await watch.ended() if watch.due() else None\n'
     '            if ended is None:\n'
     '                if watch.projects != before:\n',
     '            before = watch.projects\n'
     '            ended = await watch.ended() if watch.due() else None\n'
     '            if ended is None:\n'
     '                if False and watch.projects != before:\n',
     "tests/test_a_confined_socket_stays_within_its_projects.py::"
     "test_a_narrowed_confinement_removes_a_project_from_an_open_floors_updates"),
]
